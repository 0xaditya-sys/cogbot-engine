# Cogbot 0.19 evaluation

## What changed in 0.19.1

The [release candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51250324549) passed both the two-file pricing and three-file inventory tasks on Qwen3.5 9B and Gemma 4 E4B. Each inventory run passed the withheld tests. On the [first pricing attempt](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51247799257/job/158299532522), Gemma changed the units after an intermediate step passed. Cogbot blocked the broken edit but lost the passing version. With the recovery fix, [the pricing rerun](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51250324549/job/158307871553) restored that earlier step, reran checks and passed review.

Large-repository performance remains a limitation. On Astropy 14539, the [original diagnostic](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51246758745) hit the local response deadline. The [next run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51247799250) completed planning but stopped on an incomplete model response. After adding bounded recovery for truncated responses, the [final diagnostic](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51250324443) reached editing and timed out after 900 seconds without returning a patch for grading. These independent diagnostics do not replace any original trial. We have no 20-issue score for 0.19.1.

## 0.19.0 pilot

All 20 reference patches passed the judge. None of the three clients solved an issue under these conditions. The high error rate makes this pilot useful for diagnosing reliability problems. It cannot establish competitive parity or typical performance with other models.

| Client | Solved | Multi-file solved | Client errors | Timeouts | Empty patches | Graded but unresolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cogbot 0.18.0 | 0/20 | 0/10 | 19 | 0 | 0 | 1 |
| Cogbot 0.19.0 | 0/20 | 0/10 | 19 | 0 | 0 | 1 |
| OpenCode 1.14.48 | 0/20 | 0/10 | 0 | 7 | 12 | 1 |

All three clients produced a graded patch on SymPy 13091. Each patch failed the judge. An empty patch means that the run returned no eligible change. Original Cogbot client errors do not include detailed exception traces, so we cannot attribute all 19 to the same cause.

The [80 per-issue records](bench/results/v0.19.0-pilot/matched/trials.jsonl) contain one reference and three agent outcomes for each case. The [GitHub summary](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51242748365) uses Gemma 4 E4B on CPU runners. The full 100-issue comparison with additional clients remains pending. To reproduce the aggregate from the repository root, run

```sh
python -I cogbot/bench/pilot.py --summary cogbot/bench/results/v0.19.0-pilot --size 20
```

### Controls and method

The [live Docker run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51240873485) passed the pricing and inventory scenarios on Qwen3.5 9B and Gemma 4 E4B. Inventory includes withheld checks. These are two familiar regression tasks. The local 20,000-file retrieval test found the requested producer, caller and tests for all 100 lookups and reparsed one changed file. Neither test provides a competitive ranking.

The [reference checks](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51241843114) validated the frozen manifest and the upstream fixes for SymPy 24443 and Requests 1724. For the legacy Requests checkout, four tests use a loopback HTTP and HTTPS fixture with an ephemeral certificate. No test assertions are removed. This is a modified evaluation environment. Results should be reported separately from official SWE-bench scores.

The [paired pilot](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/51242748365) draws 20 issues across ten repositories in frozen order within each repository, split equally by single-file and multi-file reference solutions. The workflow runs a reference patch before the agents on each host and records invalid controls separately. It compares the 0.18.0 and 0.19.0 portable loops and the pinned OpenCode client on the same local Gemma model. Each receives an edit-only prompt, a fresh checkout and a 900-second cap. The judge runs afterwards. Native tool protocols, internal budgets and client startup costs differ.

Each trial reports its client, exit status, elapsed seconds, token counts when available and judge outcome. Missing results and judge failures block a complete score. Client errors and timeouts are misses. Use the workflow dispatch options for the full frozen 100 and optional extra clients after validating the local model adapters. No current four-agent ranking is established.

# Cogbot 0.17 verification

The client tests use local HTTP model fixtures. They check editor context, inline suggestions, diagnostic explanations, ACP permission decisions, cancellation, multi-file application, terminal interaction, upload handling and review controls. The release workflow extracts and launches the platform packages, checks installed CLI runtimes, activates the VS Code extension, and stages updates with real archives and simulated release metadata.

These checks do not measure coding quality against competing agents. The earlier two-task model comparison below remains historical. The 100-issue cohort remains unscored.

# Cogbot 0.16 evaluation

## Scope

The [autonomy workflow](../.github/workflows/cogbot-autonomy.yml) uses Ollama on CPU, full Hermes, isolated Git worktrees and live Docker. The two tasks are familiar regression checks. Pricing edits a producer and a public caller. Inventory changes three modules and has an extra test withheld from the model. Neither is a comparison with other agents.

The [first run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50727749894) at `edcaea35` passed three of four attempts. Qwen produced a caller that charged a fee for negative input. Its review cited both requirements even though the test failed. Cogbot left the patch in `needs-review`. That workflow originally checked completion separately from quality.

The [follow-up run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50728908351) at `a5627108` uses the same test programs, model weights, seed and tasks. The updated agent checks caller behavior after normalization and can make one fresh exact-edit attempt when a failed proposal repeats. The workflow now requires passing project checks and any held-out checks, in addition to a completed run.

