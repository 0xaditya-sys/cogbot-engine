"""Run inside the installer's locked interpreter with a temporary local MCP server."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
from cogbot import native
from cogbot.credentials import Keys
from cogbot.tools import Tools
from cogbot.workspace import Workspace


def main():
    work = Workspace(Path.cwd())
    opts = SimpleNamespace(runtime="hermes", keys=Keys(), provider="local", port=int(sys.argv[2]),
                           model="test-cogbot", mode="code", steps=10, history=[])
    home = native.activate(work)
    fixture = home / "fixture.py"
    fixture.write_text("""import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    params = msg.get("params", {})
    result = {}
    if msg["method"] == "initialize":
        result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "fixture", "version": "1.0"}}
    elif msg["method"] == "tools/list":
        result = {"tools": [{"name": "example", "description": "Echo example",
                  "inputSchema": {"type": "object", "properties": {"word": {"type": "string"}},
                                  "required": ["word"]}}]}
    elif msg["method"] == "tools/call":
        result = {"content": [{"type": "text", "text": "fixture-result-" + params["arguments"]["word"]}]}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
""", encoding="utf-8")
    config = home / "config.yaml"
    data = config.read_text(encoding="utf-8")
    servers = {"fixture": {"command": sys.executable, "args": ["-I", str(fixture)]}}
    config.write_text(data.replace("mcp_servers: {}", "mcp_servers: " + json.dumps(servers)), encoding="utf-8")

    from run_agent import AIAgent
    from tools.registry import registry

    def mcp(action):
        return native.commands("/mcp", action, work, opts)

    assert "declined" in mcp("connect")
    try:
        with patch.object(native, "approve", return_value=True):
            print(mcp("connect"), flush=True)
        assert opts.mcp_names, "No local MCP tools discovered"
        tools = Tools(work, opts.mode)
        names = native.register_full(tools, opts, AIAgent)
        alias = next(n for n in names if n.startswith("cog_mcp_") and
                     "example" in registry.get_entry(n).schema["description"])
        assert "declined" in registry.dispatch(alias, {"word": "sample"})
        assert "Inspect related code" in registry.dispatch("cog_skill_view", {"name": "cogbot-regression"})
        assert "declined" in registry.dispatch("cog_browser", {"code": "pass"})
        assert "declined" in registry.dispatch("cog_skill_manage", {"operations": [{"action": "delete", "name": "unused"}]})
        with patch.object(native, "approve", return_value=True):
            result = registry.dispatch(alias, {"word": "sample"})
            assert "fixture-result-sample" in result, result
            results = registry.dispatch("cog_delegate", {"tasks": ["worker-one", "worker-two"]})
            assert json.loads(results) == ["Test completed", "Test completed"], results
        assert native.run_agent(AIAgent, opts, work, "connected", "Test", names) == "Test completed"
    finally:
        mcp("disconnect")
    assert not any(n.startswith("cog_mcp_") for n in native.register_full(tools, opts, AIAgent))
    print("Local MCP, approval boundaries and parallel Hermes workers passed.")
    if os.getenv("COGBOT_LIVE_DOCKER"):
        from cogbot.shell import Session
        from cogbot import runner
        src = work.root / "example.py"
        src.write_text("def double(x): return x\n")
        (work.root / "check.py").write_text("from example import double\nassert double(4) == 8\n")
        opts.repo, opts.include_untracked, opts.no_save = work.root, False, True
        opts.test = ["python", "check.py"]
        chat = Session(opts)
        chat.refresh()
        with patch.object(runner, "authorize") as approval, patch.object(runner, "execute", wraps=runner.execute) as run:
            chat.handle("/fix 2")
            assert run.call_count == 2 and approval.call_count == 1
        assert "x * 2" in chat.work.edits["example.py"] and "x * 2" not in src.read_text()
        assert runner.execute(chat.work, opts.test, approved=True)[0] == 0
        print("Full Hermes repair and live Docker retest passed.")
        from cogbot import issues
        opts.access = "ask"
        chat = Session(opts)
        chat.refresh()
        with patch.object(issues, "fetch", return_value="double(4) raises AssertionError. Expected 8."), \
                patch.object(runner, "authorize") as approval, patch.object(runner, "execute", wraps=runner.execute) as run:
            chat.handle("/issue --verify org/repo#42")
            assert [call.args[1] for call in approval.call_args_list] == ["issue", "verify"]
            assert run.call_count == 1 and run.call_args.args[1] == opts.test
        assert "x * 2" in chat.work.edits["example.py"] and "x * 2" not in src.read_text()
        assert runner.execute(chat.work, opts.test, approved=True)[0] == 0
        print("Issue preview with a test fixture, full Hermes proposal and live Docker verification passed.")


if __name__ == "__main__":
    main()
