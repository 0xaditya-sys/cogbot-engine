# Cogbot Engine

A personal, terminal-based coding assistant built on [Hermes Agent](https://github.com/NousResearch/hermes-agent). Choose one project, one model and one task. Review each proposed patch before writing to disk. This is the first alpha. No dashboard, account or hosted execution is required.

## First run

Use Git and Python 3.11–3.14 for the portable runner. Run these commands from a terminal. Pass the root of a separate Git project as `--repo`.

```sh
git clone --depth 1 https://github.com/0xaditya-sys/cogbot-engine.git
cd cogbot-engine
python -m cogbot --version
python -m cogbot providers
python -m cogbot check --repo ../my-project
```

On Windows use `py` in place of `python` if needed. The check command runs offline. It flags some embedded credentials and GitHub Actions settings without printing credential values. Exit codes are 0 for no warnings, 1 for warnings and 2 for a configuration or execution error. A clean check provides limited evidence and cannot establish that a project is secure.

## Work with a model

Start a local tool-capable model in Ollama or a local OpenAI-compatible server. For example, if you have the indicated Ollama model installed, try these from the fork root.

```sh
python -m cogbot plan "Trace the entry points and suggest a small first test" --runtime portable --repo ../my-project --provider ollama --model qwen3:8b
python -m cogbot review "Review CI permissions and recommend least privilege changes" --runtime portable --repo ../my-project --provider ollama --model qwen3:8b
python -m cogbot code "Add a regression test for empty input" --runtime portable --repo ../my-project --provider ollama --model qwen3:8b --test python -m unittest discover
```

For the Hermes runtime, the default, use its bundled environment setup. Initial activation can download dependencies. Replace the model ID with one available to you.

**PowerShell**

```powershell
.\cogbot\run.ps1 plan "Explain the build" --repo ..\my-project --provider ollama --model qwen3:8b
```

**Linux, macOS or WSL**

```sh
bash cogbot/run.sh plan "Explain the build" --repo ../my-project --provider ollama --model qwen3:8b
```

The launchers call the upstream development environment. When it is already activated, `python -m cogbot` works directly. The Hermes path registers project tools with the Hermes registry, checks the actual tool list, then calls `AIAgent.run_conversation`. The portable runner uses the same tools with a separate Python standard-library loop for Chat Completions endpoints. It does not install or invoke Hermes.

## Model settings

Set `COGBOT_PROVIDER` and `COGBOT_MODEL` to avoid repeating flags. Use a tool-capable model ID supplied by the selected provider. Keep API keys in your environment. Cogbot does not require or read keys from the target project's .env files.

| Provider | Connection | Runtime |
| --- | --- | --- |
| ollama | 127.0.0.1 port 11434 | Both |
| local | 127.0.0.1 port 1234, change with --port for vLLM or llama.cpp | Both |
| openai | OPENAI_API_KEY for OpenAI API models | Both |
| anthropic | ANTHROPIC_API_KEY for Claude via the native SDK | Hermes |
| deepseek | DEEPSEEK_API_KEY | Both |
| gemini | GEMINI_API_KEY for the compatible endpoint | Both |
| openrouter | OPENROUTER_API_KEY for hosted models including Claude | Both |

A ChatGPT subscription alone does not configure API authentication. Direct Anthropic requires the upstream Anthropic extra. Gemini uses an API key and never requires the upstream Google OAuth client. Hosted models can incur charges. There is no automatic switch from local to a hosted provider in the portable runner. Use the portable local route if you need a simple loopback-only model client.

## What the agent can do

- **plan** and **review** expose only file listing, literal search, numbered reads and local checks. Review focuses on defensive fixes and regression coverage.
- **code** adds exact replacements and new files in memory. Supply a unique match for each change. The terminal shows a unified diff. Type `apply` to save, or press Enter to discard. Noninteractive runs discard proposals. No automatic commits, pushes, shell or model-selected commands.
- **--test** must be last. It lets the agent request your exact command. Type `run` to execute it on a temporary copy with a reduced environment and a 90-second timeout. Output can be sent to the model. Use trusted code only. This runs with your operating system privileges, has network access and provides no security sandbox. Check the proposed code or decline and run tests yourself after reviewing the diff. The copy excludes dependencies and untracked files, so some builds require manual verification.
- **--steps** limits iterations to 18 by default, with a maximum of 100. It does not impose a monetary budget.

## Boundaries of this alpha

Use trusted repositories. Cogbot reads working copies of Git-tracked UTF-8 files, including uncommitted edits. It skips linked, binary, oversized and common credential paths. Limits are 512 KiB per file and 32 MiB of total text. The snapshot may be incomplete. Files with credential-like patterns are withheld. Heuristics can miss secrets and can exclude legitimate examples. Hosted providers receive the task and tool results. Review data before use. The Hermes profile lives under `~/.cogbot/hermes` and may retain local runtime logs.

A stale-file check precedes writes. Replacement is atomic per file, and an interrupted batch can still be partially applied. Use a clean Git branch and review `git diff` and `git status` afterwards, including untracked new files. File deletion, autonomous shell execution, long-term project memory and cloud execution are outside this version.

## Developer checks

```sh
python -m unittest discover -s cogbot/tests -v
```

The portable suite starts a loopback model fixture that requests a read and an edit. The tests also run a small Python program against proposed changes. For the additional Hermes registry test, set `COGBOT_TEST_HERMES=1` in the activated Hermes environment before running the same command. The fixture checks protocol behavior, not the reasoning quality of a model. Run a live smoke test on a disposable project before relying on a provider.

The original Hermes source, licensing notices and documentation are retained in this fork. See the [license](../LICENSE).
