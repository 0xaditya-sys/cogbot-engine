"""Short-lived stdio language server over the reviewable project snapshot."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from .runner import authorize, host_env, snapshot
from .workspace import safe_display, SECRET

SERVERS = {
    "pyright": ("pyright-langserver", "--stdio"), "pylsp": ("pylsp",),
    "typescript": ("typescript-language-server", "--stdio"), "clangd": ("clangd", "--background-index=0"),
    "rust": ("rust-analyzer",), "go": ("gopls", "serve"),
}
LANGUAGES = {".py": "python", ".ts": "typescript", ".tsx": "typescriptreact", ".js": "javascript",
             ".jsx": "javascriptreact", ".cpp": "cpp", ".cc": "cpp", ".h": "cpp", ".c": "c",
             ".rs": "rust", ".go": "go"}
METHODS = {"symbols": "documentSymbol", "hover": "hover", "definition": "definition",
           "references": "references", "diagnostics": "diagnostic"}


def send(proc, **message):
    data = json.dumps(dict(jsonrpc="2.0", **message)).encode()
    proc.stdin.write(f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
    proc.stdin.flush()


def receive(proc):
    length = None
    for _ in range(32):
        header = proc.stdout.readline(8192)
        if header in (b"\r\n", b"\n"):
            break
        if not header:
            raise ValueError("Language server closed the connection or timed out.")
        if header.lower().startswith(b"content-length:"):
            length = int(header.split(b":", 1)[1])
    if length is None or not 0 < length <= 4_000_000:
        raise ValueError("Invalid language server response length.")
    return json.loads(proc.stdout.read(length))


def wait(proc, request, uri):
    for _ in range(500):
        msg = receive(proc)
        method = msg.get("method")
        if method and "id" in msg:
            if method == "workspace/configuration":
                result = [None] * len(msg.get("params", {}).get("items", []))
            elif method == "workspace/applyEdit":
                result = {"applied": False}
            else:
                result = None
            send(proc, id=msg["id"], result=result)
        elif method == "textDocument/publishDiagnostics" and request is None:
            if msg["params"]["uri"] == uri:
                return msg["params"]["diagnostics"]
        elif not method and request is not None and msg.get("id") == request:
            if msg.get("error"):
                raise ValueError("Language server rejected this query. Check language and feature support.")
            return msg.get("result")
    raise ValueError("Too many language server messages.")


def query(work, server, action, path, line=1, column=1):
    files = work.files()
    if not server or action not in METHODS or path not in files:
        raise ValueError("Enable /lsp first and select an indexed file and a supported query.")
    lines = files[path].splitlines() or [""]
    if not (1 <= line <= len(lines) and 1 <= column <= len(lines[line-1]) + 1):
        raise ValueError("Use 1-based line and column numbers inside the file.")
    offset = len(lines[line-1][:column-1].encode("utf-16-le")) // 2
    with tempfile.TemporaryDirectory(prefix="cogbot-lsp-") as folder:
        root = Path(folder).resolve()
        snapshot(work, root)
        uri = (root / path).as_uri()
        proc = subprocess.Popen(server, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, cwd=root, env=host_env(root))
        timer = threading.Timer(25, proc.kill)
        timer.start()
        try:
            send(proc, id=1, method="initialize", params={"processId": None, "rootUri": root.as_uri(),
                 "capabilities": {"textDocument": {"documentSymbol": {"hierarchicalDocumentSymbolSupport": True}}}})
            init = wait(proc, 1, uri) or {}
            send(proc, method="initialized", params={})
            send(proc, method="textDocument/didOpen", params={"textDocument": {"uri": uri, "version": 1,
                 "languageId": LANGUAGES.get(Path(path).suffix, "plaintext"), "text": files[path]}})
            params = {"textDocument": {"uri": uri}}
            if action in ("hover", "definition", "references"):
                params["position"] = {"line": line-1, "character": offset}
            if action == "references":
                params["context"] = {"includeDeclaration": True}
            if action == "diagnostics" and "diagnosticProvider" not in init.get("capabilities", {}):
                result = wait(proc, None, uri)
            else:
                send(proc, id=2, method="textDocument/" + METHODS[action], params=params)
                result = wait(proc, 2, uri)
            send(proc, id=3, method="shutdown", params=None)
            send(proc, method="exit")
        finally:
            timer.cancel()
            if proc.poll() is None:
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            proc.stdin.close()
            proc.stdout.close()
    text = json.dumps(result, ensure_ascii=False, indent=2).replace(root.as_uri() + "/", "")
    return "[sensitive output withheld]" if SECRET.search(text) else text[:16000]


def command(session, arg):
    opts, work = session.opts, session.work
    verb, _, value = arg.partition(" ")
    if not verb:
        print("Active", getattr(opts, "lsp", None) or "off")
        print("/lsp on " + " | ".join(SERVERS) + "\n/lsp off\n/lsp symbols PATH\n/lsp diagnostics PATH")
        print("/lsp hover|definition|references PATH LINE COLUMN")
    elif verb == "off":
        opts.lsp = None
        print("Language server off.")
    elif verb == "on":
        if value not in SERVERS:
            raise ValueError("Choose an installed server with /lsp.")
        exe, *args = SERVERS[value]
        binary = shutil.which(exe)
        if not binary or Path(binary).resolve().is_relative_to(work.root):
            raise ValueError(f"Install {exe} on PATH outside this project first.")
        binary = str(Path(binary).resolve())
        authorize(f"Allow {binary} for this session? Language servers run on the host, can load project "
                  "plugins and have network access. Model queries will use a temporary project copy.", "allow")
        opts.lsp = [binary, *args]
        print("Enabled " + value)
    else:
        line = column = 1
        if verb in ("hover", "definition", "references"):
            value, row, col = value.rsplit(" ", 2)
            line, column = int(row), int(col)
        if not work.edits:
            session.refresh()
        print(safe_display(query(session.work, getattr(opts, "lsp", None), verb, value, line, column)))
