"""Reusable stdio language server over the reviewable project snapshot."""
import atexit
import hashlib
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


ACTIVE = None
LOCK = threading.RLock()


class Connection:
    def __init__(self, work, server, key):
        self.folder = tempfile.TemporaryDirectory(prefix="cogbot-lsp-")
        self.root = Path(self.folder.name).resolve()
        self.key, self.serial, self.initialized = key, 1, False
        self.opened = set()
        try:
            snapshot(work, self.root)
            self.proc = subprocess.Popen(server, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, cwd=self.root, env=host_env(self.root))
        except BaseException:
            self.folder.cleanup()
            raise


@atexit.register
def close():
    global ACTIVE
    with LOCK:
        if ACTIVE is None:
            return
        client, ACTIVE = ACTIVE, None
        proc = client.proc
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        finally:
            proc.stdin.close()
            proc.stdout.close()
            client.folder.cleanup()


def discover(work):
    families = {"python": ("pyright", "pylsp"), "javascript": ("typescript",),
                "typescript": ("typescript",), "cpp": ("clangd",), "c": ("clangd",),
                "go": ("go",), "rust": ("rust",)}
    found = {}
    for ext in sorted({Path(p).suffix for p in work.files()}):
        for name in families.get(LANGUAGES.get(ext, "").removesuffix("react"), ()):
            exe, *args = SERVERS[name]
            location = shutil.which(exe)
            if location and not Path(location).resolve().is_relative_to(work.root):
                found[ext] = [str(Path(location).resolve()), *args]
                break
    return found


def query(work, server, action, path, line=1, column=1):
    if isinstance(server, dict):
        server = server.get(Path(path).suffix)
    files = work.files()
    if not server or action not in METHODS or path not in files:
        raise ValueError("Enable /lsp first and select an indexed file and a supported query.")
    lines = files[path].splitlines() or [""]
    if not (1 <= line <= len(lines) and 1 <= column <= len(lines[line-1]) + 1):
        raise ValueError("Use 1-based line and column numbers inside the file.")
    offset = len(lines[line-1][:column-1].encode("utf-16-le")) // 2
    key = (str(work.root), tuple(server), tuple((p, hashlib.sha256(files[p].encode()).digest())
                                               for p in sorted(files)))
    with LOCK:
        global ACTIVE
        if ACTIVE is None or key != ACTIVE.key or ACTIVE.proc.poll() is not None:
            close()
            ACTIVE = Connection(work, server, key)
        client = ACTIVE
        proc, root = client.proc, client.root
        uri = (root / path).as_uri()
        timer = threading.Timer(25, proc.kill)
        timer.daemon = True
        timer.start()
        try:
            if not client.initialized:
                send(proc, id=1, method="initialize", params={"processId": None, "rootUri": root.as_uri(),
                     "capabilities": {"textDocument": {"documentSymbol": {"hierarchicalDocumentSymbolSupport": True}}}})
                client.capabilities = (wait(proc, 1, uri) or {}).get("capabilities", {})
                send(proc, method="initialized", params={})
                client.initialized = True
            push = action == "diagnostics" and "diagnosticProvider" not in client.capabilities
            if push and uri in client.opened:
                send(proc, method="textDocument/didClose", params={"textDocument": {"uri": uri}})
                client.opened.remove(uri)
            if uri not in client.opened:
                send(proc, method="textDocument/didOpen", params={"textDocument": {"uri": uri, "version": 1,
                     "languageId": LANGUAGES.get(Path(path).suffix, "plaintext"), "text": files[path]}})
                client.opened.add(uri)
            params = {"textDocument": {"uri": uri}}
            if action in ("hover", "definition", "references"):
                params["position"] = {"line": line-1, "character": offset}
            if action == "references":
                params["context"] = {"includeDeclaration": True}
            if push:
                result = wait(proc, None, uri)
            else:
                client.serial += 1
                send(proc, id=client.serial, method="textDocument/" + METHODS[action], params=params)
                result = wait(proc, client.serial, uri)
        except BaseException:
            close()
            raise
        finally:
            timer.cancel()
    text = json.dumps(result, ensure_ascii=False, indent=2).replace(root.as_uri() + "/", "")
    return "[sensitive output withheld]" if SECRET.search(text) else text[:16000]


def command(session, arg):
    opts, work = session.opts, session.work
    verb, _, value = arg.partition(" ")
    if not verb:
        print("Active", getattr(opts, "lsp", None) or "off")
        print("/lsp auto\n/lsp on " + " | ".join(SERVERS) + "\n/lsp off\n/lsp symbols PATH\n/lsp diagnostics PATH")
        print("/lsp hover|definition|references PATH LINE COLUMN")
    elif verb == "off":
        close()
        opts.lsp = None
        print("Language server off.")
    elif verb == "auto":
        selected = discover(work)
        if not selected:
            raise ValueError("No compatible installed language servers found outside this project.")
        authorize("Allow on-demand host language servers for this session? They can load project "
                  "plugins and access the network. " + ascii(selected), "allow")
        close()
        opts.lsp = selected
        print("Enabled on demand for " + ", ".join(selected))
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
        close()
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
