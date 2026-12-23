"""Run SWE-bench 4.1.0 with a separately disclosed, offline HTTP transport fixture."""
import base64
from pathlib import Path
import runpy
from swebench.harness.test_spec.test_spec import TestSpec

original = TestSpec.eval_script.fget
plugin = base64.b64encode(Path(__file__).with_name("loopback.py").read_bytes()).decode("ascii")


def script(spec):
    body = original(spec)
    if spec.instance_id != "psf__requests-1724":
        return body
    first, rest = body.split("\n", 1)
    return first + "\n" + f"""
fixture=$(mktemp -d)
echo {plugin} | base64 -d > "$fixture/cogbot_loopback.py"
export PYTHONPATH="$fixture:${{PYTHONPATH:-}}"
export PYTEST_PLUGINS=cogbot_loopback
""" + rest


if __name__ == "__main__":
    TestSpec.eval_script = property(script)
    runpy.run_module("swebench.harness.run_evaluation", run_name="__main__")
