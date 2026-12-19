# Cogbot 0.5 · Hermes CLI

Start a project conversation by typing `cogbot`. You can plan, ask follow-up questions, propose changes, and inspect a diff without leaving PowerShell. Tools run locally. You decide which model receives prompts and tool results.

## Install on Windows

You need Git and Python 3.11 or newer. Use a stable Python installation outside a temporary virtual environment. The following installs the CLI just for your Windows account. The installer prepares a locked Python 3.14 environment with uv, downloading missing components on first use. Allow time and disk space for the full checkout and its dependencies.

```powershell
git clone -c core.longpaths=true --depth 1 https://github.com/0xaditya-sys/cogbot-engine.git
py -3 -I .\cogbot-engine\cogbot\install.py
$env:Path = "$HOME\.cogbot\bin;$env:Path"
cogbot --version
```

## Upgrade an existing installation

Run these commands from the root of your existing Cogbot checkout on main. The conditional step expands an older sparse checkout. The installer keeps the saved provider settings and Windows credentials.

```powershell
git config core.longpaths true
git pull --ff-only
if ((git config --bool core.sparseCheckout) -eq "true") { git sparse-checkout disable }
py -3 -I .\cogbot\install.py
$env:Path = "$HOME\.cogbot\bin;$env:Path"
cogbot --version
```

If your machine only has `python`, replace `py -3` with `python`. The optional `.\cogbot\install.ps1` wrapper also refreshes the current shell when scripts are allowed. No administrator access or execution-policy change is required for the Python installer.

The installer builds a Python launcher archive under `~/.cogbot` and adds its launcher directory to your user Path. The last Path command above refreshes the current terminal. Restart older terminal or IDE processes to inherit the new Path. Keep the trusted full checkout in place. Hermes loads code from it on each launch. Run the installer again after updating or moving the checkout or Python. Use `Get-Command cogbot` to check which launcher PowerShell found.

## Install on Linux, macOS or WSL

From the checkout root run these commands. Add the export line to your shell profile if needed.

```sh
python3 -I cogbot/install.py
export PATH="$HOME/.local/bin:$PATH"
cogbot --version
```

## First session

Open a trusted project and type `cogbot`. The startup banner identifies the project and how many files are available. The default mode is **code**, which stages proposals for review. Nothing is sent to a model on startup. Use `cogbot --no-save` if you want to disable local conversation checkpoints.

1. Type `/settings` and pick a provider by number or name.
2. For a hosted model, paste its API key only when the hidden prompt appears. For local models, enter the server port or accept the default.
3. Type the model ID or enter `?` to fetch choices from the provider. Use a model that supports tool calls. Discovery may include non-chat models. If discovery fails, enter the ID manually.
4. Type `/ping` to make a short, potentially billable model request. The request contains no project files, tool schemas or conversation history. It tests text inference. To check tool calling, ask `/plan Find the project entry point and cite the source lines` and look for file-tool activity.
5. Ask a follow-up like `/code Add a small regression test for that behavior`. Inspect the proposal with `/diff`, then `/apply` and type `apply` or choose `/discard`.

### Terminal controls

In a full interactive session type `/` and part of a command, use arrow keys to select a match and Tab to complete it. Ctrl+G cycles through code, plan and review. Alt+Enter inserts a line break. Ctrl+C cancels a turn. Ctrl+D exits at an empty prompt. History suggestions are kept in memory. Use `cogbot --plain` for a linear prompt. Piped input and output also use the plain interface.

### Usage and cost

The status line shows the current mode, pending file count, context and estimated USD cost. `/usage` lists input tokens, output tokens, calls and spend grouped by provider and model since launch. Resuming a chat starts fresh counters. Hermes contributes the configured context limit when available. A tilde marks approximate token counts. If the provider omits usage, the fallback estimates one token per four serialized bytes.

Unknown prices stay unpriced. Use `/rates INPUT OUTPUT` for a model-specific override in USD per million tokens. For example, `/rates 1 4` uses hypothetical rates of $1 for input and $4 for output for subsequent calls in this process. Use `/rates clear` to restore automatic estimates. The totals cover observed requests, including reported subagent usage. Separate vendor fees, auxiliary requests, retries and cache discounts can differ from these estimates. Check the provider invoice for billing.

## Working across sessions

Responses stream as they arrive in both runtimes. Use `cogbot --no-stream` to display complete answers. Some model servers return a single response even when streaming is requested. The default Hermes runtime manages its own provider transport.