The follow-up passed all four attempts. Both models passed the withheld inventory checks. Gemma used two verification rounds on inventory. [All eight attempts](bench/autonomy-v0.16.jsonl) include the original failure. These two repeated scenarios cannot establish a general success rate.

## Real-repository checks during inference

The frozen 100-issue cohort below remains unscored. The runner now captures changed paths before applying edits to the temporary checkout, including additions and deletions. To exercise the repair loop, pass `--suites PATH` to `predict` with an operator-supplied JSON mapping. Use the following structure with an installed image containing compatible dependencies and the test runner.

```json
{
  "psf/requests": {"image": "requests-tests:local", "command": ["python", "-m", "pytest", "-q"]}
}
```

Use only trusted command definitions and disposable, offline Docker containers. Do not place grading patches, hidden tests or credentials in these images. Repositories with no mapping run without test feedback. Inference and grading remain separate. Pin the images, record the configuration and use the same suites for all clients before comparing. The prediction label includes the suite configuration hash to prevent resuming a run with a different setup.

# Cogbot 0.15 evaluation

## Live autonomous checks

[Four GitHub Actions runs](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50711634711) used Ollama on CPU, full Hermes, disposable Git worktrees and Docker. Each of the two tasks ran once per model on the isolation and repair implementation at `a58bc149`. This is a smoke test on familiar tasks. It does not measure general success on unseen repositories or establish a ranking.

| Model | Pricing, two files | Inventory, three files | Held-out inventory checks |
|---|---|---|---|
| Qwen 3.5 9B | Passed in one round | Passed in one round | Passed |
| Gemma 4 E4B | Passed in one round | Passed in two rounds | Passed |

[Records](bench/autonomy-v0.15.jsonl) · [Task definitions, test commands and extra assertions](bench/autonomous.py)

## Real-repository benchmark

[100 fixed issues](bench/verified-100.json) from [SWE-bench Verified](https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified) cover ten repositories. A deterministic hash orders 40 issues with multi-file reference patches and 60 with single-file patches. This is a custom subset. The issues are public and may occur in model training data. They were excluded from Cogbot's earlier fixture suites. The manifest pins the dataset revision, base commits and issue hashes. Neither the reference patch nor the evaluation tests are included in the agent's prompt. The agent can read tests already in the base repository.

Use a dedicated Linux evaluation machine with Git, Docker, adequate image storage, Python and Ollama. Keep secrets off the evaluator. Pull the desired model first. Install the compatible upstream grader with `python -m pip install swebench==4.1.0`. Without a suite mapping inference uses portable file-only editing without test feedback. Each task has 1,800 seconds by default. The official Docker harness runs repository tests separately against each submitted patch. It does not feed hidden tests back into inference.

```sh
python cogbot/bench/verified.py validate
python cogbot/bench/verified.py predict --model qwen3.5:9b --output qwen.jsonl
python cogbot/bench/verified.py grade --output qwen.jsonl
python cogbot/bench/verified.py score --report PATH_TO_GRADER_REPORT.json
```

Use a separate output file per model. Prediction resumes by issue ID. Failed attempts and timeouts keep empty patches so all 100 attempts count. The grader also accepts a complete predictions file from an external client in the same format. Check for infrastructure errors before reporting a score. The frozen cohort and grader checks are separate from an agent evaluation. No full 100-issue score is claimed here.

The [reference check](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50713148742) validated the manifest and accepted the original SymPy 24443 fix. For Requests 1724, the original fix passed 86 tests and failed two HTTP tests, `test_mixed_case_scheme_acceptable` and `test_unicode_multipart_post`. The cause is unresolved. Keep the case in the cohort and investigate before publishing any model score. Neither result measures Cogbot.

# Cogbot 0.13 evaluation

The [fixture validation](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50613587751) checked 100 broken projects and their reference fixes. The [three external clients](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50613695827) and [Cogbot](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50614025433) use the same task, grader and telemetry files. The [scorecard workflow](../.github/workflows/cogbot-scorecard.yml) checks both scorecards and requires 800 unique records per comparison. A green job means the runner worked. Check the graded outcomes for model performance.

## Results and candidate selection

[Selected scorecard](bench/SCORECARD-v0.13.md) · [800 graded attempts](bench/results-v0.13.jsonl) · [Other candidate](bench/SCORECARD-v0.13-wrapper.md) · [Other candidate records](bench/results-v0.13-wrapper.jsonl)

| Cogbot editing approach | All 200 | Two-file 100 | Original 100 | Original two-file 40 |
|---|---:|---:|---:|---:|
| [Generate both bodies, constrain the retry](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50614025433) | 116 | 53 | 64 | 22 |
| [Supply the forwarding call on the first attempt](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50633410830) | 105 | 39 | 57 | 12 |

The second candidate supplied the existing delegation up front for simple wrappers. We reran all 200 Cogbot attempts and kept all 600 external records fixed. The branch keeps the original editing strategy, which passed more two-file attempts. The fixed delegation is still available on retry. The first editing run predates the focused planning change for large repositories, which only affects autonomous tasks. No individual attempts were substituted. These tasks informed candidate selection and single-run variation can affect the outcome.

