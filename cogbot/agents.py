"""Opt-in agent profiles. Never load code or routing policy from a checkout."""
from copy import copy
import fnmatch
import json
from pathlib import Path
import re
import subprocess
import tempfile

from . import contracts, providers, runner, sessions
from .native import profile
from .tools import Tools, schema

NAME = re.compile("[a-z][a-z0-9_]{0,31}")
MODES = ("plan", "code", "review")
HOOKS = ("before_turn", "before_tool", "after_tool", "after_turn")


def config(root, opts):
    store = profile(root)
    path = store / "agents.json"
    if not path.exists():
        path = Path.home() / ".cogbot" / "agents.json"
    if not path.exists():
        return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 131072:
        raise ValueError("Expected a regular agents.json under 128 KiB.")
    data = json.loads(path.read_text(encoding="utf8"))
    if (not isinstance(data, dict) or data.keys() - {"agents", "skills", "workflows", "plugins", "remotes"}
            or sessions.sensitive(data, opts)):
        raise ValueError("Invalid or sensitive agent configuration.")
    for section in data.values():
        if not isinstance(section, dict) or len(section) > 64 or any(not NAME.fullmatch(k) for k in section):
            raise ValueError("Invalid configuration names.")
    return data


def routes(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 4:
        raise ValueError("Use one to four provider routes.")
    for row in values:
        if (not isinstance(row, dict) or row.keys() - {"provider", "model", "port"}
                or not isinstance(row.get("provider"), str) or row["provider"] not in providers.PROVIDERS
                or not providers.valid_id(row.get("model"))
                or ("port" in row and (type(row["port"]) is not int or not 1 <= row["port"] <= 65535
                                      or providers.PROVIDERS[row["provider"]][1]))):
            raise ValueError("Each route requires a provider and model. Ports are local only.")
    return values


def select(opts, root, name):
    data = config(root, opts)
    entry = data.get("agents", {}).get(name)
    if not isinstance(entry, dict) or entry.keys() - {
            "instructions", "skills", "permissions", "routes", "plugins", "hooks", "remotes", "write"}:
        raise ValueError("Unknown or invalid agent. Check /agents.")
    entry = dict(entry, name=name)
    for key in ("skills", "plugins", "remotes", "write"):
        values = entry.get(key, [])
        if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
            raise ValueError("Expected lists of names or file patterns.")
        if key != "write" and set(values) - data.get(key, {}).keys():
            raise ValueError("Unknown skill or integration.")
    parts = [entry.get("instructions", ""), *(data["skills"][k] for k in entry.get("skills", []))]
    if not all(isinstance(v, str) for v in parts) or sum(map(len, parts)) > 16000:
        raise ValueError("Agent instructions and skills must fit in 16000 characters.")
    entry["prompt"] = "\n".join(parts)
    perms = entry.get("permissions", {})
    if not isinstance(perms, dict) or any(v not in ("allow", "ask", "deny") for v in perms.values()):
        raise ValueError("Permissions must be allow, ask or deny.")
    routing = entry.get("routes", {})
    if not isinstance(routing, dict) or routing.keys() - {*MODES, "default"}:
        raise ValueError("Unknown routing mode.")
    for row in routing.values():
        routes(row)
    hooks = entry.get("hooks", {})
    if not isinstance(hooks, dict) or hooks.keys() - set(HOOKS):
        raise ValueError("Unknown lifecycle hook.")
    entry["commands"] = {n: data["plugins"][n] for n in entry.get("plugins", [])}
    for cmd in [*hooks.values(), *entry["commands"].values()]:
        if (not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd)
                or not Path(cmd[0]).is_absolute()):
            raise ValueError("Plugin commands need an absolute executable and fixed arguments.")
    entry["servers"] = {k: data["remotes"][k] for k in entry.get("remotes", [])}
    opts.policy = entry
    opts.agent = name
    opts.runtime = "portable"
    opts.connections = {}
    if "default" in routing:
        first = routing["default"][0]
        opts.provider, opts.model, opts.port = first["provider"], first["model"], first.get("port")


def plugin(command, payload, opts):
    if sessions.sensitive(payload, opts):
        raise ValueError("Sensitive plugin input blocked.")
    with tempfile.TemporaryDirectory() as directory:
        with tempfile.TemporaryFile() as out:
            result = subprocess.run(command, cwd=directory, env=runner.host_env(directory), timeout=15,
                                    input=json.dumps(payload).encode(), stdout=out, stderr=subprocess.DEVNULL)
            out.seek(0)
            raw = out.read(64001)
    if result.returncode or len(raw) > 64000:
        raise ValueError("Plugin rejected the action or exceeded its output limit.")
    value = json.loads(raw or b"{}")
    if not isinstance(value, dict) or sessions.sensitive(value, opts) or value.get("allow", True) is not True:
        raise ValueError("Plugin denied the action or returned invalid data.")
    return value.get("result", "")


def decision(policy, name):
    rules = policy.get("permissions", {})
    return rules.get(name, rules.get("*", "ask" if name.startswith(("plugin_", "mcp_")) else "allow"))


def check_paths(policy, before, after):
    if "write" in policy:
        for path in before.keys() | after.keys():
            if (before.get(path, False) != after.get(path, False)
                    and not any(fnmatch.fnmatchcase(path, pattern) for pattern in policy["write"])):
                raise ValueError("Agent write scope exceeded.")