1. Try `/index handleLogin` to find matching paths and declarations. Ask a focused question about an implementation and its tests. Cogbot supplies a small list of relevant filenames, symbols and line numbers with the request. The model can query the index again and read individual files.
2. In code mode, ask for a multi-file fix. Cogbot can stage exact unified diffs with several hunks and new files. Invalid context or an excluded path rejects the entire proposed patch. Renames, file deletions and binary patches are unsupported. Use `/diff` before approving.
3. Exit with `/exit`. Run `cogbot --resume` from the same project to open the latest checkpoint, or use `/sessions` and `/resume ID` inside the CLI. You can also run `cogbot --resume ID`. Use the same provider, model, local port and untracked-file setting. If a pending file changed on disk, restoration stops and keeps the old checkpoint.
4. Check the restored diff, then use `/apply` and type `apply`. Resuming grants no tool approvals and writes no project files. Use `/new` to keep the saved session and start a separate conversation.

**Checkpoint privacy.** Cogbot saves up to 32 recent user/assistant pairs, the mode, model selection, and full text of pending proposals in plain JSON under `~/.cogbot/sessions` by project path. Sessions are limited to 4 MiB each. Raw tool transcripts, credentials and approvals have no fields in the checkpoint. Output and proposals can contain sensitive data. Secret detection is heuristic. A failed save leaves the previous checkpoint in place. Use `--no-save` for sensitive projects. Hermes logs, explicit project memory and provider retention are separate.

The path and declaration index lives in memory for the command's lifetime. It covers readable files and pending changes. Common declarations such as Python functions, TypeScript exports and Rust functions are recognized heuristically. Up to 200 declarations per file and about 100,000 per project are indexed. Use literal search for other cases. Between turns without pending edits, Cogbot checks file metadata and reuses unchanged content. Use `/refresh` to force a full reread, including after replacing files with preserved timestamps.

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
- Local requests use a dummy token. Full Hermes can include project instructions, skill descriptions, memory and tool output in model requests and retain local logs in the project profile. The portable client refuses HTTP redirects and does not switch providers automatically. Hosted models receive the conversation, requested file excerpts and tool results. Heuristic filtering cannot catch every sensitive value. Keep secrets outside the project and use a trusted local model for sensitive work.
- Hermes keeps tool history and automatically compresses long conversations. Summaries and subagents may use additional inference. The portable chat keeps up to eight recent conversation pairs within 32,000 characters in memory. A model change clears chat. Resolve edits before switching. Ctrl+C during a model turn rolls back that turn's pending proposals.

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
| /index [query] | Show index counts and find files or declarations |
| /lsp | List supported language servers and query syntax |
| /fix [1-5], /sandbox | Run a bounded repair loop or inspect command isolation |
| /git, /branch [name], /switch NAME | Inspect status, list or create branches, switch locally |
| /commit MESSAGE | Review and commit only the latest applied batch |
| /checkpoints, /undo | Inspect or reverse the latest applied batch |
| /usage, /rates INPUT OUTPUT | Show process totals or set model rates |
| /sessions, /resume [ID] | List recent project checkpoints or resume one |
| /new, /delete-session ID | Start a separate chat or remove a checkpoint |
| /profile | Show the project-specific Hermes data directory |
| /remember NOTE, /memory | Save a project note or show saved notes |
| /memory remove TEXT | Delete a note by a unique substring |
| /skills, /skills NAME | Discover or inspect project skills |
| /mcp, /mcp connect, /mcp disconnect | Inspect, start or stop configured MCP servers |
| /check | Offline credential and CI hygiene heuristics on the input snapshot |
| /diff, /apply, /discard | Review, save or discard pending changes |
| /refresh, /clear, /exit | Reload files, clear chat and its checkpoint, or leave |

End a line with a backslash for multiline input. One-shot commands such as `cogbot plan "Explain startup"`, `cogbot check`, or `cogbot review "Check CI permissions"` do not create chat checkpoints. Both `/clear` and `/discard` remove the current chat checkpoint. Only `/discard` also drops pending edits from memory.

## Hermes in a project

Bare `cogbot` starts full Hermes with Cogbot's curated tools. Type `/profile` to locate the profile under `~/.cogbot/projects`. Each checkout path has separate memory, skills and server configuration. Moving the checkout selects a new profile. Try `/remember Run tests with pytest`, restart, then run `/memory`. Use `/clear` to clear chat. Saved notes persist until removed. Keep secrets out of notes.

Inspect the bundled workflow with `/skills cogbot-regression`. Ask Cogbot to use it on a bug. The model can request approval to update skills or save a note. It can also ask to delegate up to three independent read-only investigations to Hermes agents using the current model. Their tool access is limited to listing, reading, searching and checking the project.

For MCP, edit only the `mcp_servers` section of the profile's `config.yaml`. Keep tool search off and compression enabled. Substitute a trusted local server and interpreter in this example, restart the CLI, then run `/mcp connect`.

```yaml
mcp_servers:
  example:
    command: python
    args: ["C:/trusted/example_server.py"]
```

Check the configuration before approving startup. Each MCP invocation needs another approval in code mode. Disconnect with `/mcp disconnect`. The browser tool uses Hermes browser automation and requires a compatible local browser setup. Review the entire Python snippet before allowing it. **Browser code and MCP servers can act directly on your computer, files, network and signed-in sessions.** Their effects are independent of the edit preview and cannot be undone by `/discard`.

