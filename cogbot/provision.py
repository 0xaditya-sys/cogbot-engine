"""Install hash-locked, private parser wheels alongside the Hermes environment."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile


def location():
    # The interpreter is never the user's project Python. Managed and checkout
    # installs use -I and the private interpreter selected by the launcher.
    return Path(sys.prefix).with_name(Path(sys.prefix).name + "-cogbot-analysis-v1")


def enable():
    if sys.prefix != sys.base_prefix and sys.flags.isolated:
        directory = location()
        if directory.is_dir() and str(directory) not in sys.path:
            sys.path.append(str(directory))


def install(uv):
    if sys.prefix == sys.base_prefix or not sys.flags.isolated:
        raise RuntimeError("Expected the isolated Cogbot interpreter.")
    lock = Path(__file__).with_name("analysis.lock")
    digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    dest = location()
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
            folder = Path(scratch) / "packages"
            subprocess.run([uv, "--no-config", "pip", "install", "--python", sys.executable,
                            "--target", str(folder), "--only-binary=:all:", "--require-hashes",
                            "--no-deps", "-r", str(lock)], check=True)
            (folder / "lock.id").write_text(digest)
            folder.rename(dest)
    if (dest / "lock.id").read_text() != digest:
        raise RuntimeError("Unexpected Cogbot parser lock. Reinstall in a clean environment.")
    enable()
    import numpy
    import tree_sitter as ts
    import tree_sitter_go as go
    import tree_sitter_javascript as js
    import tree_sitter_rust as rust
    import tree_sitter_typescript as typescript
    for grammar in (go.language, js.language, rust.language, typescript.language_typescript, typescript.language_tsx):
        ts.Parser(ts.Language(grammar())).parse(b"")
    print(f"Code parsers ready. Local semantic matrix support {numpy.__version__}.")


if __name__ == "__main__":
    install(sys.argv[1])
