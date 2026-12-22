"""Actions entrypoint. Only fixed runner settings can supply a test command."""
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cogbot.__main__ import main
from cogbot.providers import PROVIDERS

if __name__ == "__main__":
    env = os.environ
    if not re.fullmatch("[1-9][0-9]{0,9}", env["NUMBER"]):
        sys.exit("Use a positive GitHub issue or PR number.")
    provider = env["COGBOT_PROVIDER"]
    key = PROVIDERS.get(provider, (None, None))[1]
    if not key or not env.get("COGBOT_MODEL_KEY") or not env.get("COGBOT_MODEL"):
        sys.exit("Configure the repository model provider, model ID and model key before enabling automation.")
    env[key] = env.pop("COGBOT_MODEL_KEY")
    args = [sys.argv[1], env["GITHUB_REPOSITORY"] + "#" + env["NUMBER"], "--lite", "--no-save"]
    if env.get("PUBLISH") == "true":
        args.append("--publish")
    if sys.argv[1] == "draft":
        command = json.loads(env.get("COGBOT_TEST") or '["python","-m","unittest","discover","-s","cogbot/tests"]')
        if not isinstance(command, list) or not command or not all(isinstance(a, str) for a in command):
            sys.exit("COGBOT_TEST must be a JSON argument list.")
        args.extend(["--test", *command])
    sys.exit(main(args))