## Project boundaries and testing

In a Git checkout the nearest repository root is used, even from a nested directory. Tracked UTF-8 working copies are included by default. Use `cogbot --include-untracked` to add non-ignored untracked files. In a folder without Git, Cogbot uses the current directory, omitting hidden files and folders, common build folders and nested repositories. It skips links, binary files, common secret paths and suspected embedded credentials. Limits are 512 KiB per file and 32 MiB of total text. Use `--repo PATH` to select another project.

These file filters apply to Cogbot's project tools. Hermes can also load project context files such as AGENTS.md. Open trusted projects only.

### Commands and test repair

For Windows, start Docker Desktop using Linux containers. Use a trusted local Docker context. Cogbot sends the project snapshot to the selected Docker daemon. For a Python standard-library test suite run the following in PowerShell from your project.

```powershell
docker pull python:3.12-slim
cogbot --test python -m unittest discover
```

Type `/sandbox` to check the exact command. In code mode, type `/fix 2` and confirm with `fix`. Cogbot runs the test and may send the last part of failure output to your model. It can propose up to two repairs and rerun the same test after each. The default is three repair attempts, with a maximum of five. Repeated proposals stop the loop. Changes remain pending. Inspect the implementation and tests in `/diff` before `/apply`.

Use `--image NAME` before `--test` to select an already installed Linux image with your dependencies, `/bin/sh` and `tar`. Keep `--test` last. Docker runs with networking disabled, a read-only root, temporary writable storage, no host project mounts, a non-root user and a 90-second command timeout. The filtered snapshot includes pending changes. Dependencies, ignored assets and build outputs may be unavailable. Install a trusted image with all required dependencies in advance. Cogbot never automatically pulls an image or falls back to host execution.

Outside the repair loop, code mode can request individual terminal commands or the predefined test. Each requires `run` approval. **Explicitly choosing `--sandbox host` runs approved commands with your OS permissions and network access** in a temporary copy. The automatic repair loop requires Docker. Browser, MCP, Git and language-server operations have separate host permissions.

### Language intelligence

Install a trusted server on PATH outside your project. Supported choices include Pyright, pylsp, TypeScript Language Server, clangd, rust-analyzer and gopls. Type `/lsp` for names and syntax, then `/lsp on pyright` and approve the displayed executable. Try `/lsp symbols src/main.py`, `/lsp hover src/main.py 12 8`, `/lsp definition src/main.py 12 8`, `/lsp references src/main.py 12 8` or `/lsp diagnostics src/main.py`. Input positions start at 1. Raw LSP result positions start at 0.

While enabled the model may also request these queries. Each query uses a fresh filtered snapshot, including proposed changes. Results depend on the server, language, available dependencies and project configuration. Servers run on the host and may load plugins. Use trusted projects only. `/lsp off` disables the integration.

### Git and undo

Use `/git` for local status and `/branch` to list branches. From a clean working tree, `/branch feature/example` creates and switches to a branch. `/switch main` returns to an existing local branch. Confirm each change with `switch`. Review the latest applied files with `/checkpoints`. Use `/commit Add validation` and type `commit` after reviewing the changes. This only commits that batch. Previously dirty or separately staged target files are refused. Unrelated staged files stay staged. Git hooks can run on the host. A failed commit may leave new files staged.

Each apply saves original file contents and resulting file hashes in plain JSON under `~/.cogbot/undo`. `--no-save` keeps undo in process memory. Type `/undo`, review the reverse changes and confirm with `undo`. Newly created files in that batch will be removed. A changed file, branch or HEAD blocks restoration. A successful commit or undo consumes that checkpoint. Chat deletion is independent of file checkpoints. Review or remove older backup files separately when necessary.

The save operation checks for stale files first. Replacement is atomic per file. A failed batch may be partially applied. Review `git diff` and `git status` including new files. No automatic commits or pushes.

## Development

Use `cogbot --lite` for the dependency-free portable loop with file tools, edit previews and optional predefined tests. The Hermes-only commands, browser, model-proposed terminal, subagents and MCP integrations are unavailable there. Installing with `install.py --lite` skips provisioning and requires explicit `--lite` when launching. Cogbot never falls back silently.

Run `python -m unittest discover -s cogbot/tests -v` from the repository root. Tests use fixtures and loopback servers. The optional registry test uses `COGBOT_TEST_HERMES=1` with Hermes dependencies installed. The Windows-only test creates and deletes a synthetic vault entry under a unique name.

To uninstall, remove saved keys with `/forget` first. Delete the Cogbot launcher and archive installed above, and remove the Windows user Path entry if applicable. Other project files and model servers are independent.

The upstream [license and notices](../LICENSE) are retained.
