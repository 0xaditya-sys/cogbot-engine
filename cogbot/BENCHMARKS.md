# Cogbot 0.6 coding evaluation

December 19, 2026 · Three single-file maintenance tasks on published Python packages.

## What passed

| Target and regression | Cogbot 0.5 | Claude Code 2.1.80 | Cogbot 0.6 candidate |
| --- | --- | --- | --- |
| Requests 2.32.3 · structured JSON media types, charset precedence and existing defaults | Timeout | Timeout | No change, 219.8 s |
| Click 8.1.7 · enabled and disabled tokens, normalization and invalid input | Timeout | Timeout | Passed, 188.6 s |
| python-dotenv 1.0.1 · leading byte-order mark, embedded marks and line numbers | Timeout | Timeout | No change, 288.6 s |

Cogbot went from 0/3 to 1/3. All three turns finished under the five-minute limit. Two responses described edits without staging them. The next priority is closing that gap when a user explicitly requests an edit and the model responds with prose.

This measures two agent harnesses with a shared local Qwen model on CPU runners. No Anthropic-hosted model was used. It cannot establish how Cogbot compares with Claude Code powered by Sonnet or Opus. With one trial per task, different CPU hosts, a cold first model call, different protocol adapters and a fixed time limit, timings are descriptive only. The Claude Code logs include unsupported token-count requests on the local endpoint. The three small, known-file tasks do not cover multi-file features, broad repository discovery, security testing or SWE-bench.

## What changed and why

- All six [baseline attempts](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50466220924) hit 300 seconds. [Adding source context alone](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50466336612) also produced three timeouts. One extra python-dotenv request spent about 93 seconds processing 1,346 input tokens.
- Cogbot now locates named functions, qualified methods and short wrappers. The selected excerpts measured 679 characters for Requests, 531 for Click and 759 for python-dotenv. Each target definition begins beyond line 160. The local file-only path skips a redundant index summary for these requests, caps follow-up reads at 40 lines and keeps project context and memory in the Hermes loop.
- [The second candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50467028384) finished all turns but passed zero tasks. Click took 128.3 s and placed the same token in two branches with different outcomes. Requests took 298.1 s and matched an incorrect suffix. python-dotenv took 245.9 s and proposed a solution in prose without staging a change.
- The [last measured candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50467499405) uses a shorter direct-edit prompt and rejects newly overlapping string cases in adjacent Python return branches. A failed edit restores the previous proposal and reports the affected lines. Other guards cover syntax regressions, ambiguous replacements and line endings. These checks cannot establish semantic correctness.
- After benchmarking, the CLI gained an explicit notice when no edits were staged and additional installer fixes. The notice uses the actual change set, independent of model claims.

## Reproduce

Run **Cogbot benchmark** from GitHub Actions on a trusted branch. Each matrix job installs a pinned [target](bench/run.py) from PyPI into a disposable directory and verifies that the regression checks fail before editing. Both tools receive the same task on separate copies. Cogbot runs through the full Hermes session, with proposals applied only to the disposable copy. Claude Code uses its read and edit tools with accepted edits. Neither agent gets a shell or the grading tests. The grader runs Python 3.12 in a non-root, read-only, network-disabled Docker container. Only an actual target change that passes the assertions earns credit. Check the SCORE lines, since an evaluation job can finish successfully even when the proposed fix fails.

The [workflow](../.github/workflows/cogbot-bench.yml) uses Ollama with Qwen3 4B Instruct (model ID prefix 0edcdef34593), context 65,536, temperature 0, seed 47 and a configured prediction limit of 1,536. The cap is seven agent iterations and 300 seconds per tool per task. Cogbot uses the OpenAI-compatible endpoint and Claude Code uses the Anthropic-compatible endpoint. The baseline ran Cogbot first. Later runs repeated only Cogbot, with the original Claude Code baseline retained. An earlier 32K-context model preflight was excluded because full Hermes rejected the context size.
