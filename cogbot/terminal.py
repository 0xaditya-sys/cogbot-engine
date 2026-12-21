"""An explicitly started, disposable Docker shell with a bounded text stream."""
import codecs
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading

from . import runner
from .workspace import SECRET


# Docker CLI forwards a byte stream even when Cogbot itself has no console.
# Allocate the PTY inside the unprivileged container so full reads, interactive
# programs and Ctrl+C work from Electron as well as a terminal-launched server.
PTY = """if command -v script >/dev/null; then
    exec script -qefc /bin/sh /dev/null
elif command -v python3 >/dev/null; then
    exec python3 -Ic 'import pty; pty.spawn(["/bin/sh","-i"])'
else
    echo "Install util-linux script or python3 in the selected image."
    exit 1
fi"""


class Terminal:
    def __init__(self, work):
        if work.sandbox != "docker":
            raise ValueError("Persistent shells require Docker isolation.")
        self.exe = shutil.which("docker")
        if not self.exe or not Path(self.exe).is_absolute():
            raise ValueError("Install Docker and pull the selected Linux image first.")
        self.name = "cogbot-shell-" + secrets.token_hex(10)
        self.lock = threading.Lock()
        self.log = ""
        self.position = 0
        self.proc = None
        args = runner.docker_args(self.exe, work.image, self.name, ["sleep", "3600"])
        runner.authorize("Open a persistent shell for up to 60 minutes? Typed input runs without "
                         "further prompts in this one container. It starts with the current proposal. "
                         "Network is off. Changes are discarded at exit.\n" + work.image, "shell")
        # The engine never mounts a user's workspace into a container.
        # Windows holds a directory open for the life of processes started in it.
        self.folder = tempfile.TemporaryDirectory()
        cwd = self.folder.name
        with tempfile.TemporaryFile() as stream:
            runner.archive(work, stream)
            stream.seek(0)
            # Use a foreground process so the input tar stream is consumed before
            # the interactive shell starts. No local shell, bind mounts or host tty.
            init = args.index("-c") + 1
            args[init] = 'tar -xf - && echo COGBOT_READY && exec "$@" </dev/null'
            self.owner = subprocess.Popen(args, cwd=cwd, stdin=stream, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT)
            ready = threading.Event()

            def wait_for_start():
                if self.owner.stdout.readline().strip() == b"COGBOT_READY":
                    ready.set()
            start = threading.Thread(target=wait_for_start, daemon=True)
            start.start()
            start.join(20)
            try:
                if not ready.is_set():
                    raise ValueError("Shell startup failed. Check Docker and the selected image.")
                self.proc = subprocess.Popen(
                    [self.exe, "exec", "-i", "--user=65534:65534", "--workdir=/work",
                     "--env=TERM=xterm-256color", "--env=COLUMNS=80", "--env=LINES=24", self.name, "/bin/sh", "-c", PTY], cwd=cwd, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
                threading.Thread(target=self.read, daemon=True).start()
            except BaseException:
                self.close()
                raise

    def read(self):
        decoder = codecs.getincrementaldecoder("utf8")("replace")
        with self.proc.stdout as pipe:
            while chunk := pipe.read(4096):
                self.append(decoder.decode(chunk))
        self.append("\n[Shell ended]\n")

    def append(self, text):
        with self.lock:
            self.log = (self.log + text)[-48000:]
            self.position += len(text.encode("utf-16-le")) // 2

    def view(self):
        with self.lock:
            raw = "[sensitive output withheld]" if SECRET.search(self.log) else self.log
            return dict(running=self.proc.poll() is None, position=self.position, id=self.name,
                        output=raw.replace("\r", ""), raw=raw)

    def send(self, text, raw=False):
        if len(text.encode()) > 4096 or "\0" in text or self.proc.poll() is not None:
            raise ValueError("Shell stopped or input too large.")
        self.proc.stdin.write((text if raw or text=="\x03" else text+"\n").encode())
        self.proc.stdin.flush()

    def close(self):
        if self.proc:
            self.proc.stdin.close()
        try:
            subprocess.run([self.exe, "rm", "-f", self.name], timeout=10, capture_output=True)
        finally:
            for proc in (self.proc, self.owner):
                if proc:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=5)
            self.owner.stdout.close()
            self.folder.cleanup()
