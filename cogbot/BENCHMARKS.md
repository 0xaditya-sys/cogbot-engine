# Cogbot 0.7 coding evaluation

December 19, 2026 · Six tasks on published Python packages · Local inference only

## Results

[Final evaluation](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50483390478) on [6e1dc5b](https://github.com/0xaditya-sys/cogbot-engine/commit/6e1dc5b621fd6998df051e7e6e6a0d5420db7dd8). Each cell records one attempt and elapsed agent time in seconds. A dash means the model was outside that task's evaluation matrix.

| Package and requirement | Qwen3.5 9B | Gemma 4 E4B | Qwen3 4B Instruct |
| --- | --- | --- | --- |
| Requests 2.32.3 · case-insensitive +json and charset precedence | Failed checks, 126.2 s | Failed checks, 40.4 s | No change, 89.7 s |
| Click 8.1.7 · enabled and disabled boolean tokens | Pass, 134.5 s | Failed checks, 63.8 s | No change, 101.6 s |
| python-dotenv 1.0.1 · leading BOM and original line numbers | Pass, 153.9 s | No change, 66.2 s | No change, 45.2 s |
| packaging 24.2 · add and export `is_stable` | Pass, 120.8 s | Pass, 115.1 s | — |
| idna 3.10 · add and export `to_ascii` | Timeout, 300.1 s | No change, 190.0 s | — |
| itsdangerous 2.2.0 · add and export `encode_text` | Pass, 202.9 s | Pass, 46.2 s | — |
| **Total** | **4/6** | **2/6** | **0/3** |

Qwen3.5 passed two of the three original tasks and two of the three new two-file tasks. It missed the mixed-case media type in Requests and timed out on idna. Gemma passed the same two multi-file tasks. It hardcoded example media types, missed the enabled token in Click, proposed a literal invisible character in python-dotenv and introduced invalid indentation in idna. Cogbot rejected the last two proposals before applying any changes.

The smaller Qwen3 4B model fell from 1/3 on 0.6 to 0/3 here. All three proposed edits failed exact source matching. The provider selection changed from generic local to Ollama on the same server software to activate structured proposals. The grading rules also tightened. This comparison combines changes in the harness, model interface and runner conditions.

## What the evaluation measures

- Each job installs a pinned package, checks that a regression fails on the original, and gives Cogbot the task and target paths. The first three tasks repeat 0.6. The last three require implementing a function and exporting it from a second file.
- The full Hermes session runs on an Ubuntu CPU runner with file tools only. The model never sees the grader and cannot run commands. The harness applies proposals only to a temporary copy. A passing score requires a successful agent exit, changes to every required file, no additional changed or created files, and passing assertions in a non-root, read-only Python 3.12 container with networking disabled.
- These are small, known-path tasks used during development. The [first run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50482421488) scored 2/6 for Qwen3.5 and 2/6 for Gemma. The [second run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50482924766) scored 4/6 and 2/6. The final candidate added a second review for a single replacement and clearer feedback on rejected changes. Code changes and runner variability prevent attributing score differences to a single feature.
- The suite does not measure repository discovery, the interactive `/solve` test loop, other languages or general coding ability. There was no hosted inference or Claude Code comparison in 0.7. The historical Claude Code run below used local Qwen weights.

## Reproduce the 0.7 evaluation

Run [Cogbot benchmark](../.github/workflows/cogbot-bench.yml) from GitHub Actions on a trusted revision. Inspect the `SCORE` line per job. A green workflow indicates the evaluation ran, including when the model failed a task. [Task definitions and checks](bench/run.py) are public. The workflow downloads models and packages and uses 15 separate runners. It needs no model API key.

Ollama 0.40.24 uses model ID prefixes `56671c2ab938` (qwen3.5:9b), `dc35e8d9c606` (gemma4:e4b) and `0edcdef34593` (qwen3:4b-instruct). Settings are temperature 0, seed 47, 65,536 context tokens, a configured 1,536 prediction limit, seven agent steps and a 300-second timeout. Timing includes startup and cold inference. Individual runs can vary.

---

## Historical results for Cogbot 0.6

December 19, 2026 · Three single-file maintenance tasks on published Python packages.

### What passed

| Target and regression | Cogbot 0.5 | Claude Code 2.1.80 | Cogbot 0.6 candidate |
| --- | --- | --- | --- |
| Requests 2.32.3 · structured JSON media types, charset precedence and existing defaults | Timeout | Timeout | No change, 219.8 s |
| Click 8.1.7 · enabled and disabled tokens, normalization and invalid input | Timeout | Timeout | Passed, 188.6 s |
| python-dotenv 1.0.1 · leading byte-order mark, embedded marks and line numbers | Timeout | Timeout | No change, 288.6 s |

Cogbot went from 0/3 to 1/3. All three turns finished under the five-minute limit. Two responses described edits without staging them. The next priority is closing that gap when a user explicitly requests an edit and the model responds with prose.

This measures two agent harnesses with a shared local Qwen model on CPU runners. No Anthropic-hosted model was used. It cannot establish how Cogbot compares with Claude Code powered by Sonnet or Opus. With one trial per task, different CPU hosts, a cold first model call, different protocol adapters and a fixed time limit, timings are descriptive only. The Claude Code logs include unsupported token-count requests on the local endpoint. The three small, known-file tasks do not cover multi-file features, broad repository discovery, security testing or SWE-bench.

### What changed and why

- All six [baseline attempts](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50466220924) hit 300 seconds. [Adding source context alone](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50466336612) also produced three timeouts. One extra python-dotenv request spent about 93 seconds processing 1,346 input tokens.
- Cogbot now locates named functions, qualified methods and short wrappers. The selected excerpts measured 679 characters for Requests, 531 for Click and 759 for python-dotenv. Each target definition begins beyond line 160. The local file-only path skips a redundant index summary for these requests, caps follow-up reads at 40 lines and keeps project context and memory in the Hermes loop.
- [The second candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50467028384) finished all turns but passed zero tasks. Click took 128.3 s and placed the same token in two branches with different outcomes. Requests took 298.1 s and matched an incorrect suffix. python-dotenv took 245.9 s and proposed a solution in prose without staging a change.
- The [last measured candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50467499405) uses a shorter direct-edit prompt and rejects newly overlapping string cases in adjacent Python return branches. A failed edit restores the previous proposal and reports the affected lines. Other guards cover syntax regressions, ambiguous replacements and line endings. These checks cannot establish semantic correctness.
- After benchmarking, the CLI gained an explicit notice when no edits were staged and additional installer fixes. The notice uses the actual change set, independent of model claims.

### Historical method

The original workflow is available at the [v0.6.0 tag](https://github.com/0xaditya-sys/cogbot-engine/tree/v0.6.0). Each matrix job installs a pinned [target](https://github.com/0xaditya-sys/cogbot-engine/blob/v0.6.0/cogbot/bench/run.py) from PyPI into a disposable directory and verifies that the regression checks fail before editing. Both tools receive the same task on separate copies. Cogbot runs through the full Hermes session, with proposals applied only to the disposable copy. Claude Code uses its read and edit tools with accepted edits. Neither agent gets a shell or the grading tests. The grader runs Python 3.12 in a non-root, read-only, network-disabled Docker container. Only an actual target change that passes the assertions earns credit. Check the SCORE lines, since an evaluation job can finish successfully even when the proposed fix fails.

The [0.6 workflow](https://github.com/0xaditya-sys/cogbot-engine/blob/v0.6.0/.github/workflows/cogbot-bench.yml) uses Ollama with Qwen3 4B Instruct (model ID prefix 0edcdef34593), context 65,536, temperature 0, seed 47 and a configured prediction limit of 1,536. The cap is seven agent iterations and 300 seconds per tool per task. Cogbot uses the OpenAI-compatible endpoint and Claude Code uses the Anthropic-compatible endpoint. The baseline ran Cogbot first. Later runs repeated only Cogbot, with the original Claude Code baseline retained. An earlier 32K-context model preflight was excluded because full Hermes rejected the context size.
