"""Model-visible tools. All writes are proposals. Test shortcuts need a user-supplied command."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading

from .patches import stage
from .workspace import SECRET, safe_display


PROMPT_LOCK = threading.Lock()


def schema(name, description, **fields):
    return dict(name=name, description=description, parameters={
        "type": "object", "properties": {k: {"type": v} for k, v in fields.items()},
        "required": list(fields), "additionalProperties": False})


def schemas(mode, test):
    result = [
        schema("cog_index", "Find relevant files and symbol declarations with line numbers. Use names or keywords.", query="string"),
        schema("cog_files", "List project text paths containing a substring. Use empty string for all. Offset starts at 0.", contains="string", offset="integer"),
        schema("cog_read", "Read up to 160 numbered lines of a file, starting at line 1 or later.", path="string", start="integer"),
        schema("cog_search", "Literal case-sensitive search across readable files.", text="string"),
        schema("cog_checks", "Show local credential and GitHub Actions hygiene warnings without secret values."),
    ]
    if mode == "code":
        result.append(schema("cog_patch", "Stage one unified diff across files. Use --- a/path (or --- /dev/null for creation), +++ b/path, exact @@ -start,count +start,count @@ hunks with context. No renames or deletions.", patch="string"))
        result.append(schema("cog_edit", "Propose replacing one unique exact string, preserving line endings. Use empty old only to create a file. Read back to verify.", path="string", old="string", new="string"))
        if test:
            result.append(schema("cog_test", "Request user approval to run their predefined test command against a temporary copy of proposed files."))
    return {s["name"]: s for s in result}


def run_test(work, command):
    """For trusted projects only. The copy prevents ordinary test writes to the original."""
    with PROMPT_LOCK:
        if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
            raise ValueError("Test requires an interactive terminal.")
        print(safe_display("Run on host in temporary copy: " + ascii(command)), file=sys.stderr)
        if input("This executes project code with your OS permissions. Type run to allow: ") != "run":
            raise ValueError("Test declined.")
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {"PATH", "LANG", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC"}}
    with tempfile.TemporaryDirectory(prefix="cogbot-test-") as folder:
        root = Path(folder)
        env.update(HOME=folder, USERPROFILE=folder, TMPDIR=folder, TEMP=folder, TMP=folder)
        for name, content in work.files().items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode())
        with tempfile.TemporaryFile() as log:
            result = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, timeout=90, check=False)
            log.seek(max(0, log.tell() - 8000))
            output = log.read().decode(errors="replace")
    return f"exit {result.returncode}\n" + ("[sensitive output withheld]" if SECRET.search(output) else output)


class Tools:
    def __init__(self, work, mode, test=None):
        self.work = work
        self.schemas = schemas(mode, test)
        self.test = test
        self.test_results = []

    def call(self, name, args):
        with self.work.lock:
            try:
                fields = self.schemas[name]["parameters"]["properties"]
                if not isinstance(args, dict) or args.keys() != fields.keys():
                    raise ValueError("Wrong arguments.")
                for k, v in args.items():
                    if fields[k]["type"] == "integer":
                        if type(v) is not int or v < 0:
                            raise ValueError("Use a non-negative integer.")
                    elif not isinstance(v, str):
                        raise ValueError("Expected a string.")
                print(safe_display(f"  · {name} {args.get('path', '')}"), file=sys.stderr)
                output = self.execute(name, **args)
                return json.dumps({"result": output[:16000], "truncated": len(output) > 16000})
            except (ValueError, KeyError, OSError, subprocess.SubprocessError, EOFError) as exc:
                return json.dumps({"error": str(exc)[:500]})

    def execute(self, name, **args):
        if name == "cog_index":
            return self.work.index().search(args["query"]) or "No matches. Try cog_search."
        if name == "cog_patch":
            return stage(self.work, args["patch"])
        files = self.work.files()
        if name == "cog_files":
            paths = sorted(p for p in files if args["contains"] in p)
            start = args["offset"]
            return f"{len(paths)} matches\n" + "\n".join(paths[start:start + 150])
        if name == "cog_read":
            lines = files[args["path"]].splitlines(keepends=True)
            start = max(1, args["start"])
            return "".join(f"{i}|{v}" for i, v in enumerate(lines[start-1:start+159], start))
        if name == "cog_search":
            hits = []
            for path, content in files.items():
                for i, line in enumerate(content.splitlines(), 1):
                    if args["text"] in line:
                        hits.append(f"{path}:{i} {line[:240]}")
                        if len(hits) >= 50:
                            return "\n".join(hits) + "\nLimit reached. Narrow search."
            return "\n".join(hits) or "No matches"
        if name == "cog_checks":
            return "\n".join(self.work.alerts) or "No local heuristic warnings on reviewed input."
        if name == "cog_edit":
            return self.work.edit(**args)
        if name == "cog_test":
            output = run_test(self.work, self.test)
            self.test_results.append((dict(self.work.edits), output.splitlines()[0]))
            print(safe_display(output), file=sys.stderr)
            return output
        raise ValueError("Tool unavailable.")
