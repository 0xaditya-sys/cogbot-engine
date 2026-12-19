"""Exercise the installed command with real Hermes and loopback model responses."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import zipfile

seen = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, value, stream=False):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
        self.end_headers()
        if stream:
            self.wfile.write(("data: " + json.dumps(value) + "\n\ndata: [DONE]\n\n").encode())
        else:
            self.wfile.write(json.dumps(value).encode())

    def do_GET(self):
        self.respond({"data": [{"id": "test-cogbot"}]})

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if "messages" not in data:
            self.respond({"context_length": 32768})
            return
        messages = data["messages"]
        seen.append(data)
        reply = {"role": "assistant", "content": "Test completed"}
        if messages[-1]["role"] == "user" and "inspect-sample" in str(messages[-1]):
            reply.update(content=None, tool_calls=[{
                "type": "function", "id": "call_1", "function": {
                    "name": "cog_read", "arguments": json.dumps({"path": "hello.txt", "start": 1})}}])
        stream = bool(data.get("stream"))
        if stream and reply.get("tool_calls"):
            reply["tool_calls"][0]["index"] = 0
        reason = "tool_calls" if reply.get("tool_calls") else "stop"
        self.respond({"id": "chatcmpl-1", "created": 1234567890, "model": "test-cogbot",
                      "object": "chat.completion.chunk" if stream else "chat.completion",
                      "choices": [{"index": 0, "delta" if stream else "message": reply, "finish_reason": reason}],
                      "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}, stream)


with tempfile.TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    project = Path(temp) / "Example Project"
    project.mkdir()
    (project / "hello.txt").write_text("unique-file-result")
    executable = shutil.which("cogbot")
    assert executable, "Launcher not on PATH"
    def chat(text, *extra):
        result = subprocess.run([executable, "--provider", "local", "--port", str(server.server_port),
                                 "--model", "test-cogbot", *extra], input=text + "\n/exit\n",
                                cwd=project, text=True, timeout=180, check=True, stdout=subprocess.PIPE,
                                env=dict(os.environ, NO_COLOR="1"))
        print(result.stdout, flush=True)
        return result.stdout

    first = chat("/remember Use short comments\n/skills cogbot-regression\ninspect-sample\n/plan follow-up")
    assert "Saved project memory" in first and "hermes  /  code" in first
    assert "Inspect related code" in first, first
    assert any("Use short comments" in str(d["messages"]) for d in seen), "Memory missing from prompt"
    assert any("unique-file-result" in str(d["messages"]) for d in seen), "Missing native tool result"
    assert any("follow-up" in str(d["messages"]) and "inspect-sample" in str(d["messages"])
               for d in seen), "Lost multi-turn history"
    offered = [{tool["function"]["name"] for tool in d.get("tools", [])} for d in seen]
    assert any({"cog_edit", "cog_terminal", "cog_browser", "cog_delegate", "cog_skill_view"} <= names
               for names in offered), offered
    assert all("terminal" not in names and "browser_exec" not in names for names in offered)
    assert any("cog_read" in names and "cog_edit" not in names for names in offered)
    assert "Use short comments" in chat("/memory")
    assert "portable  /  code" in chat("/status", "--lite")
    project = Path(temp) / "Other Project"
    project.mkdir()
    (project / "other.txt").write_text("hello")
    assert "Use short comments" not in chat("/memory")
    with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as bundle:
        root, python = json.loads(bundle.read("runtime.json"))
    seen.clear()
    subprocess.run([python, "-I", str(Path(__file__).resolve().with_name("integrations.py")),
                    root, str(server.server_port)], cwd=project, stdin=subprocess.DEVNULL,
                   check=True, timeout=180)
    for worker in ("worker-one", "worker-two"):
        requests = [d for d in seen if worker in str(d["messages"])]
        assert requests, worker
        for data in requests:
            assert {t["function"]["name"] for t in data["tools"]} == {
                "cog_files", "cog_read", "cog_search", "cog_checks"}
    server.shutdown()
    print("Installed full Hermes and lightweight CLI passed.")
