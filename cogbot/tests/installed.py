"""Exercise the installed command with real Hermes and loopback model responses."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import time
import shutil
import subprocess
import tempfile
import threading
import zipfile

seen = []
received = threading.Event()
timed_out = threading.Event()


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, value, stream=False):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
        self.end_headers()
        if stream:
            choice = value["choices"][0]
            if choice["delta"].get("content") == "stream-finish":
                first = dict(value, choices=[{"index": 0, "finish_reason": None, "delta": {
                    "role": "assistant", "content": "stream-start\n"}}])
                self.wfile.write(("data: " + json.dumps(first) + "\n\n").encode())
                self.wfile.flush()
                if not received.wait(12):
                    timed_out.set()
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
        if "stream-probe" in str(messages[-1]):
            reply["content"] = "stream-finish"
        if messages[-1]["role"] == "user" and "AssertionError" in str(messages[-1]):
            reply.update(content=None, tool_calls=[{
                "type": "function", "id": "call_repair", "function": {
                    "name": "cog_edit", "arguments": json.dumps({
                        "path": "example.py", "old": "return x", "new": "return x * 2"})}}])
        if messages[-1]["role"] == "user" and "patch-sample" in str(messages[-1]):
            diff = "--- a/main.py\n+++ b/main.py\n@@ -1 +1 @@\n-def greet(): pass\n+def greet(): return 1\n"
            reply.update(content=None, tool_calls=[{
                "type": "function", "id": "call_patch", "function": {
                    "name": "cog_patch", "arguments": json.dumps({"patch": diff})}}])
        if messages[-1]["role"] == "user" and "inspect-sample" in str(messages[-1]):
            reply.update(content=None, tool_calls=[{
                "type": "function", "id": "call_1", "function": {
                    "name": "cog_read", "arguments": json.dumps({"path": "hello.txt", "start": 1})}}])
        if messages[-1]["role"] == "user" and "structured-probe" in str(messages[-1]):
            reply["content"] = json.dumps({"edits": [
                {"path":"main.py", "old":"return 1", "new":"return 2"},
                {"path":"hello.txt", "old":"unique-file-result", "new":"review-batch"}]})
        if messages[-1]["role"] == "user" and "unfulfilled-probe" in str(messages[-1]):
            reply["content"] = "I changed the greeting."
        if messages[-1]["role"] == "user" and "No new changes were actually staged" in str(messages[-1]):
            reply.update(content=None, tool_calls=[{
                "type":"function", "id":"call_recovered", "function": {
                    "name":"cog_edit", "arguments":json.dumps({
                        "path":"hello.txt", "old":"unique-file-result", "new":"recovered-proposal"})}}])
        if messages[-1]["role"] == "user" and "task-worker-probe" in str(messages[-1]):
            prompt = str(messages[-1])
            if "Plan the implementation" in prompt:
                reply["content"] = json.dumps([dict(ids=[1], action="Update greet", check="Returns 9", files=["main.py"])])
            elif "Independently review" in prompt:
                reply["content"] = json.dumps([dict(id=1, met=True, reason="Updated greet", path="main.py",
                                                     evidence="def greet(): return 9")])
            else:
                reply.update(content=None, tool_calls=[{
                    "type":"function", "id":"call_worker", "function": {
                        "name":"cog_edit", "arguments":json.dumps({
                            "path":"main.py", "old":"return 1", "new":"return 9"})}}])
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
    (project / "main.py").write_text("def greet(): pass\n")
    executable = shutil.which("cogbot")
    assert executable, "Launcher not on PATH"
    for extra in ([], ["--lite"]):
        received.clear()
        with subprocess.Popen([executable, "--provider", "local", "--port", str(server.server_port),
                               "--model", "test-cogbot", *extra, "plan", "stream-probe"],
                              cwd=project, text=True, stdout=subprocess.PIPE,
                              stdin=subprocess.DEVNULL) as proc:
            def capture():
                for line in proc.stdout:
                    output.append(line)
                    if "stream-start" in line:
                        received.set()
            output = []
            reader = threading.Thread(target=capture, daemon=True)
            reader.start()
            assert proc.wait(timeout=120) == 0
            reader.join(timeout=10)
            result = "".join(output)
            print(result, flush=True)
            assert not timed_out.is_set() and received.is_set(), "Response was buffered"
            assert result.count("stream-start") == result.count("stream-finish") == 1
    seen.clear()
    def chat(text, *extra):
        result = subprocess.run([executable, "--provider", "local", "--port", str(server.server_port),
                                 "--model", "test-cogbot", *extra], input=text + "\n/exit\n",
                                cwd=project, text=True, timeout=180, check=True, stdout=subprocess.PIPE,
                                env=dict(os.environ, NO_COLOR="1"))
        print(result.stdout, flush=True)
        return result.stdout

    first = chat("/rates 1 2\n/remember Use short comments\n/skills cogbot-regression\ninspect-sample\n/plan follow-up\n/usage")
    assert "Saved project memory" in first and "full  /  code" in first
    assert "hermes" not in first.casefold(), "Unexpected runtime branding"
    assert "Usage this launch" in first and "300 in" in first and "$0.000360" in first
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
    assert "greet:1" in chat("/index greet\npatch-sample\n/diff")
    assert "pass" in (project / "main.py").read_text()
    resumed = chat("/diff\n/apply\napply\n/plan verify-saved", "--resume")
    assert "Resumed" in resumed and "+def greet(): return 1" in resumed
    assert (project / "main.py").read_text() == "def greet(): return 1\n"
    assert any("verify-saved" in str(d["messages"]) and "patch-sample" in str(d["messages"]) for d in seen)
    print("Streaming, index, patch, resume and approval passed.")
    seen.clear()
    shown = chat("Edit main.py and hello.txt structured-probe\n/diff\n/discard", "--provider", "ollama", "--no-save")
    assert "review-batch" in shown and "return 2" in shown, shown
    assert (project/"hello.txt").read_text() == "unique-file-result"
    assert any(d.get("response_format", {}).get("type") == "json_schema" and not d.get("tools")
               for d in seen), "Missing structured response schema"
    seen.clear()
    result = chat("Edit hello.txt unfulfilled-probe\n/diff\n/discard", "--no-save")
    assert "recovered-proposal" in result, result
    retry = next(d for d in seen if "No new changes were actually staged" in str(d["messages"]))
    assert all(t["function"]["name"] not in ("cog_terminal", "cog_test", "cog_browser", "cog_delegate")
               for t in retry["tools"]), "Retry gained access"
    print("Structured two-file proposals and automatic file-only retry passed.")
    seen.clear()
    started = chat("/background Change greet to return 9 task-worker-probe")
    task = re.search(r"Task ([0-9a-f]{12}) ", started)[1]
    until = time.monotonic() + 120
    while time.monotonic() < until:
        time.sleep(1)
        listing = chat("/tasks")
        if task + "  untested" in listing:
            break
        assert "paused" not in listing, chat("/task " + task)
    else:
        raise AssertionError(chat("/task " + task))
    shown = chat("/collect " + task + "\n/diff\n/discard")
    assert "supported" in shown and "+def greet(): return 9" in shown, shown
    assert (project/"main.py").read_text() == "def greet(): return 1\n"
    assert any("Independently review" in str(d["messages"]) for d in seen)
    assert all(not {"cog_terminal", "cog_test", "cog_delegate", "cog_browser"} &
               {t["function"]["name"] for t in d.get("tools", [])} for d in seen)
    print("Detached full Hermes worker, persisted checklist and re-opened proposal passed.")
    project = Path(temp) / "Other Project"
    project.mkdir()
    (project / "other.txt").write_text("hello")
    assert "Use short comments" not in chat("/memory")
    if os.environ.get("COGBOT_TEST_SLOT"):
        root = os.environ["COGBOT_TEST_SLOT"]
        python = Path(root) / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    else:
        with zipfile.ZipFile(Path.home() / ".cogbot" / "cogbot.pyz") as bundle:
            root, python = json.loads(bundle.read("runtime.json"))
    # This test needs both the Hermes dependencies and the test checkout.
    # Use a separate process to keep registry changes out of the CLI session.
    registry_check = """import sys, unittest
