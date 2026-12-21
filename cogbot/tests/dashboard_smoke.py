"""End-to-end test for the distributable app using a disposable repo and loopback model."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import Request, urlopen


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"role": "assistant",
                               "content": "A tiny test project."}, "finish_reason": "stop"}],
                               "usage": {"prompt_tokens": 7, "completion_tokens": 5}}).encode())


def exercise(link, repo):
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        p = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.set_default_timeout(10000)
        p.goto(link)
        def click(label):
            p.get_by_role("button", name=label, exact=True).click()
        expect(p.locator("#root")).to_have_text(repo.name)
        p.screenshot(animations="disabled", path="captures/workspace.png")
        p.keyboard.press("Control+k")
        p.locator("#lookup").fill("two.txt")
        expect(p.locator("#results button")).to_have_count(1)
        p.keyboard.press("ArrowDown")
        expect(p.locator("#results button")).to_be_focused()
        p.keyboard.press("Escape")
        assert p.evaluate("typeof window.Terminal") == "function"
        p.locator("#upload").set_input_files(dict(name="notes.txt", mimeType="text/plain", buffer=b"extra context"))
        expect(p.locator("#attachments")).to_contain_text("notes.txt")
        p.locator("[data-act=removeUpload]").click()
        p.evaluate("""() => {
          const transfer=new DataTransfer();
          transfer.items.add(new File(['sample'], 'dropped.txt', {type:'text/plain'}));
          document.dispatchEvent(new DragEvent('drop',{dataTransfer:transfer}));
        }""")
        expect(p.locator("#attachments")).to_contain_text("dropped.txt")
        p.locator("[data-act=removeUpload]").click()
        p.get_by_label("Message Cogbot").press("@")
        p.locator("#filter").fill("one.txt")
        p.keyboard.press("Enter")
        expect(p.locator("#attachments")).to_contain_text("one.txt")
        p.locator("#attachments button").click()
        p.get_by_label("Message Cogbot").press("/")
        click("Explore codebase")
        click("Send (Enter)")
        expect(p.locator(".assistant")).to_contain_text("A tiny test project.")
        click("Fork thread")
        expect(p.locator("#recent button")).to_have_count(2)
        p.keyboard.press("Control+Shift+f")
        p.get_by_label("Search messages", exact=True).fill("tiny test")
        click("Find")
        expect(p.locator("#historyResults button")).to_have_count(2)
        p.locator("#historyResults button").last.click()
        expect(p.locator("#recent button").last).to_have_class("active")
        click("Usage")
        expect(p.locator("#content")).to_contain_text("7 input")
        expect(p.locator("#repoName")).to_have_text(repo.name)
        p.locator("#repoToggle").click()
        expect(p.locator("#recent")).to_be_hidden()
        p.locator("#repoToggle").click()
        expect(p.locator("#recent")).to_contain_text("Explain this codebase")
        p.keyboard.press("Control+p")
        p.locator("#filter").fill("one.txt")
        p.keyboard.press("Enter")
        expect(p.get_by_label("Code editor")).to_have_value("before\n")
        click("Close panel")
        click("Files")
        for path in ("one.txt", "two.txt"):
            click(path)
            expect(p.locator("#editorPath")).to_have_text(path)
            editor = p.get_by_label("Code editor")
            expect(editor).to_have_value("before\n")
            editor.fill("after\n")
            expect(p.get_by_role("button",name="Stage edit")).to_be_enabled()
            click("Stage edit")
            expect(p.locator("#file .pass")).to_have_text("Staged")
            expect(editor).to_be_editable()
            expect(p.locator("#tree .changed")).to_have_count(1 if path == "one.txt" else 2)
            assert (repo / path).read_text() == "before\n"
        click("Review changes")
        expect(p.locator(".fileDiff")).to_have_count(2)
        click("Split view")
        expect(p.locator(".compare .plus")).to_have_count(2)
        p.locator(".pickHunk").last.check()
        click("Keep only selected")
        expect(p.locator(".fileDiff")).to_have_count(1)
        expect(p.locator(".fileDiff summary")).to_have_text("two.txt")
        assert all((repo / name).read_bytes() == b"before\n" for name in ("one.txt","two.txt"))
        click("Undo selection")
        expect(p.locator(".fileDiff")).to_have_count(2)
        p.keyboard.press("Control+Shift+z")
        expect(p.locator(".fileDiff")).to_have_count(1)
        p.keyboard.press("Control+z")
        expect(p.locator(".fileDiff")).to_have_count(2)
        p.screenshot(animations="disabled", path="captures/review.png")
        click("Unified")
        p.locator(".fileDiff .plus").first.click()
        p.locator("#feedback").fill("Explain this change")
        click("Save comment")
        expect(p.locator(".reviewNote")).to_have_text("Explain this change")
        click("Apply all")
        click("Apply changes")
        expect(p.locator("#content")).to_contain_text("No proposed changes")
        assert all((repo / name).read_text() == "after\n" for name in ("one.txt","two.txt"))
        click("Terminal (Ctrl + backtick)")
        cmd = p.get_by_label("Terminal command")
        cmd.fill("cat one.txt")
        cmd.press("Enter")
        click("Approve")
        expect(p.locator("#log")).to_contain_text("after")
        click("Terminal (Ctrl + backtick)")
        click("GitHub")
        expect(p.locator("#git")).to_contain_text("one.txt")
        click("Agents")
        expect(p.locator("#content")).to_contain_text("Parallel task")
        click("Parallel task")
        expect(p.locator("#mode")).to_contain_text("Parallel")
        click("Settings")
        expect(p.locator("#modelId")).to_have_value("loopback")
        click("Close")
        p.set_viewport_size({"width": 390, "height": 844})
        p.reload()
        expect(p.locator("#root")).to_have_text(repo.name)
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        p.screenshot(animations="disabled", path="captures/mobile.png")
        assert not errors, errors
        browser.close()


def main():
    with tempfile.TemporaryDirectory() as home, ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        repo = Path(home) / "cogbot-engine"
        repo.mkdir()
        for name in ("one.txt","two.txt"):
            (repo / name).write_bytes(b"before\n")
        subprocess.run(["git","init","-b","main"], cwd=repo, check=True)
        subprocess.run(["git","add","."], cwd=repo, check=True)
        app = [sys.argv[1]] if len(sys.argv)>1 else [sys.executable, "-I", "cogbot/start.py"]
        cmd = [*app,"web","--lite","--no-open","--repo",str(repo),"--sandbox","docker" if len(sys.argv)>1 else "host",
               "--provider","local","--model","loopback","--port",str(server.server_port)]
        with subprocess.Popen(cmd, env=dict(os.environ, HOME=home, USERPROFILE=home, PYTHONUTF8="1"),
                              stdout=subprocess.PIPE, text=True, errors="replace") as child:
            try:
                assert "Cogbot web" in child.stdout.readline()
                link = child.stdout.readline().strip()
                url, token = link.split("#")
                for path in ("","style.css","app.js","mark.svg"):
                    assert urlopen(url+path, timeout=5).read()
                req = Request(url+"api", data=b'{"action":"state"}', headers={
                    "Origin":url.rstrip("/"), "Content-Type":"application/json", "Authorization":"Bearer "+token})
                assert json.load(urlopen(req,timeout=10))["project"] == repo.name
                if len(sys.argv)==1:
                    exercise(link, repo)
                else:
                    def post(**data):
                        req.data = json.dumps(data).encode()
                        return json.load(urlopen(req,timeout=15))

                    chat = post(action="ask",text="Describe the project",mode="plan",rev=0)
                    assert chat["state"]["messages"][-1]["content"] == "A tiny test project."
                    post(action="start",text="Update one.txt",rev=1)
                    for _ in range(80):
                        task = post(action="live")["tasks"][0]
                        if task["finished"]:
                            break
                        time.sleep(.25)
                    # The stub never submits edits. The worker must surface the failed review.
                    assert task["status"] == "needs-review", task["status"]
            finally:
                child.terminate()
                server.shutdown()


if __name__ == "__main__":
    main()
