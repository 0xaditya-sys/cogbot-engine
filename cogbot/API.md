# Local API and SDKs · v0.18 preview 1

Use this branch to integrate Cogbot with a trusted local tool. The Python and TypeScript clients ship as [Python source](sdk.py) and [TypeScript source](sdk.ts). Distribution through package registries is pending.

## Start a server

From the checkout, with Python 3.11 or later and a local tool-capable model running, replace the project path and model ID in this command.

```sh
python -I cogbot/start.py serve --lite --repo /path/to/project --provider ollama --model YOUR_MODEL
```

For a local OpenAI-compatible server use `--provider local --port 1234`. Use `--listen-port` to choose the Cogbot API port. By default the OS selects an available port. Start at the Git root. Model discovery works without a configured model. To use a discovered model, restart with its ID. The provider and model otherwise follow the CLI settings. Choosing a hosted model can send project context to that provider and incur charges.

The first stdout line is a JSON object containing `url`, `token` and `pid`. Keep it private, including in CI logs. The token grants access to this server's project and its configured provider. Never put it in a URL, repository file or prompt. The server listens on IPv4 loopback, rejects browser origins and issues a new token on each launch. Do not expose it through a proxy.

- Add `--background` to detach after startup. Retain the startup JSON in memory to shut down the server. Use Ctrl+C in foreground mode or the authenticated shutdown endpoint when idle.
- By default a client can request proposals and discard them. To enable writing, the operator must start with `--allow-apply`. Clients with the token can then approve changes, so grant it only to trusted programs. Build a human review step into the client.
- Each session keeps bounded conversation history and one pending proposal in memory. Restarting loses both. Applied changes normally create a local undo checkpoint. With `--no-save` there is no persistent undo or crash journal.
- This preview runs the portable file tools. It cannot execute shell commands or tests. Inspect the diff, run project checks separately and use version control.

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

The two clients expose `status`, `models`, `create`, `get`, `prompt`, `cancel`, `apply`, `discard`, `close` and `shutdown`. TypeScript uses `await client.apply(turn, true)` for reviewed proposals. Both clients raise `CogbotError` with a numeric `status` on API errors.

## HTTP contract

Send `Authorization: Bearer TOKEN` on every request. For POST and DELETE send a JSON object with `Content-Type: application/json` and a content length of at most 512,000 bytes. Use `{}` where no input is listed. Paths are relative to the startup URL.

| Method and path | Body fields | Successful response |
| --- | --- | --- |
| GET /v1/status | | Version, provider, model, allowApply and active session ID or null |
| GET /v1/models | | models array from the configured provider |
| POST /v1/sessions | | Session with id, revision 0 and null proposal |
| GET /v1/sessions/{id} | | Current session and pending proposal |
| POST /v1/sessions/{id}/prompt | revision, text, optional mode | Updated session plus answer |
| POST /v1/sessions/{id}/cancel | revision at start of active turn | cancelling true |
| POST /v1/sessions/{id}/apply | revision, confirm set to true | Updated session with proposal cleared |
| POST /v1/sessions/{id}/discard | revision | Updated session with proposal cleared |
| DELETE /v1/sessions/{id} | revision | closed true, pending proposal discarded |
| POST /v1/shutdown | | stopped true |

Choose `plan` (default), `review` or `code`. Only code can stage edits. A proposal contains `files`, `deleted`, `diff` and `findings`. Resolve it before prompting again. Findings block apply. Approval checks edited files and relevant callers, dependencies and tests against the review snapshot. These static checks cannot prove semantic correctness.

Up to eight sessions share a single workspace. While a turn runs, status and cancellation remain available. Cancellation is cooperative and can wait for the current provider request. Dropping a connection does not guarantee cancellation. Refresh with `get` after a lost response. Never automatically retry approvals. A successful prompt, apply or discard increments the revision.

## Events and errors

To stream a prompt, set `Accept: text/event-stream`. Each frame contains one `event` line and one JSON `data` line followed by a blank line. The first event is `start` with the session ID, starting revision and mode. Tool events report a call ID, name and status. Progress reports character counts as provider chunks arrive. Full text and the diff are withheld until the result passes sensitive-content checks. The SDK callback receives intermediate events. The terminal `result` becomes the return value. A terminal `error` raises an exception.

```text
event: tool
data: {"id":1,"name":"cog_batch","status":"completed"}

event: progress
data: {"characters":12}

```

Errors contain `status` and `error`. Before streaming starts, HTTP codes include 400 for invalid requests, 401 for authentication, 403 for permission failures, 404 for missing resources, 409 for stale, busy or blocked operations, 422 for withheld results and 502 for provider or workspace errors. After streaming starts the same body travels in the terminal error event. A stream with no terminal event is incomplete.

## Reproduce the offline checks

Run `python -m unittest cogbot.tests.test_v018` and `python -m cogbot.tests.test_v018` from the checkout. The second command uses Node 24 to load TypeScript directly. CI also compiles the SDK in strict mode and tests the generated JavaScript. These use a scripted loopback provider and require no model credits.
