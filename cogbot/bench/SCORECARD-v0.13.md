# Cogbot 0.13 evaluation

Each client attempted the same 100 tasks with each of two local models. The first 50 are the existing suite. Tasks 51–100 are the new cohort. Both cohorts include two-file tasks. Timeouts count as misses.

| Client | Model | Pass | Existing | New | Two files | Timeouts | Client errors | Median s |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| cogbot | qwen3.5:9b | 62/100 | 35/50 | 27/50 | 28/50 | 5 | 0 | 92.2 |
| cogbot | gemma4:e4b | 54/100 | 29/50 | 25/50 | 25/50 | 1 | 0 | 46.0 |
| cogbot | combined | 116/200 | 64/100 | 52/100 | 53/100 | 6 | 0 | 66.3 |
| opencode | qwen3.5:9b | 0/100 | 0/50 | 0/50 | 0/50 | 100 | 0 | 300.2 |
| opencode | gemma4:e4b | 1/100 | 0/50 | 1/50 | 0/50 | 25 | 0 | 168.9 |
| opencode | combined | 1/200 | 0/100 | 1/100 | 0/100 | 125 | 0 | 300.2 |
| codex | qwen3.5:9b | 2/100 | 1/50 | 1/50 | 0/50 | 95 | 0 | 300.2 |
| codex | gemma4:e4b | 2/100 | 0/50 | 2/50 | 0/50 | 89 | 0 | 300.2 |
| codex | combined | 4/200 | 1/100 | 3/100 | 0/100 | 184 | 0 | 300.2 |
| claude | qwen3.5:9b | 16/100 | 13/50 | 3/50 | 4/50 | 72 | 0 | 300.2 |
| claude | gemma4:e4b | 50/100 | 28/50 | 22/50 | 21/50 | 38 | 0 | 276.6 |
| claude | combined | 66/200 | 41/100 | 25/100 | 25/100 | 110 | 0 | 300.2 |

## Resource use

Medians with reporting counts in parentheses. Token counts use completed attempts with client-reported values. Providers account for caching and reasoning differently. RSS samples cover the client process tree, including timeouts, excluding Ollama and grading. Shared pages can count more than once. Missing measurements stay missing.

| Client | Model | Input tokens | Output tokens | Peak RSS MiB |
|---|---|---:|---:|---:|
| cogbot | qwen3.5:9b | 1315.0 (95) | 147.0 (95) | 280.4 (100) |
| cogbot | gemma4:e4b | 1244.0 (96) | 132.5 (96) | 282.3 (100) |
| opencode | qwen3.5:9b | n/a | n/a | 356.9 (100) |
| opencode | gemma4:e4b | 7282.0 (4) | 269.0 (4) | 355.4 (100) |
| codex | qwen3.5:9b | 25037.0 (5) | 699.0 (5) | 137.3 (100) |
| codex | gemma4:e4b | 8666.0 (11) | 202.0 (11) | 139.7 (100) |
| claude | qwen3.5:9b | 16512.5 (28) | 808.0 (28) | 132.1 (100) |
| claude | gemma4:e4b | 19723.5 (62) | 1303.0 (62) | 132.4 (100) |

## Paired completions

Both clients exited successfully on these pairs. Selection favors quicker tasks.

- On 74 matched attempts Cogbot passed 43 and opencode passed 1.
- On 16 matched attempts Cogbot passed 12 and codex passed 4.
- On 87 matched attempts Cogbot passed 52 and claude passed 63.

