"""Model-visible tools. All writes are proposals. Test shortcuts need a user-supplied command."""
import json
import subprocess
import sys
from . import lsp, ui
from .focus import check_python, validate_imports
from .syntax import check_syntax
from .proposals import parameters, stage_batch
from .patches import stage
from .runner import PROMPT_LOCK, protected, run_test
from .workspace import safe_display


def schema(name, description, **fields):
    return dict(name=name, description=description, parameters={
        "type": "object", "properties": {k: {"type": v} for k, v in fields.items()},
        "required": list(fields), "additionalProperties": False})


def schemas(mode, test):
    result = [
        schema("cog_impact", "Find direct imports, callers and tests for an indexed project path.", path="string"),
        schema("cog_index", "Find files by symbol, find:description for semantic retrieval, trace:[path:]symbol for call chains, or map: for central files.", query="string"),
        schema("cog_files", "List project text paths containing a substring. Use empty string for all. Offset starts at 0.", contains="string", offset="integer"),
        schema("cog_read", "Read up to 160 numbered lines of a file, starting at line 1 or later.", path="string", start="integer"),
        schema("cog_search", "Literal case-sensitive search across readable files.", text="string"),
        schema("cog_checks", "Show local credential and GitHub Actions hygiene warnings without secret values."),
    ]
    if mode == "code":
        result.append(dict(name="cog_batch", parameters=parameters(),
                           description="Stage 1-12 ordered, exact path/old/new replacements together across files. All revert on any error."))
        result.append(schema("cog_move", "Stage a file move and static import updates. Use empty destination to delete an existing file. Always review affected callers.", path="string", destination="string"))
        result.append(schema("cog_patch", "Stage one unified diff across files. Use --- a/path (or --- /dev/null for creation), +++ b/path, exact @@ -start,count +start,count @@ hunks with context. No renames or deletions.", patch="string"))
        result.append(schema("cog_edit", "Propose replacing one unique exact string, preserving line endings. Use empty old only to create a file. Success means staged for human review.", path="string", old="string", new="string"))
        if test:
            result.append(schema("cog_test", "Request user approval to run their predefined test command against a temporary copy of proposed files."))
    return {s["name"]: s for s in result}


class Tools:
    def __init__(self, work, mode, test=None, server=None):
        self.work = work
        self.schemas = schemas(mode, test)
        self.server = server
        if server:
            self.schemas["cog_lsp"] = schema("cog_lsp", "Query symbols, hover, definition, references or diagnostics in a snapshot. Use 1-based line and column, both 1 for whole-file queries.",
                                              action="string", path="string", line="integer", column="integer")
        self.write_scope = None
        self.guard_tests = ()
        self.test = test
        self.test_results = []
        self.files_only = False

    def restrict(self):
        """Remove command and external-server tools for a files-only turn."""
        self.files_only = True
        self.schemas["cog_read"]["description"] = "Read up to 40 lines from a known line number (1-based)."
        for key in ("cog_test", "cog_lsp"):
            self.schemas.pop(key, None)
        self.test = self.server = None

    def call(self, name, args):
        timeline = getattr(self, "timeline", None)
        def dispatch():
            if policy := getattr(self, "policy", None):
                return policy.call(self, name, args)
            return self._call(name, args)
        if not timeline:
            return dispatch()
        row = timeline.start(name, args)
        try:
            result = dispatch()
            payload = json.loads(result)
        except BaseException:
            timeline.finish(row, "Tool interrupted", True)
            raise
        timeline.finish(row, payload.get("result", payload.get("error", "")), "error" in payload)
        return result

    def _call(self, name, args):
        with self.work.lock:
            try:
                fields = self.schemas[name]["parameters"]["properties"]
                if isinstance(args, dict) and name == "cog_edit" and set(args) == {"file_path", "old_string", "new_string"}:
                    args = dict(path=args["file_path"], old=args["old_string"], new=args["new_string"])
                if not isinstance(args, dict) or args.keys() != fields.keys():
                    raise ValueError(f"Expected exactly {', '.join(fields)} for {name}.")
                for k, v in args.items():
                    if fields[k]["type"] == "integer":
                        if type(v) is not int or v < 0:
                            raise ValueError("Use a non-negative integer.")
                    elif fields[k]["type"] != "array" and not isinstance(v, str):
                        raise ValueError("Expected a string.")
                preview = args.get("path") or args.get("query", "")
                if getattr(self, "timeline", None):
                    preview = self.timeline.preview(preview)
                if not getattr(self, "quiet", False):
                    ui.activity(name, preview)
                if name in ("cog_edit", "cog_patch", "cog_batch", "cog_move"):
                    before = self.work.edits.copy()
                    try:
                        output = self.execute(name, **args)
                        if before == self.work.edits:
                            raise ValueError("No change. Replace the original text with different text.")
                        if self.write_scope is not None and any(
                                p not in self.write_scope and self.work.edits.get(p, False) != before.get(p, False)
                                for p in before.keys() | self.work.edits.keys()):
                            raise ValueError("Outside this editor's file assignment.")
                        if self.guard_tests:
                            for path in before.keys() | self.work.edits.keys():
                                if (path in self.work.base or path in before) and protected(path, self.guard_tests):
                                    if self.work.edits.get(path, False) != before.get(path, False):
                                        raise ValueError(f"Test input {path} is protected during repairs. Edit the implementation.")
                        for path, new in self.work.edits.items():
                            old = before.get(path, self.work.base.get(path))
                            if new is not None and old != new:
                                check_python(path, old, new)
                                check_syntax(path, old, new)
                                if name == "cog_batch":
                                    validate_imports(path, old, new)
                    except BaseException:
                        self.work.edits = before
                        raise
                else:
                    output = self.execute(name, **args)
                return json.dumps({"result": output[:16000], "truncated": len(output) > 16000})
            except (ValueError, KeyError, OSError, subprocess.SubprocessError, EOFError) as exc:
                return json.dumps({"error": str(exc)[:500]})

    def execute(self, name, **args):
        if name == "cog_lsp":
            return lsp.query(self.work, self.server, **args)
        if name == "cog_impact":
            return self.work.index().dependencies().describe(args["path"])
        if name == "cog_index":
            index = self.work.index()
            kind, _, query = args["query"].partition(":")
            if kind == "map" and _:
                return index.overview()
            if kind == "trace" and _:
                return index.calls().trace(query)
            if kind == "find" and _:
                return index.find(query) or "No semantic matches."
            return index.search(args["query"]) or index.find(args["query"]) or "No matches. Try cog_search."
        if name == "cog_move":
            from .refactor import move
            return move(self.work, **args)
        if name == "cog_batch":
            return stage_batch(self.work, args["edits"])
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
            count = 40 if self.files_only else 160
            return "".join(f"{i}|{v}" for i, v in enumerate(lines[start-1:start-1+count], start))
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