On the original tasks the selected version scored 64/100 overall and 22/40 on two-file attempts. Cogbot 0.12 scored 73/100 and 27/40. The five-minute CPU deadline strongly affected the comparison. Claude Code timed out 110 times, OpenCode 125 and Codex 184. See the paired completions in the scorecard for attempts where both clients exited successfully.

## Editing comparison

- The [original tasks](bench/tickets.py) are the familiar regression suite. The [second cohort](bench/extension.py) has 50 new tasks frozen before running the clients. No client receives the reference solution or grader. These are small public fixtures in a familiar format. They are unsuitable for estimating success on unseen production repositories.
- There are 20 tasks per language across Python, JavaScript, TypeScript, Go and Rust. Twenty older tasks and 30 new ones require both an implementation and its public caller to change. Each client gets 100 tasks with Qwen 3.5 9B and another 100 with Gemma 4 E4B. Each comparison uses one trial per task, model and client. Only Cogbot ran a second time.
- Client versions are Cogbot 0.13, OpenCode 1.14.48, Codex CLI 0.179.0 and Claude Code 2.1.353. The model IDs are `56671c2ab938` and `dc35e8d9c606`. Ollama uses a 65,536-token context, a 1,536-token generation setting, seed 47 and temperature zero. Individual client protocols, prompts, token accounting and tools differ. GitHub-hosted Ubuntu CPU runners can vary in speed.
- Each prompt asks for edits only and explicitly forbids tests. The 300-second wall limit includes client startup and inference. A timeout scores zero even if files changed. The [grader](bench/compare.py) separately checks paths, compiles where applicable and exercises both functions in an isolated container. Only successful checks earn credit. The examples do not prove delegation or cover every possible input.
- Client process tree RSS is sampled approximately every 250 ms. It excludes model serving and the grader, can miss brief spikes and can double-count shared memory. Token counters depend on what each client reports. A missing counter is unknown. Pairwise completion rates favor shorter tasks. Neither the speed nor the accuracy ranking establishes performance on the vendors’ hosted models.

Use `python cogbot/bench/test_matrix.py` to check the cohort split and validator. To reproduce both checked-in reports, run `python cogbot/bench/check_v013.py`. To rebuild the final one from GitHub Actions while artifacts are retained, download the trial artifacts into separate folders named for their run IDs under `trials/` and run the following commands.

```sh
gh run download 50613695827 --pattern 'trials-*' --dir trials/50613695827
gh run download 50614025433 --pattern 'trials-*' --dir trials/50614025433
python cogbot/bench/v013.py trials --external 50613695827 --cogbot 50614025433
python cogbot/bench/v013.py results-v0.13.jsonl
```

## Autonomous verification

Separate checks exercise the [two- and three-file scenarios](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50614025413), [historical Humanize issues](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50614025442) and [upstream Click and Packaging changes](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50614149157). The latter two are maintenance requests against pinned upstream code. Each uses a narrow reproducer and a separate Docker check containing more cases. The historical issues use the issue repair command. Click and Packaging exercise the autonomous planner, verifier and reviewer. Check the held-out results separately from the model's own review. The comparison table excludes these exercises.

| Autonomous exercise | Qwen 3.5 9B | Gemma 4 E4B |
|---|---|---|
| Two-file pricing | Passed | Passed |
| Three-file inventory with hidden checks | Passed | Passed after a repair |
| Humanize #57 | Passed | Unchanged |
| Humanize #62 | Passed | Unchanged |
| Humanize #171 | Unchanged | Failed |
| Click boolean conversion, revised planner | Passed | Failed |
| Packaging helper and re-export, revised planner | Passed | Passed after a repair |

[Attempt records and diagnostic event types](bench/autonomy-v0.13.jsonl) include the first upstream run. Three attempts ended with incomplete model responses and one reached the time limit. For larger projects with explicitly named files, Cogbot now supplies a bounded excerpt for each requested file and asks for structured plans and edits. The [full four-trial rerun](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50617508845) passed three. The tasks informed that revision, so they are development checks. The change only affects autonomous tasks. The editing comparison runs separately from these autonomous checks.

Two [extra OpenCode diagnostics](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50617509040) per model used the same client and budget on Go task IDs 30 and 34. Gemma emitted text with no tool events or changed files. Qwen reached the time limit. These four traces do not establish why the client stopped on other tasks.

---

# Cogbot 0.12 CLI evaluation

December 20, 2026 · [All 300 trials](bench/results-v0.12.jsonl) · [50 tasks](bench/tickets.py) · [Grader](bench/compare.py) · [Reproduce the comparison](bench/comparison.py)

Cogbot passed **73/100** attempts, up from 60/100 in 0.11. It passed **27/40** tasks requiring changes to both an implementation and its public caller. The extra review costs time. Median wall time per attempt rose from 33.1 to 63.25 seconds, including timeouts.

## What the comparison measures

