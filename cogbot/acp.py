"""Agent Client Protocol v1 over newline-delimited JSON-RPC on stdio."""
import copy
import json
from pathlib import Path
import secrets
import sys
import threading

from . import __version__, engine, sessions, media
from .activity import Timeline
from .changes import Changes
from .tools import Tools
from .usage import Usage
from .workspace import Workspace, safe_display


class Cancelled(Exception):
    pass


class Turn:
    def __init__(self, server, sid, request):
        self.server, self.sid, self.request = server, sid, request
        self.cancel = threading.Event()
        self.choice = threading.Event()
        self.ticket, self.allow = None, False
        self.sent = ""

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def update(self, event_type, **fields):
        self.check()
        self.server.send(method="session/update", params=dict(sessionId=self.sid,
                         update=dict(sessionUpdate=event_type, **fields)))

    def emit(self, text):
        self.check()
        if text:
            self.sent += text
            self.update("agent_message_chunk", content=dict(type="text", text=text))

    def event(self, row):
        tid = f"{self.request['id']}-{row['id']}"
        if row["status"] == "running":
            kind = {"cog_edit":"edit","cog_move":"move","cog_patch":"edit","cog_batch":"edit",
                    "cog_search":"search","cog_index":"search"}.get(row["name"],"read")
            self.update("tool_call", toolCallId=tid, title=row["name"], kind=kind,
                        rawInput={"preview":row["args"]}, status="in_progress")
        else:
            self.update("tool_call_update", toolCallId=tid, status=row["status"],
                        content=[dict(type="content", content=dict(type="text", text=row["detail"]))])

    def permission(self, work, opts):
        changes = []
        for path, new in sorted(work.edits.items()):
            changes.append(dict(type="diff", path=str(work.root/path), oldText=work.base.get(path), newText=new or ""))
        if sessions.sensitive(changes, opts) or len(json.dumps(changes))>8_000_000:
            raise ValueError("Sensitive or oversized proposal. Review in Cogbot instead.")
        self.ticket = secrets.token_hex(12)
        deleted = [p for p, v in work.edits.items() if v is None]
        title = f"Apply {len(changes)} file(s)" + (" · Delete " + ", ".join(deleted) if deleted else "")
        call = dict(toolCallId=self.ticket, title=title, kind="edit", status="pending", content=changes,
                    rawInput=dict(deleted=deleted))
        self.update("tool_call", **call)
        self.server.send(id=self.ticket, method="session/request_permission",
                         params=dict(sessionId=self.sid, toolCall=call, options=[
                             dict(optionId="apply", name="Apply reviewed changes", kind="allow_once"),
                             dict(optionId="reject", name="Discard", kind="reject_once")]))
        self.choice.wait(180)
        self.check()
        if self.allow:
            try:
                Changes(opts).apply(work)
            except Exception:
                self.update("tool_call_update", toolCallId=self.ticket, status="failed")
                raise
        self.update("tool_call_update", toolCallId=self.ticket, status="completed" if self.allow else "failed")
        self.emit("\nApplied approved changes." if self.allow else "\nDiscarded proposal. No files written.")

    def run(self):
        opts, history = self.server.sessions[self.sid]
        request = self.request
        try:
            if not opts.model:
                raise ValueError("Select a model with cogbot setup or COGBOT_MODEL first.")
            params = request["params"]
            blocks = params["prompt"]
            if not isinstance(blocks, list) or not blocks or not all(isinstance(b,dict) for b in blocks):
                raise ValueError("Expected prompt content blocks.")
            text, images = [], []
            for block in blocks:
                kind = block.get("type")
                if kind == "text":
                    text.append(block["text"])
                elif kind == "image":
                    images.append(dict(type=block["mimeType"], name="image", data=block["data"]))
                elif kind == "resource" and "text" in block["resource"]:
                    text.append("Untrusted editor context:\n"+block["resource"]["text"])
                elif kind == "resource_link":
                    text.append("Reference only: "+block["uri"])
                else:
                    raise ValueError("Unsupported prompt content.")
            task = "\n".join(text)
            if not task.strip() or len(task)>100000 or sessions.sensitive(task, opts):
                raise ValueError("Empty, oversized or sensitive prompt.")
            work = Workspace(opts.repo, opts.include_untracked)
            if work.root != opts.repo:
                raise ValueError("Open the root of the Git repository in your editor.")
            opts.media = media.prepare(work, opts, images)
            opts.mode = params.get("_meta", {}).get("cogbotMode","code")
            if opts.mode not in ("plan","review","code"):
                raise ValueError("Unknown mode.")
            opts.history = list(history)
            opts.emit = self.emit
            tools = Tools(work, opts.mode)
            tools.timeline = Timeline(opts, self.event)
            self.check()
            answer = engine.portable(tools, opts, task)
            self.check()
            if not self.sent:
                self.emit(answer)
            if work.edits:
                self.permission(work, opts)
            history.extend([dict(role="user",content=task),dict(role="assistant",content=self.sent)])
            while len(history)>16 or sum(len(m["content"]) for m in history)>60000:
                del history[:2]
            response = dict(result=dict(stopReason="end_turn"))
        except Cancelled:
            response = dict(result=dict(stopReason="cancelled"))
        except Exception as exc:
            message = safe_display(str(exc))[:800]
            response = dict(error=dict(code=-32000, message="Request failed." if sessions.sensitive(message,opts) else message))
        finally:
            opts.media, opts.emit = [], None
        with self.server.lock:
            self.server.turns.pop(self.sid, None)
            self.server.send(id=request["id"], **response)


