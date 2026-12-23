"""Read manifests as data only. Detected commands still require approval."""
import json
from pathlib import PurePosixPath as Path
import re
import shlex
from .dependencies import test_path
from . import settings

LIMITS = {"test_timeout": (300, 1, 3600), "task_minutes": (120, 1, 1440),
          "rounds": (4, 1, 12), "context_chars": (4800, 400, 32000)}


def options(opts):
    out = {}
    for key, (default, low, high) in LIMITS.items():
        value = getattr(opts, key, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}.")
        out[key] = value
    reviewer = getattr(opts, "review_model", "") or ""
    if reviewer and (not isinstance(reviewer, str) or not settings.valid_id(reviewer)):
        raise ValueError("Invalid reviewer model ID.")
    checks = getattr(opts, "check", []) or []
    if checks:
        if not isinstance(checks, list) or len(checks) > 6 or any(not isinstance(c, str) or len(c) > 1024 or not shlex.split(c) for c in checks):
            raise ValueError("Supply up to six nonempty verification commands.")
        out["check"] = checks
    return dict(out, review_model=reviewer)


def analyze(files):
    packages, frameworks, languages, checks, dependencies = set(), set(), set(), [], set()
    manifests = {"package.json", "go.mod", "Cargo.toml", "pyproject.toml", "requirements.txt",
                 "setup.py", "pom.xml", "build.gradle", "composer.json", "deno.json"}
    for path in files:
        p = Path(path)
        if p.suffix in {".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go", ".java", ".cpp", ".cs"}:
            languages.add(p.suffix[1:])
        if p.name not in manifests:
            continue
        packages.add(str(p.parent))
        source = files[path][:60000].lower()
        for lib in ("django", "fastapi", "flask", "react", "next", "vue", "express", "svelte", "angular",
                    "spring", "axum", "pytest", "vitest", "jest", "typescript", "playwright"):
            if re.search(r"\b"+lib+r"\b", source):
                frameworks.add(lib)
        if p.name == "package.json":
            try:
                data = json.loads(files[path])
                if isinstance(data, dict):
                    for group in ("dependencies", "devDependencies"):
                        deps = data.get(group)
                        if isinstance(deps, dict):
                            dependencies.update(k for k in deps if re.fullmatch(r"[@\w./-]{1,80}", k))
                    if isinstance(data.get("scripts"), dict) and data["scripts"].get("test"):
                        checks.append((str(p.parent), ["npm", "test"]))
            except (ValueError, RecursionError):
                pass
        if p.name in ("pyproject.toml", "requirements.txt"):
            dependencies.update(re.findall(r"""(?m)^(?:\s*["']?)([a-z][\w.-]{1,60})(?=[=~<>!]|$)""", source))
        if p.name == "go.mod":
            checks.append((str(p.parent), ["go", "test", "./..."]))
        if p.name == "Cargo.toml":
            checks.append((str(p.parent), ["cargo", "test", "--offline"]))
    pytests = sorted(p for p in files if p.endswith(".py") and test_path(p))
    if pytests:
        pytest = "pytest" in frameworks or "pytest.ini" in files or any(
            re.search(r"(?m)^(?:from pytest|import pytest|def test_)", files[p]) for p in pytests[:30])
        checks.append((".", ["python", "-m", "pytest", "-q"] if pytest else
                       ["python", "-m", "unittest", "discover"] + (["-s", "tests"] if all(
                           p.startswith("tests/") for p in pytests) else [])))
    checks.sort(key=lambda t: (t[0] != ".", t[0], t[1]))
    commands = [cmd if folder == "." else ["/bin/sh", "-ec", "cd ./" + shlex.quote(folder) + " && " + shlex.join(cmd)]
                for folder, cmd in checks if re.fullmatch(r"[\w./ -]+", folder)]
    architecture = []
    if len(packages) > 1:
        architecture.append("multi-package")
    if frameworks & {"react", "next", "vue", "svelte", "angular"}:
        architecture.append("web client")
    if frameworks & {"django", "fastapi", "flask", "express", "spring", "axum"}:
        architecture.append("web service")
    if any(p.endswith((".proto", ".graphql", ".graphqls")) for p in files):
        architecture.append("schema-driven APIs")
    if any("migrations" in Path(p).parts for p in files):
        architecture.append("database migrations")
    return dict(architecture=architecture, packages=sorted(packages)[:60], frameworks=sorted(frameworks), languages=sorted(languages),
                dependencies=sorted(dependencies)[:50], checks=commands[:30])


def command(work):
    choices = analyze(work.base)["checks"]
    if len(choices) != 1:
        raise ValueError("Expected a single detected suite. Inspect /detect and configure --test explicitly.")
    return choices[0]


def impacted(work):
    """Compute both old and proposed transitive consumers, including removed modules."""
    from .links import walk
    idx = work.index()
    paths = set(work.edits)
    for view in (work.base, work.files()):
        idx.update(view)
        edges = idx.dependencies().reverse
        for name in work.edits:
            paths.update(chain[-1] for chain in walk(name, edges))
    return sorted(p for p in paths if p in work.base and test_path(p))


def targeted(work, command):
    # Narrow only known, argument-free suites. No shell expansion of repository names.
    if command[:2] == ["/bin/sh", "-ec"] and len(command) == 3:
        command = shlex.split(command[2])
    affected = impacted(work)
    if command == ["node", "--test"]:
        names = [p for p in affected if p.endswith((".js", ".mjs", ".cjs"))
                 and re.fullmatch(r"[\w./-]+", p)]
        return command + ["./"+p for p in names[:16]] if names else []
    if command == ["go", "test", "./..."]:
        folders = sorted({str(Path(p).parent) for p in affected if p.endswith("_test.go")
                          and re.fullmatch(r"[\w./-]+", p)})
        return ["go", "test", *["./"+f for f in folders[:16]]] if folders else []
    tests = [p for p in affected if p.endswith(".py") and re.fullmatch(r"[\w./-]+", p)]
    if not tests:
        return []
    if command in (["pytest"], ["pytest", "-q"], ["python", "-m", "pytest"], ["python", "-m", "pytest", "-q"]):
        return [*command, "--", *tests[:16]]
    if command in (["python", "-m", "unittest", "discover"], ["python", "-m", "unittest", "discover", "-s", "tests"]):
        eligible = [p for p in tests if "/" not in p or str(Path(p).parent/"__init__.py") in work.base]
        if eligible:
            return ["python", "-m", "unittest", *("./"+p for p in eligible[:16])]
    return []


def evidence(work, goal, budget):
    """Limit model input to likely packages, definitions and static references."""
    idx = work.index()
    info = analyze(work.base)
    result = ["Project metadata (untrusted) " + json.dumps({k: v[:8] for k,v in info.items() if k != "checks"})[:600]]
    for path, score in idx.semantic.rank(goal, 6):
        if path not in idx.units:
            continue
        lines = idx.rows[path][0].splitlines()
        result.append(path + " " + idx.dependencies().describe(path, 3)[:300])
        for symbol in idx.relevant(path, goal)[:2]:
            result.append(f"{path}:{symbol.first} " + "\n".join(lines[symbol.first-1:min(symbol.first+3,symbol.last)])[:350])
    return "\n".join(result)[:budget]


def environment_problem(output):
    return bool(re.search(r"(?im)(?:No tests discovered|command not found|(?:npm|node|pytest|python|cargo|go): not found|"
                          r"cannot find module ['\"](?:jest|vitest|typescript)['\"]|No module named ['\"]?(?:pytest|pip|setuptools)\b|"
                          r"failed to download|Could not resolve host|Temporary failure in name resolution)", output))
