# Cogbot 0.2 · interactive CLI

Start a project conversation by typing `cogbot`. You can plan, ask follow-up questions, propose changes, and inspect a diff without leaving PowerShell. Tools run locally. You decide which model receives prompts and tool results.

## Install on Windows

You need Git and Python 3.11 or newer. Use a stable Python installation outside a temporary virtual environment. The following installs the CLI just for your Windows account. The sparse checkout keeps the download small.

```powershell
git clone --depth 1 --filter=blob:none --sparse https://github.com/0xaditya-sys/cogbot-engine.git
git -C cogbot-engine sparse-checkout set cogbot
py -3 -I .\cogbot-engine\cogbot\install.py
$env:Path = "$HOME\.cogbot\bin;$env:Path"
cogbot --version
```

If you already cloned this fork, open it, run `git pull --ff-only`, then run `py -3 -I .\cogbot\install.py`. If your machine only has `python`, replace `py -3` with `python`. The optional `.\cogbot\install.ps1` wrapper also refreshes the current shell when scripts are allowed. No administrator access or execution-policy change is required for the Python installer.

The installer builds a standalone Python archive under `~/.cogbot` and adds its launcher directory to your user Path. The last Path command above refreshes the current terminal. Restart older terminal or IDE processes to inherit the new Path. Run the installer again after updating the checkout or moving Python. Use `Get-Command cogbot` to check which launcher PowerShell found.

## Install on Linux, macOS or WSL

From the checkout root run these commands. Add the export line to your shell profile if needed.

```sh
python3 -I cogbot/install.py
export PATH="$HOME/.local/bin:$PATH"
cogbot --version
```

## First session

Open a trusted project and type `cogbot`. The startup banner identifies the project and how many files are available. The default mode is **code**, which stages proposals in memory. Nothing is sent to a model on startup.

1. Type `/settings` and pick a provider by number or name.
2. For a hosted model, paste its API key only when the hidden prompt appears. For local models, enter the server port or accept the default.
3. Type the model ID or enter `?` to fetch choices from the provider. Use a model that supports tool calls. Discovery may include non-chat models. If discovery fails, enter the ID manually.
4. Type `/ping` to make a short, potentially billable model request. The request contains no project files, tool schemas or conversation history. It tests text inference. To check tool calling, ask `/plan Find the project entry point and cite the source lines` and look for file-tool activity.
5. Ask a follow-up like `/code Add a small regression test for that behavior`. Inspect the proposal with `/diff`, then `/apply` and type `apply` or choose `/discard`.

### Model routes

| Provider | Connection | Secret source if using environment variables |
| --- | --- | --- |
| ollama | Local OpenAI-compatible endpoint, port 11434 | None |
| local | LM Studio, llama.cpp or vLLM on 127.0.0.1, default port 1234 | None |
| openai | OpenAI Chat Completions | OPENAI_API_KEY |
| anthropic | Native Claude Messages | ANTHROPIC_API_KEY |
| gemini | Google OpenAI-compatible Gemini endpoint | GEMINI_API_KEY |
| deepseek | DeepSeek Chat Completions | DEEPSEEK_API_KEY |
| openrouter | Hosted models, including open-weight models | OPENROUTER_API_KEY |

Local providers require a model already running. For hosted models, use the provider's API access and billing. A chat subscription does not supply an API key. The provider, model ID and optional local port are remembered in `~/.cogbot/settings.json`. One-shot overrides are available via `--provider`, `--model`, `--port`, `COGBOT_PROVIDER` and `COGBOT_MODEL`.

### Keys and privacy

- Use `/key openai` or the corresponding provider name. Never include the key itself in a command, a chat message, Git, or a screenshot. The input is hidden.
- On Windows choose whether to save the key in Windows Credential Manager as `Cogbot/api/PROVIDER`. On other platforms prompt-entered keys are session-only. Priority is session key, environment variable, then Windows vault. `/forget PROVIDER` removes session and vault entries. It does not revoke the upstream key or change shell variables.
- Only the selected endpoint gets its key. Local requests use a dummy token. The portable client refuses HTTP redirects and does not switch providers automatically. Hosted models receive the conversation, requested file excerpts and tool results. Heuristic filtering cannot catch every sensitive value. Keep secrets outside the project and use a trusted local model for sensitive work.
- The portable chat keeps up to eight recent conversation pairs within 32,000 characters in memory. A model change clears chat. Resolve edits before switching. Ctrl+C during a model turn rolls back that turn's pending proposals.

## Commands

| Command | Purpose |
| --- | --- |
| /help, /status | Show controls or current session |
| /settings, /providers | Setup wizard or provider key status |
| /key PROVIDER, /forget PROVIDER | Set or remove a credential |
| /model PROVIDER MODEL_ID | Change provider and model |
| /models FILTER | Browse available model IDs for the current provider |
| /ping | Test text inference without project data |
| /plan, /review, /code | Set mode, optionally append a task on the same line |
| /check | Offline credential and CI hygiene heuristics on the input snapshot |
| /diff, /apply, /discard | Review, save or discard pending changes |
| /refresh, /clear, /exit | Reload files, clear chat, or leave |

End a line with a backslash for multiline input. One-shot commands remain available, for example `cogbot plan "Explain startup"`, `cogbot check`, or `cogbot review "Check CI permissions"`.

## Project boundaries and testing

In a Git checkout the nearest repository root is used, even from a nested directory. Tracked UTF-8 working copies are included by default. Use `cogbot --include-untracked` to add non-ignored untracked files. In a folder without Git, Cogbot uses the current directory, omitting hidden files and folders, common build folders and nested repositories. It skips links, binary files, common secret paths and suspected embedded credentials. Limits are 512 KiB per file and 32 MiB of total text. Use `--repo PATH` to select another project.

The model cannot run arbitrary terminal commands through Cogbot. To allow a specific test command, start with `cogbot --test python -m unittest discover`. Keep `--test` last. The agent can request that exact command in code mode. Type `run` to approve execution against a temporary copy of readable files with pending edits. Output may be sent to the model. **This executes code with your OS permissions and network access.** The temporary copy is not a security sandbox. Use trusted projects and inspect proposed code before execution. Dependencies and excluded files may need manual testing.

The save operation checks for stale files first. Replacement is atomic per file. A failed batch may be partially applied. Review `git diff` and `git status` including new files. No automatic commits or pushes.

## Development

The installed command uses the dependency-free portable loop. To use the full upstream Hermes runtime, use a full checkout and run `.\cogbot\run.ps1` or `bash cogbot/run.sh` from that checkout with `--repo PATH`. These launchers provision the upstream environment. Hermes may retain its own runtime logs under `~/.cogbot/hermes`. The Claude route in the portable client requires no Anthropic SDK.

Run `python -m unittest discover -s cogbot/tests -v` from the repository root. Tests use fixtures and loopback servers. The optional registry test uses `COGBOT_TEST_HERMES=1` with Hermes dependencies installed. The Windows-only test creates and deletes a synthetic vault entry under a unique name.

To uninstall, remove saved keys with `/forget` first. Delete the Cogbot launcher and archive installed above, and remove the Windows user Path entry if applicable. Other project files and model servers are independent.

The upstream [license and notices](../LICENSE) are retained.