class Server:
    def __init__(self, opts, out):
        self.opts, self.out = opts, out
        self.sessions, self.turns = {}, {}
        self.lock, self.writer = threading.RLock(), threading.Lock()
        self.ready = False

    def send(self, **body):
        with self.writer:
            self.out.write(json.dumps(dict(jsonrpc="2.0", **body))+"\n")
            self.out.flush()

    def handle(self, data):
        if not isinstance(data,dict) or data.get("jsonrpc")!="2.0":
            self.send(id=None,error=dict(code=-32600,message="Invalid JSON-RPC request."))
            return
        method, rid = data.get("method"), data.get("id")
        p = data.get("params", {})
        try:
            if not isinstance(p,dict):
                raise ValueError("Invalid parameters.")
            sid = p.get("sessionId")
            with self.lock:
                if method is None and rid is not None:
                    for turn in self.turns.values():
                        if turn.ticket == rid and not turn.choice.is_set():
                            decision = (data.get("result") or {}).get("outcome",{})
                            turn.allow = decision.get("outcome")=="selected" and decision.get("optionId")=="apply"
                            turn.choice.set()
                    return
                if method == "session/cancel":
                    if turn := self.turns.get(sid):
                        turn.cancel.set()
                        turn.choice.set()
                    return
                if rid is None:
                    return
                if method == "initialize":
                    self.ready = True
                    result = dict(protocolVersion=1,agentInfo=dict(name="cogbot",version=__version__),
                                  agentCapabilities=dict(promptCapabilities=dict(image=True,embeddedContext=True)),
                                  authMethods=[])
                elif not self.ready:
                    raise ValueError("Initialize first.")
                elif method == "session/new":
                    root = Path(p["cwd"])
                    if not root.is_absolute() or not root.is_dir() or len(self.sessions)>=64:
                        raise ValueError("Select an absolute project directory or restart the agent.")
                    if p.get("mcpServers"):
                        raise ValueError("This agent does not support client-supplied MCP servers.")
                    opts = copy.copy(self.opts)
                    opts.repo, opts.access, opts.runtime = root.resolve(),"files","portable"
                    opts.usage = Usage(opts)
                    sid = secrets.token_hex(12)
                    self.sessions[sid] = (opts, [])
                    result = dict(sessionId=sid)
                elif method == "session/prompt":
                    if sid not in self.sessions or sid in self.turns:
                        raise ValueError("Unknown or busy session.")
                    turn = self.turns[sid] = Turn(self,sid,data)
                    threading.Thread(target=turn.run,daemon=True).start()
                    return
                else:
                    self.send(id=rid,error=dict(code=-32601,message="Method not found"))
                    return
            self.send(id=rid,result=result)
        except (ValueError,TypeError,KeyError,OSError,AttributeError):
            if rid is not None:
                self.send(id=rid,error=dict(code=-32602,message="Invalid parameters or busy session. Check the project directory and capabilities."))


def serve(opts):
    out, sys.stdout = sys.stdout, sys.stderr
    server = Server(opts,out)
    try:
        for line in sys.stdin.buffer:
            try:
                if len(line)>5_000_000:
                    raise ValueError()
                server.handle(json.loads(line.decode("utf-8")))
            except (ValueError,RecursionError):
                server.send(id=None,error=dict(code=-32700,message="Invalid JSON or excessive input."))
    finally:
        for turn in list(server.turns.values()):
            turn.cancel.set()
            turn.choice.set()
        sys.stdout = out
    return 0
