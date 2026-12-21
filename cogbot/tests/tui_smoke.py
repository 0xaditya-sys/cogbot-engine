"""Exercise a real alternate screen, tool details and permissions via a PTY."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import pexpect


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msg = dict(role="assistant", content="Proposal ready.")
        if body["messages"][-1]["role"] == "user":
            args = json.dumps(dict(path="app.py",old="example",new="updated"))
            msg.update(content=None,tool_calls=[dict(id="edit",type="function",function=dict(name="cog_edit",arguments=args))])
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(json.dumps(dict(choices=[dict(message=msg,finish_reason="stop")])).encode())


with tempfile.TemporaryDirectory() as d, ThreadingHTTPServer(("127.0.0.1",0),Model) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    source=Path(d,"app.py")
    source.write_text("print('example')\n")
    p = pexpect.spawn(sys.executable, ["-I","cogbot/start.py","tui","--lite","--repo",d,
                      "--provider","local","--port",str(server.server_port),"--model","test","--no-save"],
                      timeout=12,encoding="utf8",dimensions=(36,112),
                      env=dict(os.environ, TERM="xterm-256color", PROMPT_TOOLKIT_NO_CPR="1"))
    try:
        p.expect("Ready")
        p.sendline("Update app.py")
        p.expect("Proposal ready")
        p.send("\x1bOR")
        p.expect("TOOLS")
        p.send("\r")
        p.expect("Proposed in memory")
        p.send("\x1bOS")
        p.expect("updated")
        p.send("\x1bOQ")
        p.expect("Proposal ready")
        p.sendline("/apply")
        p.expect("Type apply")
        assert "example" in source.read_text()
        p.sendline("apply")
        p.expect("Applied")
        assert "updated" in source.read_text()
        p.send("\x11")
        p.expect(pexpect.EOF)
        print("Full screen command, timeline, expansion, diff, approval and quit passed.")
    finally:
        p.close(force=True)
        server.shutdown()