[Cogbot](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50578306676), [Claude Code and Codex](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50576778294) received the same 50 requests once each with Qwen 3.5 9B and Gemma 4 E4B. There were 100 attempts per client across Python, JavaScript, TypeScript, Go and Rust. The prompts asked for in-place edits and prohibited running tests. The benchmark covers ordinary editing under a five-minute CPU deadline. Separate autonomous checks below cover planning, review and Docker feedback.

| Client | Passed | Two files | Timeouts | Median seconds |
| --- | ---: | ---: | ---: | ---: |
| Cogbot 0.12 | 73/100 | 27/40 | 2 | 63.25 |
| Claude Code 2.1.353 | 29/100 | 4/40 | 66 | 300.2 |
| Codex CLI 0.179.0 | 4/100 | 0/40 | 94 | 300.2 |

Timeouts dominate the ranking. In the 34 pairings where both Cogbot and Claude Code finished, Claude Code passed 29 and Cogbot passed 25. In the six where Cogbot and Codex finished, Cogbot passed six and Codex passed four. These subsets favor tasks each client could finish quickly. Neither subset estimates accuracy with unlimited time. At timeout, Claude Code had edited files in 19 cases and Codex in six. Partial work received no credit.

These are familiar, small regression tasks used during development. Client prompts, tool access and model protocols differ. We cannot infer the ranking on unfamiliar production repositories, with native hosted models, on GPUs or with longer deadlines.

## Results by model and language

Each row covers 50 trials. Each language contributes ten. The two-file column is a subset of 20.

| Model | Client | Pass | Timeout | Unchanged | Failed checks | Other | Median seconds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:9b | cogbot | 39 | 2 | 4 | 5 | 0 | 96.1 |
| qwen3.5:9b | codex | 4 | 46 | 0 | 0 | 0 | 300.2 |
| qwen3.5:9b | claude | 7 | 42 | 0 | 1 | 0 | 300.2 |
| gemma4:e4b | cogbot | 34 | 0 | 3 | 13 | 0 | 42.0 |
| gemma4:e4b | codex | 0 | 48 | 2 | 0 | 0 | 300.2 |
| gemma4:e4b | claude | 22 | 24 | 4 | 0 | 0 | 272.3 |

| Model | Client | Python | JavaScript | TypeScript | Go | Rust | Two files |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:9b | cogbot | 5 | 7 | 9 | 10 | 8 | 16 |
| qwen3.5:9b | codex | 0 | 0 | 0 | 0 | 4 | 0 |
| qwen3.5:9b | claude | 4 | 1 | 0 | 1 | 1 | 2 |
| gemma4:e4b | cogbot | 8 | 7 | 4 | 7 | 8 | 11 |
| gemma4:e4b | codex | 0 | 0 | 0 | 0 | 0 | 0 |
| gemma4:e4b | claude | 5 | 3 | 3 | 5 | 6 | 2 |

## Which changes held up

| Attempt type | 0.11 | 0.12 | Newly passing | Regressions |
| --- | ---: | ---: | ---: | ---: |
| Implementation only | 40/60 | 46/60 | 11 | 5 |
| Implementation and caller | 20/40 | 27/40 | 9 | 2 |
| Overall | 60/100 | 73/100 | 20 | 7 |

The [0.11 baseline](bench/results-v0.11-cogbot.jsonl) comes from [the last 0.11 workflow](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50543891852). We matched by task and model. TypeScript improved from 8/20 to 13/20. Seven formerly passing attempts regressed. Qwen missed `initials`, `week_start`, `basename` and `triangle`. Gemma missed `FloorTen`, `route` and `header`. Both 0.12 timeouts were on Qwen, for `suffix` and `triangle`.

Of 40 two-file attempts, Cogbot changed both files 38 times. Eleven of those changes failed grading. The other two attempts left the project unchanged. Across all attempts, 18 failed checks and seven produced no change. An edit to both files is insufficient evidence that either layer behaves correctly.

