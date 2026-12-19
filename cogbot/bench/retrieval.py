"""Offline retrieval and incremental invalidation check. Source is generated in memory."""
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cogbot.focus import snippets
from cogbot.index import RepoIndex


def snapshot():
    files = {}
    for i in range(1000):
        files.update({
            f"lib{i}/price.py": f"def discount_{i}(total): return total // 10\n",
            f"lib{i}/store.py": f"from .price import discount_{i} as cut\ndef invoice_{i}(x): return x - cut(x)\n",
            f"lib{i}/web.py": f"from .store import invoice_{i}\ndef get_{i}(): return invoice_{i}(42)\n",
            f"tests/test_{i}.py": f"from lib{i}.web import get_{i}\ndef test_{i}(): assert get_{i}()==38\n",
            f"legacy{i}/price.py": f"def old_discount_{i}(x): return x\n",
        })
    return files


def run():
    files = snapshot()
    idx = RepoIndex()
    work = SimpleNamespace(files=lambda: files, index=lambda: idx)
    start = perf_counter()
    idx.update(files).calls()
    cold = perf_counter() - start
    assert idx.changed == 5000
    timings = []
    hits = 0
    for i in range(0, 1000, 10):
        start = perf_counter()
        idx.update(files)
        text = snippets(work, f"Fix discount_{i}")
        timings.append(perf_counter()-start)
        assert idx.changed == 0
        expected = (f"lib{i}/price.py", f"lib{i}/store.py", f"lib{i}/web.py", f"tests/test_{i}.py")
        hits += int(all(p in text for p in expected) and "legacy" not in text)
    files["lib0/store.py"] = "def invoice_0(x): return x\n"
    start = perf_counter()
    trace = idx.update(files).calls().trace("discount_0")
    update = perf_counter()-start
    assert idx.changed == 1 and "invoice_0" not in trace and hits == 100
    print(json.dumps({"files": len(files), "retrieved": hits, "queries": len(timings), "reparsed": idx.changed,
                      "cold_ms": round(cold*1000, 2), "median_query_ms": round(statistics.median(timings)*1000, 2),
                      "one_file_ms": round(update*1000, 2)}))


if __name__ == "__main__":
    run()
