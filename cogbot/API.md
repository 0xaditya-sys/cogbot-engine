# Local API and SDKs · v0.19.1

Install the [Python wheel](https://github.com/0xaditya-sys/cogbot-engine/releases/download/v0.19.1/cogbot_sdk-0.19.1-py3-none-any.whl) with pip or the [Node package](https://github.com/0xaditya-sys/cogbot-engine/releases/download/v0.19.1/cogbot-sdk-0.19.1.tgz) with npm. Import Cogbot from `cogbot_sdk` in Python or `cogbot-sdk` in TypeScript. Source examples below use the [Python](sdk.py) and [TypeScript](sdk.ts) modules directly from a checkout.

## Start a server

From the checkout, with Python 3.11 or later and a local tool-capable model running, replace the project path and model ID in this command.

```sh
python -I cogbot/start.py serve --lite --repo /path/to/project --provider ollama --model YOUR_MODEL
```

For a local OpenAI-compatible server use `--provider local --port 1234`. Use `--listen-port` to choose the Cogbot API port. By default the OS selects an available port. Start at the Git root. Model discovery works without a configured model. To use a discovered model, restart with its ID. The provider and model otherwise follow the CLI settings. Choosing a hosted model can send project context to that provider and incur charges.

The first stdout line is a JSON object containing `url`, `token` and `pid`. Keep it private, including in CI logs. The token grants access to this server's project and its configured provider. Never put it in a URL, repository file or prompt. The server listens on IPv4 loopback, rejects browser origins and issues a new token on each launch. Do not expose it through a proxy.

- Add `--background` to detach after startup. Retain the startup JSON in memory to shut down the server. Use Ctrl+C in foreground mode or the authenticated shutdown endpoint when idle.
- By default a client can request proposals and discard them. To enable writing, the operator must start with `--allow-apply`. Clients with the token can then approve changes, so grant it only to trusted programs. Build a human review step into the client.
- By default, bounded conversation history and one pending proposal per session live in memory. Add `--persist-sessions` for restart recovery. Applied changes normally create a local undo checkpoint. With `--no-save` there is no persistent undo or crash journal.
- Normal turns have portable file tools only. Autonomous modes can run the fixed Docker tests authorized at server startup. Clients cannot supply arbitrary shell commands.

## Python

Run from the checkout. This example launches its own server, inspects the proposal and discards it. Substitute the two values before running.

```python
import json
import subprocess
import sys
from cogbot.sdk import Cogbot

raw = subprocess.check_output([
    sys.executable, "-I", "cogbot/start.py", "serve", "--lite", "--background",
    "--repo", "/path/to/project", "--provider", "ollama", "--model", "YOUR_MODEL",
])
connection = json.loads(raw)
client = Cogbot(connection["url"], connection["token"])
try:
    s = client.create()
    turn = client.prompt(s, "Rename the helper and update its callers", "code",
                         on_event=lambda name, data: print(name, data))
    print(turn["answer"])
    if turn["proposal"]:
        print(turn["proposal"]["diff"], turn["proposal"]["findings"])
        turn = client.discard(turn)
    client.close(turn)
finally:
    client.shutdown()
```

For a write-enabled server, after reviewing the exact diff and obtaining approval, call `client.apply(turn, confirm=True)` in place of discard. Keep the returned session for the next request. Treat model output and diff contents as untrusted text.

## TypeScript

Compile with an ES2022 target and run with Node 22 or later. Pass the parsed startup object from your launcher. Call `await client.shutdown()` when your launcher is finished.

```ts
import { Cogbot, type Connection } from "./cogbot/sdk.js";

export async function review(connection: Connection) {
  const client = new Cogbot(connection);
  const session = await client.create();
  const turn = await client.prompt(session, "Review public API changes", "review",
    event => console.log(event.name, event.data));
  await client.close(turn);
  return turn.answer;
}
```

The two clients also expose `status`, `models`, `catalogue`, `capabilities`, `fork`, `select`, `retry`, `create`, `get`, `prompt`, `cancel`, `apply`, `discard`, `close` and `shutdown`. TypeScript uses `await client.apply(turn, true)` for reviewed proposals. Both clients raise `CogbotError` with a numeric `status` on API errors.

## HTTP contract

Send `Authorization: Bearer TOKEN` on every request. For POST and DELETE send a JSON object with `Content-Type: application/json` and a content length of at most 512,000 bytes. Use `{}` where no input is listed. Paths are relative to the startup URL.

| Method and path | Body fields | Successful response |
| --- | --- | --- |
| GET /v1/status | | Version, provider, model, allowApply and active session ID or null |
| GET /v1/catalogue | | Model IDs, tool support and context limits where reported |
| GET /v1/capabilities | | Selected model metadata, including Ollama show data, or null |
| GET /v1/models | | models array from the configured provider |
| GET /v1/sessions | | List of session IDs, revisions and pending flags under sessions |
| POST /v1/sessions | | Session with id, revision 0 and null proposal |
| GET /v1/sessions/{id} | | Current session and pending proposal |
| POST /v1/sessions/{id}/prompt | revision, text, optional mode | Updated session plus answer |
| POST /v1/sessions/{id}/cancel | revision at start of active turn | cancelling true |
| POST /v1/sessions/{id}/fork | revision | New conversation with a copy of the history and no pending changes |
| POST /v1/sessions/{id}/select | revision, files | Keep just these paths for further review |
| POST /v1/sessions/{id}/retry | revision | Recheck and repair an autonomous proposal, with optional SSE |
| POST /v1/sessions/{id}/apply | revision, confirm set to true | Updated session with proposal cleared |
| POST /v1/sessions/{id}/discard | revision | Updated session with proposal cleared |
| DELETE /v1/sessions/{id} | revision | closed true, pending proposal discarded |
| POST /v1/shutdown | | stopped true |

Choose `plan` (default), `review` or `code`. For ordinary turns only code stages edits. A proposal contains `files`, `deleted`, `diff` and `findings`. Resolve it before prompting again. Findings block apply. Approval checks edited files and relevant callers, dependencies and tests against the review snapshot. These static checks cannot prove semantic correctness.

Up to eight sessions share a single workspace. While a turn runs, status and cancellation remain available. Cancellation is cooperative and can wait for the current provider request. Dropping a connection does not guarantee cancellation. Refresh with `get` after a lost response. Never automatically retry approvals. A successful prompt, apply or discard increments the revision.

## Recovery and concurrency

Start with `--persist-sessions --concurrent 2` before the test command. The default is one active turn. Up to four distinct sessions can generate changes concurrently, each with its own overlay. A conflicting request receives HTTP 409. Writes remain exclusive. `status().activeSessions` lists running IDs. Restarted services issue new credentials.

Persistent mode writes local plaintext history, phase checkpoints and diffs under the project profile, up to 4 MiB per session. Only one process can open the same persistent profile at once. Reopen with the same provider, model, project, agent policy, image, tests and task options. Close sessions to delete their records. Do not enable persistence for sensitive work.

Use `fork(session)` to copy a discussion without its pending edits. Use `select(session, files)` to retain only a subset of proposed files. Selection is destructive to the other pending paths. Refresh the diff after every revision. A restored or narrowed autonomous proposal needs `retry(session)` before approval. The retry may make new edits. A stale proposal remains readable and discardable only.

```python
turn = client.prompt(session, "Rename the fee function and update its callers", "auto")
proposal = turn["proposal"]
if proposal and proposal["status"] == "needs-review":
    print(proposal["blockers"], proposal["test"])
    turn = client.retry(turn)
if turn["proposal"]:
    print(turn["proposal"]["diff"])
```

A tool capability or context value of `null` means unknown. Metadata comes from the provider. Actual limits may be lower.

## Remote and autonomous tasks

On a trusted remote machine run `cogbot serve --lite --background --provider ollama --model YOUR_MODEL --listen-port 8765 --repo /path/to/repo --test python -m unittest discover` with Docker and the selected image already available. This authorizes clients to run that test suite against temporary project snapshots. Add `--allow-apply` before `--test` only if you intend to allow reviewed writes. Keep the startup credentials private.

From your workstation, use `cogbot tunnel dev@box --listen-port 8765` with a previously verified OpenSSH host key. Use the remote startup object with either SDK unchanged. Use `sessions()` to rediscover sessions and `get` to refresh the selected one. Ending the tunnel leaves the remote process running. Call `shutdown()` to end it.

Use prompt modes `auto` or `parallel` to plan, edit, check, repair and review. A `phase` event gives the current step, total steps, files and suite run count. A failed verification can retain a review-only proposal. The server withholds unsafe, sensitive or oversized results. A successful result still requires manual approval, and file or Git changes since verification invalidate it. The test command must be explicit and the server enforces Docker isolation. The Python client defaults to a 900-second socket timeout. Increase it for long suites. Use the same revision to cancel an active turn.

## Events and errors

To stream a prompt, set `Accept: text/event-stream`. Each frame contains one `event` line and one JSON `data` line followed by a blank line. The first event is `start` with the session ID, starting revision and mode. Tool events report a call ID, name and status. Progress reports character counts as provider chunks arrive. Full text and the diff are withheld until the result passes sensitive-content checks. The SDK callback receives intermediate events. The terminal `result` becomes the return value. A terminal `error` raises an exception.

```text
event: tool
data: {"id":1,"name":"cog_batch","status":"completed"}

event: progress
data: {"characters":12}

```

Errors contain `status` and `error`. Before streaming starts, HTTP codes include 400 for invalid requests, 401 for authentication, 403 for permission failures, 404 for missing resources, 409 for stale, busy or blocked operations, 422 for withheld results and 502 for provider or workspace errors and 504 for a provider timeout. After streaming starts the same body travels in the terminal error event. A stream with no terminal event is incomplete.

## Reproduce the offline checks

Run `python -m unittest cogbot.tests.test_v018` and `python -m cogbot.tests.test_v018` from the checkout. The second command uses Node 24 to load TypeScript directly. CI also compiles the SDK in strict mode and tests the generated JavaScript. These use a scripted loopback provider and require no model credits.