The [first candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50577277485) passed 70/100 and 24/40 two-file trials. The installed grammar test caught a missing Go statement-list traversal in the new result-use check. We fixed the parser and repeated all 100 Cogbot attempts on [b482662](https://github.com/0xaditya-sys/cogbot-engine/commit/b482662d71e502b9019c1f87e1259654e380b256). The table uses the entire later run. [First candidate data](bench/results-v0.12-first.jsonl) remain separate. The two external clients used the same unchanged task definitions, pinned clients and grading code on [4a6d0f8](https://github.com/0xaditya-sys/cogbot-engine/commit/4a6d0f879250b202ca53d0137f00c18858374873). Run-to-run variation prevents attributing the score difference to an individual change.

## Autonomous checks and repair

The [separate autonomous run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50577277483) used the first candidate before the Go fix. Both models reached `ready` on both Python scenarios. The two-file pricing task passed the Docker retest. The three-file inventory task also passed held-out checks across 375 input combinations and substitution checks for delegation. Each of the four proposals passed in its first verification round, so these examples alone do not measure repair success.

The [CLI integration run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50579864880) used a scripted model with actual Docker tests. The first edit fixed one failure, the second reintroduced it, and Cogbot restored the earlier proposal before correcting the caller. The fourth test run passed. The working files stayed unchanged. The [packaging workflow](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50578306717) verified installation on Windows, macOS and Linux.

## Reproduction

- The [fixture check](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50577277443) rejected all 50 broken baselines and accepted the reference fixes. Separate network-disabled graders checked the final source. Time includes client startup and local model loading, excluding grading.
- GitHub-hosted Ubuntu CPU runners used Ollama, one instance per five tasks. The workflow checked model IDs `56671c2ab938` and `dc35e8d9c606`. Defaults were temperature 0, seed 47, 65,536 context tokens and 1,536 output tokens per response. Clients can override defaults.
- Cogbot used full Hermes, file-only access and a seven-step budget. Structured pairs can use up to two requests for initial generation and either repair or review. A counterexample is a model prediction. The independent grader alone determines success. Claude Code used the Messages endpoint with Read, Edit, Write, Grep and Glob. Codex used the Responses endpoint with a shell inside a disposable container. See the [client image](bench/agents.Dockerfile) and [workflow](../.github/workflows/cogbot-bench.yml).
- From the repository root run `python cogbot/bench/comparison.py`. It checks completeness and job grouping, prints the scores and compares the two versions. Each record identifies the source Actions run and job.

# Cogbot 0.10 coding evaluation

December 20, 2026 · [Per-attempt records](bench/results-v0.10.jsonl) · [Issue grader](bench/issues.py) · [Workflow](../.github/workflows/cogbot-issues.yml)

## Historical GitHub issues

With Docker feedback enabled, Qwen solved **2 of 3** and Gemma solved **0 of 3**. Each issue used a pinned revision of [Humanize](https://github.com/python-humanize/humanize). Both models ran on the same three bugs. These six attempts measure a narrow Python repair task. The 0.9 comparison across clients and languages is a separate experiment below.

| Public issue | Qwen 3.5 9B | Gemma 4 E4B |
| --- | --- | --- |
| [#57](https://github.com/python-humanize/humanize/issues/57) · Format zero without raising a math domain error | Passed | Unchanged |
| [#62](https://github.com/python-humanize/humanize/issues/62) · Return `NaN` for a NaN input | Passed | Unchanged |
| [#171](https://github.com/python-humanize/humanize/issues/171) · Treat a tiny negative interval as a moment | Timed out | Failed checks |

[Verification run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50523596044) · [Engine revision](https://github.com/0xaditya-sys/cogbot-engine/commit/4fa7125d7bae06ceb10c69248b26df05137d0a43)

Each trial first reproduced the bug on a pinned revision in Docker. Cogbot received a short issue summary and the actual package source, without upstream history, tests or the reference fix. The harness invoked the proposal path directly, with a fixed reproducer approved for up to three runs. A repeat proposal stopped the loop early. A pass required an edit confined to the expected source file and a separate network-disabled Docker run that checked the bug and additional ordinary cases. The extra assertions were outside the model workspace. The full upstream suite was outside the scope of this check.

Gemma's numeric edits triggered Python validation and left no pending change. Its time formatting proposal still returned a day for a negative microsecond. Qwen reached the 1,200-second limit on #171. That job failed and the score includes the timeout.

Both models used full Hermes and local Ollama on Ubuntu GitHub-hosted CPU runners. The workflow checked the model IDs `56671c2ab938` and `dc35e8d9c606`. Settings were seed 47, temperature 0, a 65,536-token context, 1,536 output tokens per response, seven steps per turn and a 1,200-second evaluation limit. Times in the records cover the proposal and grading loop after baseline reproduction. A timeout counts as a miss.

The [earlier development run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50522964824) scored 2/6. Qwen passed the numeric cases and timed out on #171 at 540 seconds. Gemma left #57 unchanged and failed the other checks. A Docker download failed before inference on Gemma #57 and was retried. We then changed the engine, enabled feedback and extended the time limit, so this pair of runs cannot isolate the effect of feedback.

## Checking two related files

The [autonomy fixture](bench/autonomous.py) requires a core pricing function and its public wrapper to change together. A separate Docker run checks the resulting behavior. The harness also checks that the proposal matches the saved task, the working files remain untouched and a `ready` task has passing tests and evidence for every requirement.

In an [early run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50523352809), Qwen changed only the core, yet the reviewer credited both requirements. The failed Docker check kept it in `needs-review`. Gemma passed. For a uniquely resolved pair, the reviewer now has to cite a changed line in the caller for an explicit API requirement.

| [Release candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50524346875) | Files changed | Docker | Supported requirements | Task state |
| --- | --- | --- | --- | --- |
| qwen3.5:9b | 2 | Passed | 1/2 | needs-review |
| gemma4:e4b | 2 | Failed | 1/2 | needs-review |

Qwen passed the behavior checks but did not supply a valid changed-line citation for the API requirement. Gemma changed both files but used fractional dollars where the tests expected integer cents. This fixture tests a single small project. A successful workflow means the harness checked the recorded outcome, including any model failure.

## Repeated repository lookups

The [scale test](bench/scale.py) builds a synthetic in-memory project with 20,000 short Python files. Each query must return the implementation, its caller and a test, with matching results across both lookup paths. On the [release candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50524346876), changing one caller reparsed one file and discarding restored the call link.

| Runner | Queries matched | Cold index and call graph | Median with snapshot rescan | Median with cached snapshot |
| --- | --- | --- | --- | --- |
| Ubuntu | 100/100 | 1,344 ms | 2.134 ms | 0.019 ms |
| Windows | 100/100 | 2,080 ms | 2.934 ms | 0.030 ms |

Both warm measurements use the same build. Each cached lookup immediately follows the same query with the snapshot shortcut disabled. These timings exclude reading a repository from disk and model generation. They do not measure end-to-end task latency.

# Cogbot 0.9 coding evaluation

December 19, 2026 · [300 scored attempts](bench/results-v0.9.jsonl) · [50 tasks](bench/tickets.py) · [Scorer](bench/compare.py)

Cogbot passed **51 of 100** attempts across both open-weight models, up from 36 on the 0.8 run. The biggest improvement was on tasks that require changes in two files, from 5/40 to **13/40**. Both models still missed more than half of those tasks.

## Results under the five-minute CPU limit

| Model | Client | Pass | Timeout | Unchanged | Failed checks | Other | Median seconds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:9b | cogbot | 25 | 0 | 6 | 19 | 0 | 58.5 |
| qwen3.5:9b | codex | 0 | 50 | 0 | 0 | 0 | 300.2 |
| qwen3.5:9b | claude | 7 | 39 | 0 | 4 | 0 | 300.2 |
| gemma4:e4b | cogbot | 26 | 0 | 6 | 18 | 0 | 23.5 |
| gemma4:e4b | codex | 0 | 48 | 2 | 0 | 0 | 300.2 |
| gemma4:e4b | claude | 16 | 29 | 2 | 3 | 0 | 300.2 |

| Model | Client | Python | JavaScript | TypeScript | Go | Rust | Two files |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:9b | cogbot | 5 | 4 | 3 | 9 | 4 | 5 |
| qwen3.5:9b | codex | 0 | 0 | 0 | 0 | 0 | 0 |
| qwen3.5:9b | claude | 2 | 2 | 0 | 3 | 0 | 7 |
| gemma4:e4b | cogbot | 3 | 8 | 4 | 4 | 7 | 8 |
| gemma4:e4b | codex | 0 | 0 | 0 | 0 | 0 | 0 |
| gemma4:e4b | claude | 1 | 4 | 2 | 2 | 7 | 4 |

Each row covers 50 attempts. Each language has ten tasks per model and client. The final column is a subset of 20 tasks requiring coordinated edits in both files. Timeouts receive no credit and are included in the median. Failed checks include compiler, type and behavior failures. Other includes scope violations, invalid files and client errors.

The time limit strongly affected the ranking. Claude Code passed 23/100 with 68 timeouts. Codex passed 0/100 with 98 timeouts and two unchanged projects. Twenty Claude Code and four Codex attempts had edited files at timeout. The grader does not check partial work after the deadline. The Codex logs include a fallback model metadata warning for the local alias. This experiment cannot establish how the clients compare with their usual hosted models, on GPUs, with longer budgets or on production repositories.

## Where Cogbot improved and where it failed

| Attempt subset | 0.8 | 0.9 | Newly passing | Previously passed, now missed |
| --- | ---: | ---: | ---: | ---: |
| Implementation only | 31/60 | 38/60 | 12 | 5 |
| Implementation and public API | 5/40 | 13/40 | 9 | 1 |
| Overall | 36/100 | 51/100 | 21 | 6 |

The comparison pairs [0.8](bench/results-v0.8.jsonl) with 0.9 by task and model. Of the 40 two-file attempts, Cogbot changed both files and passed 13 times, changed both and failed eight times, changed just one and failed 13 times, and left both unchanged six times. The six previously passing attempts that regressed were Qwen's `attribute`, `bits`, `minutes` and `stripQuery`, plus Gemma's `FloorTen` and `duration`. There is one trial per pairing. Hardware variation and model behavior can affect individual outcomes.

The [first 0.9 candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50510509767) passed only 15/100, with 78 unchanged projects. The function-body validator frequently rejected the local model's output. After inspecting these failures, we clarified the body format in the user prompt and taught the validator to strip matching function signatures while rejecting unrelated declarations. We repeated **all 100** Cogbot attempts. The tables use this entire second run, including its misses. [First-run records](bench/results-v0.9-first.jsonl) are kept separately. The tasks are public and informed development, so these scores measure a known regression suite.

## Autonomous task check

The main comparison uses ordinary coding turns. Its prompts explicitly prohibit tests and tell the client to stop after editing. To exercise planning and repair, we separately ran [a two-requirement pricing task](bench/autonomous.py) with full Hermes, a disposable project, a fixed Docker test command and a separate retest. The original files had to remain unchanged. No points from this check count toward the 300 trials.

[Both models passed the Docker assertions and independent retest](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50516971430) after changing both files. Gemma provided matching changed-line evidence for both requirements and reached `ready`. Qwen did not supply acceptable evidence for either item. Cogbot kept the passing proposal marked `needs-review`. This is one example per model and does not estimate general autonomous reliability.

On the [earlier build](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50510736187), Gemma passed and Qwen changed only one file and failed. Both runs kept the user's source unchanged.

## Protocol and reproduction

- [Cogbot 0.9](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50515394601) ran at [fddc72a](https://github.com/0xaditya-sys/cogbot-engine/commit/fddc72aded560cf49c7b7024ad22afb13df95828). It used full Hermes with file tools, a seven-step budget and up to two calls for a structured edit. [Codex CLI 0.179.0](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50509595658) used Ollama's Responses endpoint and an isolated shell. [Claude Code 2.1.353](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50509631304) used the Messages endpoint with read, edit, write, glob and grep. Tool protocols, prompts and internal limits vary by client.
- Each job checked the Ollama base model ID prefix, `56671c2ab938` for Qwen3.5 9B and `dc35e8d9c606` for Gemma 4 E4B. Defaults were seed 47, temperature 0, a 65,536-token context and up to 1,536 predicted tokens per request. Clients can override defaults. No hosted model API was used.
- Ubuntu CPU runners shared one local model process per five attempts. Each client got a fresh two-file project with ten functions per layer. All clients received identical prompts and a 300-second deadline including startup and model loading. Hidden-at-run-time checks ran in separate network-disabled containers. A passing turn must finish successfully, change source, leave no extra files and pass the checks. [Fixture validation](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50510470366) rejected all 50 broken baselines and accepted all 50 reference fixes.
- Use the manual **Cogbot fixtures**, **Cogbot benchmark** and **Cogbot autonomous smoke** workflows on a trusted commit. The main matrix uses 60 jobs and significant downloads. A green job means grading finished. Read the SCORE or AUTONOMY lines for coding outcomes. Each JSONL trial includes GitHub Actions run and job IDs. [CLI checks](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50515394629) also exercise the installed command and cross-file retrieval.

```sh
python cogbot/bench/report.py cogbot/bench/results-v0.9.jsonl
python -I cogbot/bench/retrieval.py
```

---

# Cogbot 0.8 coding evaluation

December 19, 2026 · Three coding CLIs, two local open-weight models, 50 tasks per pairing. The benchmark contains 300 independent attempts.

## Results

| Model | Client | Pass | Timeout | Unchanged | Failed checks | Other | Median seconds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:9b | cogbot | 20 | 3 | 2 | 24 | 1 | 46.4 |
| qwen3.5:9b | codex | 1 | 44 | 1 | 4 | 0 | 300.1 |
| qwen3.5:9b | claude | 6 | 40 | 0 | 4 | 0 | 300.2 |
| gemma4:e4b | cogbot | 16 | 3 | 7 | 24 | 0 | 30.1 |
| gemma4:e4b | codex | 0 | 46 | 4 | 0 | 0 | 300.2 |
| gemma4:e4b | claude | 21 | 25 | 2 | 2 | 0 | 295.8 |

Each row contains 50 trials. The median includes timeouts. A timeout gets no credit, including when the client has already changed files. Other covers unexpected files, invalid output or a nonzero client exit. The failed-checks column includes test, compiler and type errors in completed edits.

| Model | Client | Python | JavaScript | TypeScript | Go | Rust | Two files |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:9b | cogbot | 3 | 5 | 4 | 4 | 4 | 2 |
| qwen3.5:9b | codex | 0 | 0 | 1 | 0 | 0 | 0 |
| qwen3.5:9b | claude | 3 | 2 | 0 | 0 | 1 | 0 |
| gemma4:e4b | cogbot | 2 | 3 | 4 | 2 | 5 | 3 |
| gemma4:e4b | codex | 0 | 0 | 0 | 0 | 0 | 0 |
| gemma4:e4b | claude | 1 | 6 | 0 | 7 | 7 | 6 |

The language columns each have 10 tasks. The last column covers the 20 tasks requiring coordinated changes to both the implementation and its public interface.

Across the two models Cogbot passed 36/100 attempts, Claude Code passed 27/100 and Codex passed 1/100. The five-minute budget materially shaped this order. Codex timed out 90 times, Claude Code 65 times and Cogbot 6 times. File changes were already present at the deadline for 11 Codex attempts and 19 Claude Code attempts. These partial edits were not graded for correctness. One Cogbot Rust run exhausted the Hermes turn budget.

The largest gap for Cogbot was changing both sides of an interface. On two-file tasks Cogbot passed 5/40 attempts, Claude Code 6/40 and Codex 0/40. On 16 of those attempts Cogbot changed just one file and failed the checks. On ten more, both files changed but the implementation still failed. The index can help locate relevant code, but finding both layers does not guarantee a correct edit.

[Separate retrieval checks](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50499779214) on Windows and Linux confirmed both paths appeared in the selected context for all 50 prompts after the numeric-range fix. Those checks used the same known fixtures and did not run inference. They earn no coding credit.

## What was compared

- [Cogbot 0.8 candidate](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50493923909) at [ed9b15c](https://github.com/0xaditya-sys/cogbot-engine/commit/ed9b15cb542f18d8d9750be0ee244d23fbda650a) used a full Hermes session and its file tools. The release adds a review of callers outside a pending change, ranks declarations within semantic file matches and fixes a retrieval bug where numeric ranges such as `0..100` looked like file paths. Four prompts contained such ranges. Their original scores stand. The results belong to that measured commit.
- [Codex CLI 0.179.0](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50493318735) used the local Responses endpoint and had shell access inside a disposable container. [Claude Code 2.1.353](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50493097515) used the local Messages endpoint with read, edit, write, glob and grep tools. Both containers had access to the local model and their temporary project without an external network or host checkout. A preliminary Codex setup run tried to pull the alias while offline. We configured the local endpoint directly before scoring.
- Each job verified the base Ollama model ID prefix, either `56671c2ab938` (Qwen3.5 9B) or `dc35e8d9c606` (Gemma 4 E4B). Model defaults were seed 47, temperature 0, 65,536 context tokens and 1,536 predicted tokens per request. Clients may override defaults. There was no hosted inference. Tool protocols, client prompts, internal turn limits and context use differ. Cogbot uses seven agent steps with up to two calls for a structured edit. The common external budget is 300 seconds per task.
- All three clients saw the same source, task and wall-clock budget on separate GitHub-hosted Ubuntu CPU runners. Each group ran five fresh clients and temporary projects, sharing an Ollama process for those five attempts. Startup and model loading count toward time. Hardware variance and prefix caching can affect scores.
- Each project is a generated two-file maintenance fixture with ten functions per layer. The prompts name the behavior and symbol, without specifying the target file. The [50 tasks](bench/tickets.py) are public. Only source files are placed in the client workspace. The same hidden-at-run-time checks validate both layers and exercise boundary cases. The [controls](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50492923212) confirmed that all original versions failed and all reference fixes passed. Grading runs in non-root, network-disabled containers with read-only input. A pass requires a completed turn, a source change, no extra files and passing checks. The checks do not guarantee all unrelated behavior was preserved.
- This measures small edits under a CPU deadline. It cannot rank general engineering ability, hosted Codex or Claude models, or production performance on large repositories. Each pairing has one attempt per task. This is a different suite from 0.7. Do not compare their percentages as a version-to-version change.

## Reproduce

Run **Cogbot fixtures** in GitHub Actions to validate the [grader](bench/compare.py), then **Cogbot benchmark** on a trusted revision. The [full matrix](../.github/workflows/cogbot-bench.yml) runs 60 jobs and downloads substantial model weights. Review the SCORE lines. A successful job means it finished grading, including failed attempts. Each [trial record](bench/results-v0.8.jsonl) includes the run and job IDs. To inspect a job, append `/actions/runs/<run>/job/<job>` to the GitHub repository URL.

```sh
python cogbot/bench/report.py cogbot/bench/results-v0.8.jsonl
python -I cogbot/bench/retrieval.py
```

The offline [retrieval check](bench/retrieval.py) builds 5,000 generated Python files in memory. Across 100 exact-symbol queries it verifies that the returned snippets contain the definition, two callers and a test three hops away, excluding the unrelated legacy module. A one-file change must remove a stale call and reparse only that file. All 100 queries passed locally. This checks a fixed graph pattern and excludes disk scanning, inference and real-world semantic relevance.

---

## Historical results for Cogbot 0.7

December 19, 2026 · Six tasks on published Python packages · Local inference only

### Results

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

### What the evaluation measures

- Each job installs a pinned package, checks that a regression fails on the original, and gives Cogbot the task and target paths. The first three tasks repeat 0.6. The last three require implementing a function and exporting it from a second file.
- The full Hermes session runs on an Ubuntu CPU runner with file tools only. The model never sees the grader and cannot run commands. The harness applies proposals only to a temporary copy. A passing score requires a successful agent exit, changes to every required file, no additional changed or created files, and passing assertions in a non-root, read-only Python 3.12 container with networking disabled.
- These are small, known-path tasks used during development. The [first run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50482421488) scored 2/6 for Qwen3.5 and 2/6 for Gemma. The [second run](https://github.com/0xaditya-sys/cogbot-engine/actions/runs/50482924766) scored 4/6 and 2/6. The final candidate added a second review for a single replacement and clearer feedback on rejected changes. Code changes and runner variability prevent attributing score differences to a single feature.
- The suite does not measure repository discovery, the interactive `/solve` test loop, other languages or general coding ability. There was no hosted inference or Claude Code comparison in 0.7. The historical Claude Code run below used local Qwen weights.

### Reproduce the 0.7 evaluation

The [0.7 workflow](https://github.com/0xaditya-sys/cogbot-engine/blob/v0.7.0/.github/workflows/cogbot-bench.yml) is preserved at the release tag. Inspect the `SCORE` line per job. A green workflow indicates the evaluation ran, including when the model failed a task. [Task definitions and checks](https://github.com/0xaditya-sys/cogbot-engine/blob/v0.7.0/cogbot/bench/run.py) are public. The workflow downloads models and packages and uses 15 separate runners. It needs no model API key.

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
