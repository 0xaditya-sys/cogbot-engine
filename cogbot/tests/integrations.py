"""Run inside the installer's locked interpreter with a temporary local MCP server."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import yaml

sys.path.insert(0, sys.argv[1])
from cogbot import native
from cogbot.credentials import Keys
from cogbot.tools import Tools
from cogbot.workspace import Workspace


def main():
    work = Workspace(Path.cwd())
    opts = SimpleNamespace(runtime="hermes", keys=Keys(), provider="local", port=int(sys.argv[2]),
                           model="test-cogbot", mode="code", steps=10, history=[])
    home = native.activate(work)
    fixture = home / "fixture.py"
    fixture.write_text('''from mcp.server.fastmcp import FastMCP
server = FastMCP("fixture")
@server.tool()
def example(word: str) -> str:
    return "fixture-result-" + word
server.run(transport="stdio")
''', encoding="utf-8")
    config = home / "config.yaml"
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    data["mcp_servers"] = {"fixture": {"command": sys.executable, "args": ["-I", str(fixture)]}}
    config.write_text(yaml.safe_dump(data), encoding="utf-8")

    from run_agent import AIAgent
    from tools.registry import registry

    def mcp(action):
        return native.commands("/mcp", action, work, opts)

    assert "declined" in mcp("connect")
    try:
        with patch.object(native, "approve", return_value=True):
            print(mcp("connect"), flush=True)
        assert opts.mcp_names, "No local MCP tools discovered"
        tools = Tools(work, opts.mode)
        names = native.register_full(tools, opts, AIAgent)
        alias = next(n for n in names if n.startswith("cog_mcp_") and
                     "example" in registry.get_entry(n).schema["description"])
        assert "declined" in registry.dispatch(alias, {"word": "sample"})
        assert "declined" in registry.dispatch("cog_browser", {"code": "pass"})
        assert "declined" in registry.dispatch("cog_skill_manage", {"action": "create"})
        with patch.object(native, "approve", return_value=True):
            result = registry.dispatch(alias, {"word": "sample"})
            assert "fixture-result-sample" in result, result
            results = registry.dispatch("cog_delegate", {"tasks": ["worker-one", "worker-two"]})
            assert json.loads(results) == ["Test completed", "Test completed"], results
        assert native.run_agent(AIAgent, opts, work, "connected", "Test", names) == "Test completed"
    finally:
        mcp("disconnect")
    assert not any(n.startswith("cog_mcp_") for n in native.register_full(tools, opts, AIAgent))
    print("Local MCP, approval boundaries and parallel Hermes workers passed.")


if __name__ == "__main__":
    main()
