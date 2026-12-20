"""Diagnostic only. Explain early OpenCode exits without substituting benchmark results."""
import json
import os
from pathlib import Path
import tempfile

from compare import CASES, LIMIT, external, project


def diagnose(index):
    case = CASES[index]
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        files = project(case)
        for name, source in files.items():
            (root/name).write_text(source)
        status, trace, _ = external("opencode", root, case.prompt, LIMIT)
        events = []
        for line in trace.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                events.append({"diagnostic": repr(line[:220])})
                continue
            if not isinstance(event, dict):
                continue
            part = event.get("part") or {}
            state = part.get("state") or {}
            events.append(dict(kind=event.get("type"), tool=part.get("tool"), status=state.get("status"),
                               reason=part.get("reason"), error=str(event.get("error") or state.get("error") or "")[:350]))
        print("DIAGNOSTIC", json.dumps(dict(id=index, model=os.environ["WEIGHTS"], status=status,
              changed=[name for name in files if not (root/name).is_file() or (root/name).read_text()!=files[name]],
              events=events[-30:])), flush=True)


if __name__ == "__main__":
    diagnose(30)
    diagnose(34)
