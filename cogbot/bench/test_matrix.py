"""Run with python cogbot/bench/test_matrix.py. No inference or live scores."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compare import project
from extension import CASES, LEGACY
from metrics import tokens
import tickets
import v013


class Matrix(unittest.TestCase):
    def test_cohorts(self):
        self.assertEqual(len(set(t.name for t in CASES)), 100)
        self.assertEqual(sum(bool(t.public) for t in CASES), 50)
        for case in LEGACY:
            self.assertEqual(project(case), tickets.project(case))
        for case in CASES:
            self.assertEqual(len(case.examples), len(case.public or case.examples))
            old, new = project(case), project(case, True)
            self.assertEqual(sum(old[p] != new[p] for p in old), 1 + bool(case.public))

    def test_report_refuses_incomplete_duplicate_or_mixed_data(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        runs = {a: 1 if a == "cogbot" else 2 for a in v013.CLIENTS}
        for agent in v013.CLIENTS:
            for model_id, model in enumerate(v013.MODELS):
                for i in range(0, 100, 10):
                    folder = root / str(runs[agent]) / f"trials-{agent}-{model_id*10+i//10}"
                    folder.mkdir(parents=True)
                    data = [dict(agent=agent, model=model, id=k, task=CASES[k].name, language=CASES[k].language,
                                 seconds=1, changed=[], result="unchanged", exit=0,
                                 input_tokens=None, output_tokens=None, peak_rss_kib=2048) for k in range(i,i+10)]
                    file = folder/"trials.jsonl"
                    file.write_text("".join(json.dumps(x)+"\n" for x in data))
        rows = v013.collect(root, runs)
        self.assertIn("0/200", v013.report(rows))
        for bad in (rows[:-1], rows+[rows[0]], [dict(rows[0], result="pass")]+rows[1:],
                    [dict(rows[0], seconds=float("nan"))]+rows[1:]):
            with self.assertRaises(ValueError):
                v013.validate(bad)
        file.write_text(file.read_text().replace('"id": 91', '"id": 90'))
        with self.assertRaises(ValueError):
            v013.collect(root, runs)

    def test_telemetry(self):
        for agent, kind in (("claude","result"), ("codex","turn.completed"), ("cogbot","usage")):
            event = json.dumps(dict(type=kind, usage=dict(input_tokens=12, output_tokens=4)))
            self.assertEqual(tokens(agent, (event+"\n"+event).encode()), [24,8])
        self.assertEqual(tokens("opencode", b'{"type":"step_finish","part":{"tokens":{"input":8,"cache":{"read":3},"output":4,"reasoning":1}}}'), [11,5])
        self.assertEqual(tokens("claude", b"no counters"), [None,None])


if __name__ == "__main__":
    unittest.main()