sys.path[:0] = sys.argv[1:3]
unittest.main(module=None, argv=['registry', 'test_cogbot.Fixture.test_hermes_tool_dispatch'], verbosity=2)
"""
    subprocess.run([python, "-I", "-c", registry_check, root, str(Path(__file__).resolve().parent)],
                   env=dict(os.environ, COGBOT_TEST_HERMES="1", HERMES_HOME=str(project.parent / "registry")),
                   cwd=project, check=True, timeout=90)
    seen.clear()
    subprocess.run([python, "-I", str(Path(__file__).resolve().with_name("parsers.py")), root],
                   cwd=project, check=True, timeout=90)
    subprocess.run([python, "-I", str(Path(__file__).resolve().with_name("integrations.py")),
                    root, str(server.server_port)], cwd=project, stdin=subprocess.DEVNULL,
                   check=True, timeout=180)
    for worker in ("worker-one", "worker-two"):
        requests = [d for d in seen if worker in str(d["messages"])]
        assert requests, worker
        for data in requests:
            assert {t["function"]["name"] for t in data["tools"]} == {
                "cog_impact", "cog_index", "cog_files", "cog_read", "cog_search", "cog_checks"}
    if os.getenv("COGBOT_LIVE_DOCKER"):
        calls = [d for d in seen if "AssertionError" in str(d["messages"])]
        assert len(calls) >= 2, "Missing Hermes repair or follow-up"
        for call in calls:
            assert {t["function"]["name"] for t in call["tools"]} == {
                "cog_impact", "cog_index", "cog_files", "cog_read", "cog_search", "cog_checks", "cog_edit", "cog_patch", "cog_batch", "cog_move"}
    server.shutdown()
    print("Installed full Hermes and lightweight CLI passed.")