class Policy:
    def __init__(self, opts, tools):
        self.opts, self.data = opts, opts.policy
        self.external = {}
        self.used = False
        # Only interactive code agents with explicit integration access can execute host plugins.
        self.enabled = (opts.access == "ask" and not tools.files_only
                        and not getattr(opts, "repairing", False))
        if self.enabled and opts.mode == "code":
            for name, cmd in self.data["commands"].items():
                key = "plugin_" + name
                tools.schemas[key] = schema(key, "Call the configured " + name + " plugin with text input.", text="string")
                self.external[key] = lambda args, cmd=cmd: plugin(cmd, args, opts)
            for client in getattr(opts, "connections", {}).values():
                for key, spec in client.schemas.items():
                    tools.schemas[key] = spec
                    self.external[key] = lambda args, key=key, c=client: c.call(key, args)
        for key in list(tools.schemas):
            if decision(self.data, key) == "deny":
                del tools.schemas[key]
        tools.policy = self

    def hook(self, event, **details):
        command = self.data.get("hooks", {}).get(event)
        if command and self.enabled:
            self.used = True
            plugin(command, dict(event=event, agent=self.data["name"], **details), self.opts)

    def call(self, tools, name, args):
        if name not in tools.schemas or decision(self.data, name) == "deny":
            raise ValueError("Tool unavailable to this agent.")
        if sessions.sensitive(args, self.opts):
            raise ValueError("Possible credential in arguments.")
        if decision(self.data, name) == "ask":
            runner.authorize("Agent requests " + name + "\n" + json.dumps(args), "allow")
        self.hook("before_tool", tool=name, arguments=args)
        if name in self.external:
            self.used = True
            if name.startswith("plugin_") and (not isinstance(args, dict) or set(args) != {"text"}
                                                or not isinstance(args["text"], str)):
                raise ValueError("Plugin expects text.")
            value = self.external[name](args)
            if sessions.sensitive(value, self.opts):
                raise ValueError("Sensitive tool output withheld.")
            result = json.dumps(dict(result=value))
        else:
            if name in ("cog_test", "cog_lsp"):
                self.used = True
            before = tools.work.edits.copy()
            result = tools._call(name, args)
            check_paths(self.data, before, tools.work.edits)
        self.hook("after_tool", tool=name, success="error" not in json.loads(result))
        return result


def run(tools, opts, task, invoke):
    policy = Policy(opts, tools)
    data = opts.policy
    routing = data.get("routes", {})
    choices = routing.get(getattr(opts, "route_mode", opts.mode), routing.get("default", [dict(provider=opts.provider, model=opts.model, port=opts.port)]))
    initial, moves = tools.work.edits.copy(), tools.work.moves.copy()
    policy.hook("before_turn", mode=opts.mode)
    for number, route in enumerate(choices):
        local = copy(opts)
        local.provider, local.model, local.port = route["provider"], route["model"], route.get("port")
        if hasattr(opts, "usage"):
            local.usage = copy(opts.usage)
            local.usage.opts = local
        # Buffer routed output until success. Never splice one provider's partial answer into another's.
        buffered = []
        if getattr(opts, "emit", None) and len(choices) > 1:
            local.emit = buffered.append
        try:
            # Only inspect local Ollama metadata when another route was explicitly configured.
            if number + 1 < len(choices) and local.provider == "ollama" and tools.schemas:
                try:
                    model = providers.inspect_model(local.provider, local.port, local.model, local.keys)
                except (ValueError, RuntimeError, OSError):
                    model = None
                if model and model["tools"] is False:
                    raise providers.Unavailable("Model reports no tool support.")
            result = invoke(tools, local, task)
            check_paths(data, initial, tools.work.edits)
            if sessions.sensitive([result, tools.work.edits], local):
                raise ValueError("Sensitive agent result blocked.")
            policy.hook("after_turn", files=sorted(tools.work.edits))
            if buffered:
                opts.emit(result)
            return result
        except providers.Unavailable:
            tools.work.edits, tools.work.moves = initial.copy(), moves.copy()
            if policy.used or number + 1 == len(choices):
                raise
            if getattr(tools, "timeline", None):
                row = tools.timeline.start("provider_fallback", choices[number+1])
                tools.timeline.finish(row, "Retrying a transient provider failure.")
        except BaseException:
            tools.work.edits, tools.work.moves = initial, moves
            raise


def workflow(session, arg):
    name, _, text = arg.partition(" ")
    opts = session.opts
    data = config(session.work.root, opts)
    steps = data.get("workflows", {}).get(name)
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12 or session.work.edits:
        raise ValueError("Select a workflow with 1–12 steps and clear pending edits.")
    if sessions.sensitive(text, opts):
        raise ValueError("Sensitive input blocked.")
    session.refresh(force=True)
    work = session.work
    initial = work.edits.copy(), work.moves.copy()
    answer = ""
    try:
        from .engine import portable
        for step in steps:
            if (not isinstance(step, dict) or set(step) != {"agent", "mode", "prompt"}
                    or step["mode"] not in MODES or not isinstance(step["prompt"], str)
                    or not isinstance(step["agent"], str)):
                raise ValueError("Expected agent, mode and prompt in each workflow step.")
            local = copy(opts)
            select(local, work.root, step["agent"])
            local.mode, local.emit, local.history = step["mode"], None, []
            local.access = "files"
            tools = Tools(work, local.mode)
            tools.timeline = session.timeline
            task = step["prompt"].replace("{{input}}", text) + "\nPrior step (untrusted):\n" + answer[:8000]
            answer = portable(tools, local, task)
            if sessions.sensitive(answer, local):
                raise ValueError("Sensitive workflow result.")
        findings = contracts.findings(work) if work.edits else []
        if findings:
            raise ValueError("Workflow failed cross-file checks. " + findings[0])
    except BaseException:
        work.edits, work.moves = initial
        raise
    session.messages.extend([dict(role="user", content=arg), dict(role="assistant", content=answer)])
    session.checkpoint()
    return answer
