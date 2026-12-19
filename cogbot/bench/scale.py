"""Compare warm queries with and without the workspace snapshot shortcut on identical files."""
import json
from pathlib import Path
import statistics
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cogbot.focus import snippets
from cogbot.workspace import Workspace


def run():
    with tempfile.TemporaryDirectory() as root:
        work = Workspace(root)
        for i in range(5000):
            work.base.update({
                f"lib{i}/price.py": f"def cost_{i}(n): return n * 10\n",
                f"lib{i}/api.py": f"from .price import cost_{i}\ndef bill_{i}(n): return cost_{i}(n)\n",
                f"tests/test_{i}.py": f"from lib{i}.api import bill_{i}\nassert bill_{i}(2) == 20\n",
                f"old{i}/api.py": f"def old_cost_{i}(n): return n\n",
            })
        start = perf_counter()
        work.index().calls()
        cold = perf_counter()-start
        assert work._index.changed == 20000
        times = [[], []]
        for i in range(0, 5000, 50):
            results = []
            for cached in (0, 1):
                if not cached:
                    work._index.view = None
                start = perf_counter()
                results.append(snippets(work, f"Fix cost_{i}"))
                times[cached].append(perf_counter()-start)
            assert results[0] == results[1] and all(p in results[0] for p in
                (f"lib{i}/price.py", f"lib{i}/api.py", f"tests/test_{i}.py"))
        work.edit("lib50/api.py", "return cost_50(n)", "return n")
        assert "bill_50" not in work.index().calls().trace("cost_50")
        assert work._index.changed == 1
        work.edits.clear()
        assert "bill_50" in work.index().calls().trace("cost_50")
        print(json.dumps(dict(files=len(work.base), matched=len(times[1]), cold_ms=round(1000*cold,2),
                              rescan_ms=round(1000*statistics.median(times[0]),3),
                              cached_ms=round(1000*statistics.median(times[1]),3), reparsed=work._index.changed)))


if __name__ == "__main__":
    run()
