# Cogbot v0.19.1

The [local API guide](API.md) covers the server, Python and TypeScript clients, session revisions, streaming and explicit approvals. See [agent and integration setup](INTEGRATIONS.md) for provider routing, tool permissions, private plugins and opt-in GitHub automation.

[Windows x64](https://github.com/0xaditya-sys/cogbot-engine/releases/download/v0.19.1/Cogbot-Windows-x64.zip) · [Linux x64](https://github.com/0xaditya-sys/cogbot-engine/releases/download/v0.19.1/Cogbot-Linux-x64.tar.gz) · [Apple Silicon availability](https://github.com/0xaditya-sys/cogbot-engine/releases/tag/v0.19.1) · [VS Code extension](https://github.com/0xaditya-sys/cogbot-engine/releases/download/v0.19.1/Cogbot.vsix) · [Checksums and provenance](https://github.com/0xaditya-sys/cogbot-engine/releases/tag/v0.19.1)

## New in 0.19

Version 0.19.1 raises the local generation inactivity timeout to 600 seconds. Set `COGBOT_LOCAL_TIMEOUT` to an integer from 1 through 3600 to change it. Hosted providers retain the 120-second limit. Large portable Ollama tasks use a structured plan from repository evidence. When a local model reaches its output limit during autonomous editing, Cogbot discards that response. It sends previously staged operations to verification or asks once for a shorter edit within the remaining step budget. An autonomous editor that reaches its step budget with pending edits passes them to the usual checks and review. If a later step breaks the suite on the same set of files, Cogbot can restore an earlier passing step from this run. It reruns verification and requests a fresh review before accepting the restored proposal.


- Auto and Parallel now feed failed checks, relevant symbols and unedited consumers back into repair. When workers introduce a new dependency on each other, Cogbot rolls back that group and retries in order. Long portable conversations drop older tool exchanges as complete units, retaining the task and latest tool results.
- Configure extra commands in **Project tests → Autonomous task settings**, one per line. From the CLI, repeat `--check` before `--test`. Supply executable names and arguments, with shell-style quoting for spaces. Each check runs separately on a fresh copy of the same proposed changes. Use an image with the necessary tools and dependencies already installed.

```sh
cogbot --image project-tests --check "python -m compileall -q src" --check "ruff check src" --test python -m pytest -q
```

- An autonomous task with a configured test suite must pass before its collected result can be applied. To resume a failed attempt, discard the collected copy and run `/continue ID`. Selecting hunks or editing a verified proposal invalidates its approval evidence. Applying a revised proposal requires a new Docker check. A changed project snapshot requires a fresh task.
- Cross-file checks flag changes that break required fields or simple types in local JSON schema consumers, npm root dependency disagreements in modern package locks, and simple SQL queries that select dropped or renamed columns. These heuristics cover literal references. Use a real migration test for joins, dynamic queries, generated files and database behavior.
- Use `/lsp auto` to discover installed language servers for the indexed languages. Review the executable paths before allowing on-demand startup on the host. With local saving enabled the symbol catalogue now reuses weighted search vectors by content. The cache contains paths, identifiers and hashed term counts. Use `--no-save` on sensitive projects.
- The [local service](API.md) supports concurrent sessions, restart recovery, file selection and retries. Model discovery shows reported tool support and context limits when the provider supplies them.

## Choose a client

- **Windows**. Extract the entire ZIP into a new folder. Open `Cogbot/Cogbot.exe`. The Windows executable is unsigned.
- **Linux x64**. Extract with `tar -xzf Cogbot-Linux-x64.tar.gz` and run `./Cogbot/Cogbot` in a graphical session with Electron system dependencies and Chromium sandbox support. Build tests use Ubuntu.
- **Apple Silicon**. Look for the separately verified Mac archive on the release page. Once available, extract the ZIP and open `Cogbot.app`. This build is ad hoc signed. It lacks Apple notarization, so macOS may block it.
- **CLI**. After the managed installation below, use `cogbot setup` to select a model. Start the regular client with `cogbot`, the full-screen client with `cogbot tui`, or the browser with `cogbot web`. Use `cogbot update` for an existing managed CLI.
- **VS Code**. Install the CLI and configure a model first. Choose **Extensions → Install from VSIX** and open `Cogbot.vsix`. Open a trusted local repository at its root and right-click a file to use Cogbot. Windows needs the CLI launcher on PATH. Restart the editor after installation.

The native desktop packages include a portable engine. They do not include a model, a Docker runtime or Git. You can use Ollama or another compatible local provider without a paid API. Hosted connections may incur charges.

## Full-screen terminal

Use F1 for commands, F2 for chat, F3 for the execution timeline, and F4 for a highlighted diff. In the timeline use the arrow keys to select a tool call and Enter to expand its arguments and result. PgUp and PgDn scroll. Ctrl+G cycles modes and Ctrl+Q requests exit. When asked to authorize an action, inspect the details and type the displayed word. Esc declines. Run `/apply` to review and confirm writes. Use the regular line CLI for shell pipes or a screen reader. The full-screen client requires prompt-toolkit and Pygments, included in the managed CLI.

## Editor and ACP

Use **Ask About Selection or File** to ask a question, **Propose Workspace Edits** to review file diffs, **Suggest Inline** at an insertion point, or **Explain Diagnostic** on an error or warning. Inline suggestions are on demand. Tab accepts a visible suggestion. The editor sends the selected text or up to 8,000 characters on either side of the cursor. The agent can retrieve related project files. Save dirty files before applying. An explicit approval writes the reviewed batch using Cogbot's file checks. Rejection discards the entire proposal.

Use `cogbot acp --lite` as the stdio command for a trusted Agent Client Protocol v1 editor. Launch at the Git root. This file-only agent supports initialization, new in-memory sessions, prompts, text and image context, tool updates, cancellation and edit permission requests. It uses the configured model and credentials, and never asks a client for shell access. A waiting provider can finish its current request after cancellation. The client cannot supply MCP servers. Session loading and remote filesystems are outside this implementation. The VS Code extension opens a fresh ACP session per request.

## Desktop tasks and updates

- Open **Agents → Execution timeline** to expand recent chat tool calls. The window retains up to 80 calls, with bounded previews. Background jobs report progress, verification rounds and recent tool names in **Plan and evidence**. Review files after collecting a job.
- In **Settings**, background monitoring and completion notifications can be turned off independently. Closing a desktop window during a monitored Auto or Parallel task hides it until the tasks finish. A tray menu is available on supported desktops. Quitting the app stops monitoring. Detached workers can continue and be collected later. Interactive chats need an open window. Notification delivery depends on system settings.
- **Automatically install stable updates on restart** is opt-in. A packaged app checks GitHub on startup, checks the asset digest, extracts the matching build into its user-data directory, and verifies its engine version. The original installation remains intact. Relaunch the original with `COGBOT_NO_UPDATE_CHECK=1` to bypass update handoff and disable automatic updates in Settings. Do not remove the original launcher. The CLI updater is separate.
- Paste a screenshot, drag files onto chat, or use **Attach text or images**. The current turn sends these files to the selected provider. Review sensitive images yourself. Use a vision-capable model for PNG, JPEG or WebP. UTF-8 text files are limited to 96 KB each, up to six attachments and 2.6 MB total. Attachments use a portable, file-only turn. The raw attachments are excluded from saved messages, but filenames, the model's reply and any proposed edits can remain. Background jobs accept project references instead.

## Review and thread workflows

1. Open **Review changes** and choose **Split view** to compare numbered lines. Toggle **Unified** to switch back. Click a changed line to comment. Highlighting is approximate for common programming languages.
2. Check one or more hunk headers, including across files. **Keep only selected** removes all unchecked hunks from the proposal. **Reject selected** removes the checked ones. Both operations leave project files untouched. The remaining proposal becomes the current diff. Comments on changed files and prior verification results expire.
3. Use **Undo selection** or **Redo selection** before applying. Ctrl+Z and Ctrl+Shift+Z work in the review panel outside text fields. Selection history is temporary, capped at 20 changes and may be shorter for large proposals. Applying, discarding, switching threads or editing the proposal resets this history.
4. Rerun project tests and inspect the remaining files before choosing **Apply all**. Static checks catch some broken callers and imports. A move staged in the editor keeps its source and destination together across chat checkpoints. Proposals without move metadata can only infer moves from matching content. Dynamic references and runtime behavior still require testing.
5. Use **Fork thread** next to a saved chat title to try an alternative with an independent copy of its messages and pending edits. Both threads use the same project directory. Applying in one can make the other stale. Switching threads requires the current edits to match a saved checkpoint. The branch icon in the sidebar identifies a fork.
6. Press **Ctrl+Shift+F** or click the search icon next to **Threads** to search saved user and assistant messages. The search checks up to 100 recent local threads and shows up to 30 matches, one per thread. It skips sensitive sessions and excludes pending file contents. Forks and history search are unavailable with `--no-save`.

### Terminal equivalents

| Command | Effect |
|---|---|
| `/hunks` | Show the current numbered diff. Numbers change after each decision. |
| `/keep 1 3` | Retain the first and third hunks only. |
| `/reject 2` | Remove the second hunk from the proposal. |
| `/review-undo` and `/review-redo` | Reverse or repeat a selection in this session. The existing `/undo` command acts on applied changes. |
| `/fork` | Continue a saved chat under a separate ID. |
| `/history billing` | Find saved messages containing billing. Use `/resume ID` to switch. |

Run `/hunks` again before each new selection. Use `/diff` and `/impact` to review the result, then `/apply` to confirm the write.

## Open a project

**Windows x64** — [Download Cogbot-Windows-x64.zip](https://github.com/0xaditya-sys/cogbot-engine/releases/download/v0.19.1/Cogbot-Windows-x64.zip). Check the [SHA256SUMS and build provenance](https://github.com/0xaditya-sys/cogbot-engine/releases/tag/v0.19.1). Extract the entire ZIP into a new directory. Open `Cogbot.exe` and keep the other files and folders beside it. The executable is unsigned. The app bundles Electron and the portable Python engine. Bring a local model server or hosted model credentials. Git and Docker are separate tools for version control and isolated test execution.

Select a project at first launch. Cogbot remembers recent folder paths, zoom and cursor preference in the current OS profile. Subsequent launches reopen the last available project. Ctrl+O opens another project in its own window. Ctrl+B toggles the sidebar. Ctrl+, opens Settings. Ctrl+Plus and Ctrl+Minus zoom the workspace. Ctrl+0 resets zoom. F11 toggles full screen.

**From source** — Python 3.11+ and Git are sufficient for the web dashboard. Run `python cogbot/release/terminal_assets.py` with npm available to enable xterm.js in a source checkout. Without those optional assets the Docker shell has line input. For desktop, either set `COGBOT_DESKTOP_PATH` to the absolute path of the desktop executable or install Electron in the checkout with Node and npm.

```sh
cd cogbot/desktop_app
npm install --workspaces=false
npx install-electron
cd ../..
```

Choose one launch command. Replace the example directory with your project path.

```sh
python -I cogbot/start.py web --lite --repo "/path/to/project"
python -I cogbot/start.py desktop --lite --repo "/path/to/project"
```

Web mode opens the browser on a random loopback port. Use `--no-open` in web mode to print the URL, or `--listen-port 8160` to pin the dashboard port. Keep the link private. Its fragment grants access to project data and approval actions for this launch. Stop the server with Ctrl+C. Desktop mode opens a dedicated Electron window. Closing a window stops its workspace server unless that window is monitoring active background tasks.

**Full Cogbot** — Install from this branch with `python -I cogbot/install.py`, confirm `cogbot --version` shows 0.19.1, then run `cogbot web` or `cogbot` inside your project. For the installed `cogbot desktop` command, set `COGBOT_DESKTOP_PATH` to the absolute path of the desktop executable. The release installers below follow the latest stable tag. For a portable-only installation use `python -I cogbot/install.py --lite` and keep `--lite` on launch commands.

## What changed in 0.16

- Stage a move or deletion from the file editor. A move proposes updates to directly resolved Python and relative JavaScript or TypeScript imports. Review both the old and new paths. Source files stay in place until you apply.
- Open Agents → Configure tests to choose a detected command, a local image and an optional independent reviewer on the same provider. Under Autonomous task settings you can adjust timeouts, rounds and retrieval budget.
- In Agents → Plan and evidence, compare the baseline with each verification round. A baseline failure does not waive any tests. A verified result still requires a successful full configured command.
- After an interrupted apply, restart in the same project and choose Recover interrupted apply under Review changes. Confirm the reverse diff only after checking the files.

## Desktop workflow

1. **Model and project** — Choose a provider in Settings. API keys entered here remain in memory for the current window. Hosted models receive selected project context and can charge for requests. Ctrl+K searches threads, files and actions. Ctrl+P opens a file. Ctrl+N starts a thread. In the composer, type @ to attach a file or / for commands.
2. **Tests** — In Agents, choose Configure tests. Set an installed Linux image and command such as `python -m unittest discover -s tests`. To run multiple checks, chain commands with `&&`. Cogbot uses a fresh, network-disabled Docker container per check round. A check runs on the filtered snapshot and pending edits. The command and image belong to the current window. Reuse the same settings when resuming or collecting a task. Without tests, a proposal cannot reach verified ready status.
3. **Tasks** — Plan and Review can read files. Code stages edits. Auto and Parallel launch detached workers. Inspect the plan, evidence, assigned files and usage in Agents. Cancel takes effect between calls. Recover stopped worker attempts to acquire the task lock before resuming. Collect a completed proposal for review. Durable tasks require local storage and Docker mode.
4. **Review** — Ctrl+S stages the current editor change in a proposal. Open Review changes and select an added or removed line to comment. Notes are local to this window and expire when the affected file's proposal changes. Send review notes requests a file-only revision from the selected model. Run tests checks the current proposal and looks for broken contracts. Repair and retest allows up to three repair attempts with the configured tests. Apply all writes reviewed files. Discard drops pending changes. Usage shows foreground calls and estimated costs when prices are available.
5. **Terminal** — Ctrl+backtick opens the terminal. A one-off command needs approval and runs in a fresh copy. Start shell approves an interactive session in a separate offline Docker container for up to one hour. Its working directory, environment and files persist across commands. It sees the proposal at launch. Restart the shell to pick up further edits. Enter sends a line, Ctrl+C interrupts and End shell discards the container. Use a Linux image with `sh`, `tar`, `sleep` and either util-linux `script` or Python 3. The bundled xterm.js client renders ANSI colors and cursor movement and sends interactive keystrokes to an 80×24 terminal. Use an external terminal when an application needs dynamic resizing. Never enter credentials. The optional host sandbox has no persistent shell and runs individual commands with your OS permissions.
6. **Browser preview** — Start a trusted development server separately. Use the globe in the desktop toolbar to open its local HTTP address on a port above 1023. The isolated view allows the selected origin and its matching development WebSocket. Check the HTTP response, console error count and failed requests. External resources are blocked. The view shows the running server, so unapplied changes on disk are invisible to it.
7. **GitHub** — The GitHub panel supports local branch operations, commit of the latest applied batch, undo, and public issue import. Git hooks may run. Push the reviewed branch yourself. With GitHub CLI installed and authenticated, Create draft opens a draft PR after approval. Refresh checks or use `/ci` to inspect the open, same-repository PR at the current commit. Watch CI checks that PR every 45 seconds for up to one hour while the window stays open. Failed checks can prompt a repair when a model and tests are configured.
8. **CI repair** — Repair failing checks or `/fix-ci` requires a clean working tree. Approval covers a local reproduction and the verification budget shown in the prompt. Check names and relevant local test output can go to the model. Remote logs and remote commands are never executed. If local tests already pass, the task stops for review. Review and apply the proposed fix, commit it and push when ready. No automatic merge.

## Personal commands

Define optional prompt templates in `~/.cogbot/commands.json`. The CLI accepts `/commands` and `/use callers src/order.py`. The desktop loads the commands at startup and lists them under Ctrl+K. Selecting one fills the composer with the expanded prompt for review.

```json
{
  "callers": {"mode":"review", "prompt":"Check callers of {{input}} for incompatible arguments."},
  "regression": {"mode":"auto", "prompt":"Fix {{input}} and preserve the public API."}
}
```

Choose code, plan, review, auto or parallel. Commands are user-level templates. Cogbot never imports scripts from this file. Do not include secrets. For tools and skills, use the full Cogbot CLI.

## Validation

Run `python -m unittest discover -s cogbot/tests -v`. With Chrome and Playwright installed, run `python cogbot/tests/dashboard_smoke.py` to exercise the browser against a loopback model and throwaway Git project. On Linux, run `xvfb-run -a python -I cogbot/tests/desktop_smoke.py` to verify that the desktop window loads the authenticated workspace. The Windows build extracts a fresh portable copy, checks the bundled server and worker against the loopback model and uses Playwright to launch Cogbot.exe, change appearance settings, stage an edit, review it and discard it.

## Install on Windows

Run this once in Windows PowerShell 5.1 or PowerShell 7 on 64-bit Windows. It installs under your account, adds `~/.cogbot/bin` to your user PATH, and refreshes the current shell.

```powershell
irm https://github.com/0xaditya-sys/cogbot-engine/releases/latest/download/install.ps1 | iex
```

This command executes the latest GitHub release script with your user privileges. Run it only if you trust the publishing repository. You can also download and inspect the files from [Releases](https://github.com/0xaditya-sys/cogbot-engine/releases/latest) first. For independent verification with GitHub CLI, download the asset and run `gh attestation verify install.ps1 --repo 0xaditya-sys/cogbot-engine`. Each release includes SHA256SUMS and GitHub-signed build provenance. This is separate from Windows Authenticode. The installer checks embedded SHA-256 digests for uv and the versioned runtime archive. It provisions Python 3.14 and dependencies from the frozen lock. An internet connection and disk space for the runtime and dependency cache are required.

There is no manual clone or system Python prerequisite. Git is needed to work inside Git repositories. Docker, language servers and local model servers are separate optional tools. The installer does not download model weights. Run `Get-Command cogbot` if an older terminal or IDE cannot find it, then reopen that terminal or IDE.

## Install on Linux, macOS or WSL

Use a glibc Linux distribution or macOS, x86-64 or ARM64. Requires curl, tar, sh and sha256sum or shasum.

```sh
curl -fsSL https://github.com/0xaditya-sys/cogbot-engine/releases/latest/download/install.sh | sh
```

Start a new terminal or run `export PATH="$HOME/.local/bin:$PATH"`. The installer adds a marked line to the Bash, Zsh or default login profile when necessary.

## Upgrade an existing installation

Run the one-line installer to migrate from a source installation. It keeps your settings, saved keys, checkpoints and project profiles. Keep the previous checkout if you want to restore its launcher. Managed versions live in `%LOCALAPPDATA%\Cogbot\managed` or `~/.local/share/cogbot/managed`. Project settings and credentials live separately.

| Command | Behavior |
| --- | --- |
| `cogbot version` | Show the installed version. |
| `cogbot setup` | Select a model, key and access level and optionally test the connection. |
| `cogbot doctor` | Check packages, project, credential source and optional tools offline. |
| `cogbot update` | Download a newer stable version, check its GitHub asset digest, prepare and verify the new environment before switching. |
| `cogbot rollback` | Restore the previous verified runtime, or the saved source launcher on migration. |
| `cogbot uninstall` | Confirm removal of the launcher and managed runtimes. User data, keys and shared caches remain. |

Interactive managed launches check GitHub for a newer stable version at most daily after a successful check. Set `COGBOT_NO_UPDATE_CHECK=1` to opt out. Updates are manual. To remove vault keys, use `/forget PROVIDER` before uninstalling.

## First session

Open a trusted project and type `cogbot`. The startup banner identifies the project and how many files are available. The default mode is **code**, which stages proposals for review. Nothing is sent to a model on startup. Use `cogbot --no-save` if you want to disable local conversation checkpoints.

1. On the first interactive launch choose a provider by number or name. Use `/settings` later to switch models.
2. For a hosted model, paste its API key only when the hidden prompt appears. For local models, enter the server port or accept the default.
3. Type the model ID or enter `?` to fetch choices from the provider. Use a model that supports tool calls. Discovery may include non-chat models. If discovery fails, enter the ID manually.
4. Choose `files` for model file tools only or `ask` to also expose configured integrations and approval-gated commands. Override for one launch with `--access files` or `--access ask`. Explicit user commands such as `/fix` and `/solve` have their own approvals. Choose the optional connection test or type `/ping` to make a short, potentially billable model request. The request contains no project files, tool schemas or conversation history. It tests text inference. To check tool calling, ask `/plan Find the project entry point and cite the source lines` and look for file-tool activity.
5. Ask a follow-up like `/code Add a small regression test for that behavior`. Inspect the proposal with `/diff`, then `/apply` and type `apply` or choose `/discard`.

### Terminal controls

In a full interactive session type `/` and part of a command, use arrow keys to select a match and Tab to complete it. Ctrl+G cycles through code, plan and review. Alt+Enter inserts a line break. Ctrl+C cancels a turn. Ctrl+D exits at an empty prompt. History suggestions are kept in memory. Use `cogbot --plain` for a linear prompt. Piped input and output also use the plain interface.

### Usage and cost

The status line shows the current mode, pending file count, context and estimated USD cost. `/usage` lists input tokens, output tokens, calls and spend grouped by provider and model since launch. Resuming a chat starts fresh counters. Cogbot contributes the configured context limit when available. A tilde marks approximate token counts. If the provider omits usage, the fallback estimates one token per four serialized bytes.

Unknown prices stay unpriced. Use `/rates INPUT OUTPUT` for a model-specific override in USD per million tokens. For example, `/rates 1 4` uses hypothetical rates of $1 for input and $4 for output for subsequent calls in this process. Use `/rates clear` to restore automatic estimates. The totals cover observed requests, including reported subagent usage. Separate vendor fees, auxiliary requests, retries and cache discounts can differ from these estimates. Check the provider invoice for billing.

## Explore a repository offline

These commands read the filtered project snapshot and pending edits. They make no inference requests.

```text
/map
/find billing discounts
/trace calculate_total
/trace shop/cart.py:Cart.calculate_total
/impact shop/cart.py
/context Fix calculate_total for an empty cart
```

- `/map` ranks up to 16 files by direct importers and dependencies. Each row shows the parser used. Python uses its standard syntax tree. Full installations include Tree-sitter for JavaScript, JSX, TypeScript, TSX, Go and Rust. The installer verifies the wheels in [analysis.lock](analysis.lock) in a separate directory alongside the private interpreter. The portable runtime can fall back to declaration patterns.
- `/find` searches identifiers, paths and source text, including comments. It groups common developer synonyms and weights distinctive words. With NumPy and enough candidates, it reranks up to 128 files using latent semantic indexing on a local term matrix. Scores are relative to one query. They are not probabilities. A small or unfamiliar vocabulary can miss synonyms. The first 24,576 characters per file feed the term counts, with additional weighting for indexed names.
- `/trace` shows the definition, direct call sites and caller and callee chains up to three edges away. Use `path:symbol` to disambiguate names or qualify a method with its class. The graph covers local imports, common aliases, relative modules, basic JSON TypeScript path mappings, same-directory Go calls and simple Rust modules. Dynamic dispatch, shadowing, complex re-exports, generated code and build-specific aliases can lead to missing or inaccurate edges. Use `/lsp` to check an important reference.
- `/impact` traces file imports independently from calls and identifies tests up to three hops away. Results are bounded. Importing a module does not establish that every function is used. With pending edits, run `/impact` without a path to see callers in untouched files that may need updating, including callers of renamed or removed symbols. This uses the original call graph and is advisory.
- `/context` previews source selection. Exact definitions, nearby callers, callees and tests can be included automatically. A natural-language description can retrieve candidate excerpts when it contains no clear symbol. Verify the match before requesting a broad edit. Included excerpts are sent to the selected model on the actual turn.

Both the main agent and read-only workers can use `cog_index` with a symbol, `map:`, `find:description` or `trace:symbol`. No extra server is required.

## From a task to a reviewed change

Try this sequence in a trusted project. Substitute your own symbol name, project path and test command.

```powershell
cogbot --test python -m unittest discover
```

```text
/context Fix calculate_total for an empty cart
/impact shop/cart.py
/solve Fix calculate_total for an empty cart and add a regression test
/diff
/apply
```

The first two commands are offline. The final prompt can include additional instructions, history, memory and tool output. Explicit file selection uses bounded source excerpts from up to four named paths with related definitions when available.

A model can propose up to 12 ordered replacements together with `cog_batch`. Cogbot rejects the whole batch if a match fails or a final Python file introduces a syntax error. Checks also cover conflicts in adjacent literal return branches, invalid constructors and some missing imports. They cannot prove correctness. Inspect the diff and run your project tests. These transactions cover in-memory proposals, while disk writes still take place one file at a time.

For a direct edit to one or two named files, full Cogbot with Ollama can request a JSON proposal constrained to those paths. A small snapshot of up to four files can also use structured proposals when the inferred excerpts cover all paths. This fast path needs a matching source excerpt and file-only access or a simple change without a configured test or language server. It keeps raw proposal JSON out of streaming output. A rejected batch can get one correction attempt with validation feedback. A successful single replacement can instead use that second local call to review the proposed source. If review fails or undoes the entire proposal, the first valid change remains available. Start with `--steps 1` to limit the structured path to a single request. Ordinary code-mode conversations can get one file-only follow-up when a direct edit request returns a description or code block without staging a change. It uses the remaining turn budget and may use additional billable tokens with a hosted provider. Use plan or review mode for read-only questions.

### Check a change across functions

Full Cogbot with Ollama can edit two short top-level functions together when the call graph identifies a single pair. Cogbot reconstructs their signatures, checks the call and rejects changes that discard a directly forwarded result in a simple sequence of assignments. When a regular editing turn has a model call left, the reviewer can suggest a correction by giving an input and different expected and predicted values. Cogbot checks the replacement against both functions and keeps the first proposal if the correction is invalid. This review uses model predictions. It runs no code and can miss errors. Use `--steps 1` to skip the second pass.

Run `/impact` without arguments to inspect pending changes. Cogbot checks direct Python imports and arguments. With the installed grammars it also checks simple cross-file TypeScript, Go and Rust argument counts, including callers outside the patch. For example, adding a required parameter to `price(amount)` can flag an unchanged `price(amount)` call in checkout. Update both sides and repeat `/impact`. These checks can miss dynamic dispatch, overloads, spreads or re-exports. Aliases and shadowing can also cause false alarms. Use a compiler and tests to establish behavior.

## Work on a public GitHub issue

Open your local checkout in code mode, choose a model and resolve any pending diff. Replace the placeholder with the issue number for your project.

```text
/issue owner/repo#123
```

This fetches the title and the first 5,600 characters of the public issue body directly from GitHub without authentication. A normal `https://github.com/owner/repo/issues/123` link also works. The command ignores comments, pull requests and private issues. It does not clone a repository, check that your Git remote matches, comment, push, or close the issue. Check the displayed local path and candidate function before typing `issue` to send the report and selected context to your model. Public issue text is untrusted. Review it for sensitive data or misleading instructions.

The model can inspect project files and propose changes. Its host terminal, browser, delegation, language server, MCP and test tools are disabled during this turn. The usual chat retention and provider settings apply. File matching is heuristic, and long function excerpts can be truncated. Use `/diff` and `/impact` to check the proposal before `/apply`.

### Verify a proposed fix

For a Python project, start Docker with a Linux image containing the dependencies, then launch Cogbot with your own test command. Put `--test` last.

```powershell
cogbot --test python -m unittest discover
```

```text
/issue --verify owner/repo#123
```

After reviewing the report, type `verify` at the separate prompt to approve the displayed command. Cogbot tests the proposal in a disposable network-disabled Docker copy. A failing command can trigger up to two more model turns and reruns, with a maximum of three test runs. It stops on a pass, a repeated proposal or withheld sensitive output. It never uses a command from the issue. Logs and snippets may be sent to your model. A passing check only establishes what that command actually tested.

## Configure an autonomous run

Use `/detect` to inspect package roots, languages, framework hints, dependencies and possible test commands. Detection reads manifests as data. It can recognize Python unittest and pytest, npm test scripts, Go modules and Cargo projects. Check the suggestion and supply an installed image that contains the test runner and project dependencies. Multiple candidates require an explicit choice. Test scripts can execute code from the project inside the offline Docker container.

For example, with two locally installed Ollama models and a prepared Python project image, run the following command.

```sh
cogbot --provider ollama --model qwen3.5:9b --review-model gemma4:e4b --image project-tests:local --task-minutes 90 --test-timeout 240 --rounds 5 --context-chars 3200 --test auto
```

Replace the example image with your own. Use an explicit command such as `--test python -m pytest -q` to override discovery. Keep the test argument last. If tests are omitted, the proposal remains unverified. The reviewer uses a separate read-only inference turn, with the same selected provider. Hosted models may charge for both roles.

| Option | Default | Scope |
|---|---|---|
| `--task-minutes` | 120 | 1–1440 minutes per launch or resume, checked between calls |
| `--test-timeout` | 300 | 1–3600 seconds per command |
| `--rounds` | 4 | 1–12 final verification rounds, including the initial proposal |
| `--context-chars` | 4800 | 400–32000 characters of additional repository evidence, independent of model context size |
| `--review-model` | Editor model | Optional reviewer ID on the same connection |

When you resume or collect a task, reuse the model, reviewer, project, image, command and budget settings. A stopped task waits for your approval before resuming. Cogbot will not install missing dependencies or run a different image on its own.

## Autonomous tasks

Start in code mode with a selected model and no pending edits. To check a Python project, start Docker with Linux containers and prepare the test image. Choose an image with your dependencies installed. Put `--test` last.

```powershell
docker pull python:3.12-slim
cogbot --test python -m unittest discover
```

```text
/auto Fix checkout for empty orders. Return zero in the pricing module. Update the API to omit the handling fee on empty orders.
/impact
/diff
/apply
```

For a detached local job use `/background` instead of `/auto`. You can exit the CLI and reopen it with the same settings and test command. The computer and model server must stay available. Replace `ID` with the 12-character task ID.

```text
/background Fix checkout for empty orders. Keep the pricing module and API consistent.
/tasks
/task ID
/collect ID
```

- Write separate sentences or lines for independently testable requirements. Cogbot keeps the original goal, splits it into up to 24 items and asks the model for up to 48 dependency-ordered steps with acceptance checks. If the plan omits an item or cannot be parsed, it groups the original items in order. You can inspect the plan, progress, file count and evidence with `/task ID`.
- Steps share one pending proposal. The model has file tools only. It cannot select the test command, invoke the host terminal or apply its changes. Existing recognized test inputs have the same protection as in `/solve`. With full Cogbot and Ollama, short projects under 6,000 characters can provide the entire filtered snapshot for structured planning and review. On larger projects, directly name up to four existing files and relevant functions to help Cogbot select focused excerpts. If a target has no usable excerpt, Cogbot falls back to file tools.
- With `--test`, type `auto` to approve the displayed command for the displayed budget. Cogbot starts with a baseline, checks intermediate steps and runs the configured full command at final verification. For recognized simple pytest, unittest, node --test and go test ./... commands it can select affected tests through the dependency graph before the full run. Other commands use the full suite. Networking stays disabled. Hosted models also require confirmation and may charge for input and output. Failure details can go to the model. Host test mode is disabled for autonomous tasks.
- A separate read-only turn checks each item. A supported item needs a positive model assessment plus a path and changed line ID or an exact added line. Cogbot resolves the citation against the pending diff. For a single identified function pair, a requirement explicitly naming the public API needs evidence from the caller, and a core requirement needs evidence from the implementation. Failed tests are flagged even when the reviewer has cited source. When tests pass and the only problem is missing evidence, Cogbot can use its next repair turn for read-only review. It also shows the reviewer which planned files remain untouched. Missing or ambiguous evidence stays unresolved. Any reviewer can be wrong. A matching line only establishes that the cited change exists. Check behavior with relevant tests.
- By default Cogbot can attempt three repairs using test failures, nearby code, unresolved requirements and caller impact. It stops on repeated proposals and retains the best reviewed candidate, favoring passing tests. No-op implementation steps, repeated failures or regressions can trigger replanning. Each model turn has at most 12 tool steps, also bounded by `--steps`. The prompt shows the upper bound on model turns and test commands. The worker's usage is separate from the interactive process.
- `ready` means the specified command passed, static checks reported no blocking issue and the reviewer supplied evidence for every item. `untested` means the review found support but no test command ran. `needs-review` means some checks remain unresolved. A passing suite only covers what it tested. Review every diff before applying.
- Use `/cancel ID` to request a stop between calls. Use `/continue ID` in the foreground to resume from a completed turn after cancellation, interruption or a provider failure. Approvals expire at the end of the run. A stopped partial proposal can be inspected with `/collect ID`. Collection rechecks the branch, HEAD, readable snapshot, provider, model, runtime, port, project scope, Docker image and test command. Start fresh if the project changed.
- Tasks are stored as local plain JSON under `~/.cogbot/tasks` by project, up to 4 MiB per task. They include the goal, plan, assessments and full pending file contents. A working session key is passed to the detached worker over a pipe. The checkpoint does not store keys, approvals or raw test logs. Sensitive text can still appear in source or summaries. `--no-save` disables these task commands. `/delete-task ID` removes a stopped task after confirmation. Chat and undo records are separate.

### Parallel editing

Use `/parallel` for independent changes in one project. For example, if these two modules do not depend on each other, try the following.

```text
/parallel Update invoice.py to reject negative totals. Update labels.py to trim label whitespace.
/diff
```

To detach the same job, use `/background --parallel TASK`. Confirm the model and test settings with `auto`. The planner can group related work into a single step. Up to three consecutive steps can run concurrently when they have separate requirements and existing files, with no detected dependency between their targets. Overlapping assignments, new paths, protected inputs and dependent steps run in sequence. Check the actual groups under `/task ID`. Each pair of numbers shows the first step and group size.

Every autonomous task in a committed Git repository gets a temporary detached worktree. Independent parallel editors get their own worktrees. Cogbot copies the filtered snapshot, including readable local modifications, with no normal checkout or submodule initialization. Edits stay in memory and tests use isolated copies. Worktrees are removed on normal completion and handled failures. After a hard process kill, inspect `git worktree list` for leftover temporary trees. Folders without a Git commit use in-memory snapshots. Git worktrees share repository metadata and are not a security boundary.

A rejected merge can retry serially in dependency order. Policy and provider failures pause the task. During speculative repairs Cogbot saves the strongest reviewed proposal, including when no proposal passes yet. A newly failing test can cause rollback even if the total failure count falls. Applying checks for external modifications to tracked dependencies, callers and tests. These checks are conservative and cannot prove correctness for dynamic code.

The parallel editors use Cogbot’s portable file tools with the selected provider and model. This isolates each editor from the shared Cogbot tool registry. Each can read the filtered project and stage changes only to its assigned files. They share the launch’s usage meter. The configured runtime handles planning, sequential steps, final review and repairs. Concurrent requests can increase peak memory and hit provider rate limits. A local server can queue requests internally.

Cogbot checks all worker edits in one batch, including syntax and cross-file compatibility. A failed, empty, cancelled or out-of-scope batch leaves its preceding checkpoint intact. Use `/continue ID` to retry a paused task. The configured tests run on the combined proposal. Dependency analysis can miss dynamic imports, so check the diff and test coverage before applying. Ordinary `/auto` remains sequential. Read-only Cogbot investigation remains available separately.

## Working across sessions

Responses stream as they arrive in both runtimes. Use `cogbot --no-stream` to display complete answers. Some model servers return a single response even when streaming is requested. The default Cogbot runtime manages its own provider transport.

1. Try `/index handleLogin` to find matching paths and declarations. Ask a focused question about an implementation and its tests. Cogbot supplies a small list of relevant filenames, symbols and line numbers with the request. The model can query the index again and read individual files.
2. In code mode, ask for a multi-file fix. Cogbot can stage exact unified diffs with several hunks and new files. Invalid context or an excluded path rejects the entire proposed patch. Use `/move OLD NEW` or `/delete PATH` in code mode for separate structural operations. Quote move paths with spaces. Review `/diff` and `/impact`. The model can use `cog_move`. Dynamic imports, complex aliases, package re-exports, case-only renames and binary files can require manual changes. The automated editor refuses to rewrite protected existing tests. Use `/diff` before approving.
3. Exit with `/exit`. Run `cogbot --resume` from the same project to open the latest checkpoint, or use `/sessions` and `/resume ID` inside the CLI. You can also run `cogbot --resume ID`. Use the same provider, model, local port and untracked-file setting. If a pending file changed on disk, restoration stops and keeps the old checkpoint.
4. Check the restored diff, then use `/apply` and type `apply`. Resuming grants no tool approvals and writes no project files. Use `/new` to keep the saved session and start a separate conversation.

**Checkpoint privacy.** Cogbot saves up to 32 recent user/assistant pairs, the mode, model selection, and full text of pending proposals in plain JSON under `~/.cogbot/sessions` by project path. Sessions are limited to 4 MiB each. Raw tool transcripts, credentials and approvals have no fields in the checkpoint. Output and proposals can contain sensitive data. Secret detection is heuristic. A failed save leaves the previous checkpoint in place. Use `--no-save` for sensitive projects. Cogbot logs, explicit project memory and provider retention are separate.

Repeated queries on an unchanged workspace reuse the parsed index and call graph without scanning each file. Editing a proposal, discarding it, applying it or refreshing the project invalidates the cached view. The path and declaration index lives in memory for the command's lifetime. It covers readable files and pending changes. The index tracks up to 512 definitions per parsed file (200 in heuristic mode) and 100,000 per project. It reuses parsed units for unchanged files, invalidating dependent call and search results on edits, discards and refreshes. Use literal search for other cases. Between turns without pending edits, Cogbot checks file metadata and reuses unchanged content. Use `/refresh` to force a full reread, including after replacing files with preserved timestamps.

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
- Local requests use a dummy token. Full Cogbot can include project instructions, skill descriptions, memory and tool output in model requests and retain local logs in the project profile. The portable client refuses HTTP redirects and does not switch providers automatically. Hosted models receive the conversation, requested file excerpts and tool results. Heuristic filtering cannot catch every sensitive value. Keep secrets outside the project and use a trusted local model for sensitive work.
- Cogbot keeps tool history and automatically compresses long conversations. Summaries and subagents may use additional inference. The portable chat keeps up to eight recent conversation pairs within 32,000 characters in memory. A model change clears chat. Resolve edits before switching. Ctrl+C during a model turn rolls back that turn's pending proposals.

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
| /map, /find DESCRIPTION | Inspect central files or search by concept |
| /trace [PATH:]SYMBOL | Follow callers, call sites and callees |
| /impact [PATH], /context TASK | Review pending callers, inspect dependencies or preview selected source |
| /issue [--verify] URL | Preview a public GitHub issue, propose a local change and optionally test it |
| /parallel TASK, /background --parallel TASK | Assign independent steps to concurrent file editors |
| /auto TASK, /background TASK | Plan, implement and check a proposal here or in a detached process |
| /tasks, /task ID | Show recent tasks or inspect a plan and requirement evidence |
| /cancel ID, /continue ID | Stop at a checkpoint or resume in the foreground |
| /collect ID, /delete-task ID | Load a stopped proposal for review or remove a saved task |
| /solve TASK | Propose and test an implementation with bounded repairs |
| /index [query] | Show index counts and find files or declarations |
| /lsp | List supported language servers and query syntax |
| /fix [1-5], /sandbox | Run a bounded repair loop or inspect command isolation |
| /git, /branch [name], /switch NAME | Inspect status, list or create branches, switch locally |
| /commit MESSAGE | Review and commit only the latest applied batch |
| /checkpoints, /undo | Inspect or reverse the latest applied batch |
| /usage, /rates INPUT OUTPUT | Show process totals or set model rates |
| /sessions, /resume [ID] | List recent project checkpoints or resume one |
| /new, /delete-session ID | Start a separate chat or remove a checkpoint |
| /profile | Show the project-specific Cogbot data directory |
| /remember NOTE, /memory | Save a project note or show saved notes |
| /memory remove TEXT | Delete a note by a unique substring |
| /skills, /skills NAME | Discover or inspect project skills |
| /mcp, /mcp connect, /mcp disconnect | Inspect, start or stop configured MCP servers |
| /check | Offline credential and CI hygiene heuristics on the input snapshot |
| /diff, /apply, /discard | Review, save or discard pending changes |
| /refresh, /clear, /exit | Reload files, clear chat and its checkpoint, or leave |

End a line with a backslash for multiline input. One-shot commands such as `cogbot plan "Explain startup"`, `cogbot check`, or `cogbot review "Check CI permissions"` do not create chat checkpoints. Both `/clear` and `/discard` remove the current chat checkpoint. Only `/discard` also drops pending edits from memory.

## Cogbot in a project

Bare `cogbot` starts full Cogbot with Cogbot's curated tools. Type `/profile` to locate the profile under `~/.cogbot/projects`. Each checkout path has separate memory, skills and server configuration. Moving the checkout selects a new profile. Try `/remember Run tests with pytest`, restart, then run `/memory`. Use `/clear` to clear chat. Saved notes persist until removed. Keep secrets out of notes.

Inspect the bundled workflow with `/skills cogbot-regression`. Ask Cogbot to use it on a bug. The model can request approval to update skills or save a note. It can also ask to delegate up to three independent read-only investigations to Cogbot agents using the current model. Their tool access is limited to listing, reading, searching and checking the project.

For MCP, edit only the `mcp_servers` section of the profile's `config.yaml`. Keep tool search off and compression enabled. Substitute a trusted local server and interpreter in this example, restart the CLI, then run `/mcp connect`.

```yaml
mcp_servers:
  example:
    command: python
    args: ["C:/trusted/example_server.py"]
```

Check the configuration before approving startup. Each MCP invocation needs another approval in code mode. Disconnect with `/mcp disconnect`. The browser tool uses Cogbot browser automation and requires a compatible local browser setup. Review the entire Python snippet before allowing it. **Browser code and MCP servers can act directly on your computer, files, network and signed-in sessions.** Their effects are independent of the edit preview and cannot be undone by `/discard`.

## Project boundaries and testing

In a Git checkout the nearest repository root is used, even from a nested directory. Tracked UTF-8 working copies are included by default. Use `cogbot --include-untracked` to add non-ignored untracked files. In a folder without Git, Cogbot uses the current directory, omitting hidden files and folders, common build folders and nested repositories. It skips links, binary files, common secret paths and suspected embedded credentials. The per-file text limit is 2 MiB. Startup scans and filters eligible files. Files larger than 512 KiB and text beyond the 32 MiB eager budget use a content fingerprint and load on access. Full indexing, test snapshots and broad queries can materialize all accepted text. Large repositories still need enough RAM and Docker temporary storage. Interactive sessions cache parsed symbols and call metadata in a per-project SQLite database under `~/.cogbot/projects`. Reopening a project checks file content and parser availability before reuse. Use `--no-save` to disable this cache. Use `--repo PATH` to select another project.

These file filters apply to Cogbot's project tools. Cogbot can also load project context files such as AGENTS.md. Open trusted projects only.

### Commands and test repair

For Windows, start Docker Desktop using Linux containers. Use a trusted local Docker context. Cogbot sends the project snapshot to the selected Docker daemon. For a Python standard-library test suite run the following in PowerShell from your project.

```powershell
docker pull python:3.12-slim
cogbot --test python -m unittest discover
```

Use `/solve TASK` in code mode and type `solve` to authorize one Docker test command for up to four runs. The first run establishes a baseline. Cogbot then attempts the requested change even if the baseline passes, retests, and can use up to two further model turns for repairs. Your model can receive failure output and nearby source lines. The loop stops on a passing result after an edit, a repeated proposal, withheld sensitive output or exhaustion of its budget. A green result applies only to the selected command and snapshot. Existing recognized test files and directly named test scripts are protected during the loop. This guard is heuristic. Always inspect the diff before applying.

Type `/sandbox` to check the exact command. In code mode, type `/fix 2` and confirm with `fix`. Cogbot runs the test and may send the last part of failure output to your model. It can propose up to two repairs and rerun the same test after each. The default is three repair attempts, with a maximum of five. Repeated proposals stop the loop. Changes remain pending. Inspect the implementation and tests in `/diff` before `/apply`.

Use `--image NAME` before `--test` to select an already installed Linux image with your dependencies, `/bin/sh` and `tar`. Keep `--test` last. Docker runs with networking disabled, a read-only root, temporary writable storage, no host project mounts, a non-root user and a configurable command timeout of 300 seconds by default. The filtered snapshot includes pending changes. Dependencies, ignored assets and build outputs may be unavailable. Install a trusted image with all required dependencies in advance. Cogbot never automatically pulls an image or falls back to host execution.

Outside the repair loop, code mode can request individual terminal commands or the predefined test. Each requires `run` approval. **Explicitly choosing `--sandbox host` runs approved commands with your OS permissions and network access** in a temporary copy. The automatic repair loop requires Docker. Browser, MCP, Git and language-server operations have separate host permissions.

### Repair regressions

During `/fix` and `/solve`, a passing test command can still leave a new incompatible call. Cogbot sends those findings into the next repair attempt within the same budget. If a later edit brings back every previously observed failing test and adds more, the loop can restore the earlier proposal and try a different fix. `/auto` also compares failure sets when two candidates have the same test and static-check status. A reduction in failures alone never makes a task ready.

Cogbot recognizes common pytest, unittest, Go and Rust test identifiers in the captured output. Truncated logs, early stops and custom reporters can hide failures. The comparison uses visible names and cannot prove that a test passed. Check the final diff and rerun your full suite.

### Compiler feedback

When a configured check fails, `/fix`, `/solve`, `/auto` and verified issues can use Python tracebacks, TypeScript and C# locations, Rust diagnostic arrows and common Go or GCC-style errors. Cogbot maps locations only to readable snapshot paths, including pending edits. Where static call resolution succeeds it shows the caller and matching declaration together. This does not install or start any compiler. Configure your own test or build command and Docker image.

The graph also follows local npm packages and simple literal HTTP client calls across JavaScript or TypeScript and Python or Node services. Static checks flag removed route and method pairs, incompatible primitive literals at resolved Python calls and stale module imports. Computed paths, middleware, overloaded functions and dynamic dispatch need runtime verification.

Python batches also check for formerly defined names that become unresolved globals after a proposed edit. Dynamic bindings, decorators, conditional definitions and language-specific runtime behavior can still require manual review.

### Language intelligence

Install a trusted server on PATH outside your project. Supported choices include Pyright, pylsp, TypeScript Language Server, clangd, rust-analyzer and gopls. Type `/lsp` for names and syntax, then `/lsp on pyright` and approve the displayed executable. Try `/lsp symbols src/main.py`, `/lsp hover src/main.py 12 8`, `/lsp definition src/main.py 12 8`, `/lsp references src/main.py 12 8` or `/lsp diagnostics src/main.py`. Input positions start at 1. Raw LSP result positions start at 0.

While enabled the model may also request these queries. Queries reuse the approved language server process for identical snapshots. The next query restarts it on a changed snapshot, including proposed edits. Results depend on the server, language, available dependencies and project configuration. Servers run on the host and may load plugins. Use trusted projects only. `/lsp off` disables the integration.

### Git and undo

Use `/git` for local status and `/branch` to list branches. From a clean working tree, `/branch feature/example` creates and switches to a branch. `/switch main` returns to an existing local branch. Confirm each change with `switch`. Review the latest applied files with `/checkpoints`. Use `/commit Add validation` and type `commit` after reviewing the changes. This only commits that batch. Previously dirty or separately staged target files are refused. Unrelated staged files stay staged. Git hooks can run on the host. A failed commit may leave new files staged.

Each apply saves original file contents and resulting file hashes in plain JSON under `~/.cogbot/undo`. `--no-save` keeps undo in process memory. Type `/undo`, review the reverse changes and confirm with `undo`. Newly created files in that batch will be removed. A changed file, branch or HEAD blocks restoration. A successful commit or undo consumes that checkpoint. Chat deletion is independent of file checkpoints. Review or remove older backup files separately when necessary.

The save operation checks for stale files first. Replacement is atomic per file. Cogbot prepares recovery copies and attempts to roll back earlier writes if a later write fails. It preserves detected concurrent changes and reports paths that need manual recovery. If the process stops midway, `/recover` uses the saved journal to propose a rollback. It refuses unknown file contents or a changed Git revision. This requires session storage and applies to reviewed batches. Power loss, damaged storage or concurrent changes may still require manual recovery. Review `git diff` and `git status` including new files. No automatic commits or pushes.

## Development

Use `cogbot --lite` for the dependency-free portable loop with file tools, edit previews and optional predefined tests. The Cogbot-only commands, browser, model-proposed terminal, subagents and MCP integrations are unavailable there. Installing with `install.py --lite` skips provisioning and requires explicit `--lite` when launching. Cogbot never falls back silently.

Run `python -m unittest discover -s cogbot/tests -v` from the repository root. Tests use fixtures and loopback servers. The optional registry test requires the full runtime. The Windows-only test creates and deletes a synthetic vault entry under a unique name.

For a development checkout, run `python -I cogbot/install.py` with Python 3.11+ from the repository root. Keep that checkout in place. Source installs use `~/.cogbot/cogbot.pyz` and the per-user launcher. Remove these manually for a source-only uninstall.

The upstream [license and notices](../LICENSE) are retained.
