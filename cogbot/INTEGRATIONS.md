# Agents and integrations

## Start locally

Put the JSON below in `~/.cogbot/agents.json`. For a single checkout, put it in the directory printed by `/profile` in a full CLI session. That file takes precedence over the personal file. Cogbot does not load this configuration from a cloned repository. Keep keys out of JSON. Use the existing key manager or provider environment variables.

```json
{
  "skills": {
    "contracts": "Trace imports, consumers and boundary cases before changing an API."
  },
  "agents": {
    "builder": {
      "instructions": "Implement the smallest complete change and explain test coverage.",
      "skills": ["contracts"],
      "write": ["src/*", "tests/*"],
      "permissions": {"cog_move": "ask", "cog_test": "deny"}
    },
    "critic": {
      "skills": ["contracts"],
      "write": [],
      "permissions": {"*": "deny", "cog_read": "allow", "cog_search": "allow", "cog_impact": "allow"}
    }
  },
  "workflows": {
    "change": [
      {"agent": "builder", "mode": "code", "prompt": "Implement {{input}}"},
      {"agent": "critic", "mode": "review", "prompt": "Review the pending edits for {{input}}"}
    ]
  }
}
```

Start with `cogbot --lite --agent builder` after configuring a model. Use `/agents`, `/agent builder` or `/workflow change update the invoice calculation`. Selecting an agent starts a fresh chat. In desktop or web, use the command palette to select an agent or run a workflow on the text in the composer. Workflow steps share a file overlay, pass the previous response as untrusted context and roll back together on tool policy errors, model failures or cross-file findings. The final review is advisory. Inspect the diff before applying.

Agent profiles use the portable tool loop. Rules apply to model tools. They do not restrict the operator or turn reading into a filesystem sandbox. Automatic context selection can include files independently of explicit reads. Exact names take priority over `*`. Use an empty write list for a read-only agent. Patterns match complete repository-relative paths with Python fnmatch semantics, so `*` can match nested paths. Permission to stage a change never grants permission to apply it. Asking without an available approval channel stops the action. Detached tasks bind the selected policy to the checkpoint.

## Routes and fallback

Use `/models` or the Discover button to inspect the current connection. Set a `routes` field inside an agent to choose different models for planning, editing and review. Replace these example IDs with installed models.

```json
{
  "default": [{"provider":"ollama","model":"local-coder"}],
  "code": [
    {"provider":"ollama","model":"local-coder"},
    {"provider":"local","port":1234,"model":"alternate-coder"}
  ],
  "review": [{"provider":"ollama","model":"local-reviewer"}]
}
```

An explicit default sets the starting connection. A mode route overrides it. Each list accepts one to four entries. Each listed provider may receive prompts, history and source, and hosted providers may bill for use. A transient connection, rate-limit or server error can trigger fallback. Cogbot restores the turn's original edits and buffers streamed text while trying another route. Permission failures, malformed model responses and calls with external effects do not trigger retries.

## Trusted plugins and lifecycle hooks

Put a command in the top-level `plugins` object, for example `{"caps":["/absolute/path/to/python","-I","/absolute/path/to/caps.py"]}`. Enable it with `"plugins":["caps"]` inside an agent. Its tool is `plugin_caps` and receives a JSON object with a text field on stdin. An example Python plugin follows.

```python
import json
import sys

data = json.load(sys.stdin)
print(json.dumps({"result": data["text"].upper()}))
```

An agent's `hooks` object maps `before_turn`, `before_tool`, `after_tool` or `after_turn` to command arrays using the same format. Hook input contains the agent name and event plus the mode, tool and arguments, tool and success flag, or changed file list respectively. Return a JSON object with `allow` set to false or exit nonzero to abort. Hooks have a 15-second timeout and a 64,000-byte response limit.

These executables run with **your operating system privileges** in a temporary working directory and a reduced environment. They are trusted host programs. Only configure software you control. Use `--access ask` to enable integrations in an agent session. Configured hooks run automatically. Plugin and MCP tools default to asking on each call. File-only workflows, web, desktop, the API and autonomous workers exclude executable hooks and external tools.

## Remote MCP

Provide a registered public OAuth client with a loopback redirect at `http://127.0.0.1:<dynamic-port>/callback`. Configure a top-level `remotes` entry using the service's actual endpoints.

```json
{
  "docs": {
    "url":"https://docs.example.org/mcp",
    "authorize":"https://identity.example.org/authorize",
    "token_url":"https://identity.example.org/token",
    "client_id":"your-public-client",
    "scope":"read"
  }
}
```

Add `"remotes":["docs"]` to the selected agent. Use `/remote login docs`, approve the connection and complete authorization in the browser. The client uses authorization code with PKCE, binds the resource to the configured HTTPS URL, and keeps the bearer token in memory. Use `/remote` to list connections and `/remote logout docs` to forget the token locally. When an expiry and refresh token are supplied, Cogbot rotates the token in memory before the next call. Otherwise log in again. A failed tool call is never replayed automatically. Provider-side revocation is separate.

This adapter supports Streamable HTTP protocol 2025-06-18, JSON and SSE replies, paginated tool discovery and synchronous calls. For same-origin discovery, replace both authorization endpoints with an HTTPS `issuer` in the trusted configuration. Keep the public client ID and resource URL. Cross-origin endpoints must be configured explicitly. Tool names have the form `mcp_docs_lookup`. Only approve calls when their arguments can be shared with the remote server.

## GitHub automation

Work from a clean checkout of the exact default branch commit for drafts or the PR base commit for review. Set `GH_TOKEN` with access to the checkout's origin. Use `cogbot pr-review owner/repo#42 --lite` or `cogbot draft owner/repo#7 --lite --test python -m unittest discover`. Add `--publish` before `--test` for an explicit write. Local Ollama works with these CLI commands. Docker needs the selected test image installed.

- Review reads patch data against the base files. It refuses incomplete, oversized or sensitive patch sets. An optional comment is bound to the reviewed commit. The reviewer cannot approve or merge.
- Draft creation requires a passing Docker check, changed-line evidence, cross-file validation and an unchanged base. It can create regular source and regression-test files in supported languages. Hidden paths, deletions and modifications to existing test inputs remain blocked. The agent runs new tests against the base with the fix removed and requires a newly identified failure before publishing. Runners without recognizable failure identifiers may require manual PR creation. It creates a new branch and draft. Reusing an existing branch fails. If GitHub blocks draft creation after creating a branch, inspect that branch before retrying.
- The [Actions workflow](../.github/workflows/cogbot-automation.yml) is opt-in. Configure `COGBOT_PROVIDER` and `COGBOT_MODEL` as repository variables and `COGBOT_MODEL_KEY` as an Actions secret. The hosted runner requires a hosted provider and may incur model charges. Use `COGBOT_TEST` for a JSON array of Docker test arguments. Manually dispatch from the default branch with an issue or PR number. Publishing defaults to off. Repository settings must allow Actions to create draft PRs.
- Set `COGBOT_AUTO_REVIEW=true` only if you want automatic comments on non-draft same-repository PRs against the default branch. Keep it unset for manual use. Protect workflow changes and grant write access only to trusted maintainers. No fork checkout is executed by the review job.

See the [API guide](API.md) for SSH forwarding, SDKs, background service operation and verified parallel tasks.
