<p align="center">
  <img src="assets/logo.svg" width="120" alt="Carrot logo">
</p>

<h1 align="center">Carrot</h1>

<p align="center"><b>Free, self-hosted AI code review for GitHub pull requests.</b><br>
Bring your own key. No per-seat pricing. Run it against a local model and your code never leaves your network.</p>

<p align="center">
  <a href="https://github.com/mdayan8/carrot/actions/workflows/ci.yml"><img src="https://github.com/mdayan8/carrot/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-orange" alt="AGPL-3.0"></a>
  <img src="https://img.shields.io/badge/dependencies-0-brightgreen" alt="zero dependencies">
  <img src="https://img.shields.io/badge/python-3.9%2B-blue" alt="Python 3.9+">
</p>

---

CodeRabbit lists **$24, $48 and $72 per developer per month (billed annually)** and offers self-hosting only on Enterprise. It is free on public repositories. Claude Code Review averages **$15-25 per review**. A team of ten pays hundreds of dollars a month to have a model read diffs.

Carrot does the single-pass version for the cost of the tokens, on your own runners, with the model you choose.

## Set it up in one minute

```yaml
# .github/workflows/carrot.yml
name: carrot
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
permissions:
  pull-requests: write
  contents: read
jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: mdayan8/carrot@v0.3.0
        with:
          anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
```

That is the whole setup. Every pull request gets severity-ranked inline comments and one summary comment that updates in place instead of piling up.

## Why Carrot

| | CodeRabbit | Claude Code Review | Carrot |
|---|---|---|---|
| Price | $24-72 per dev per month, billed annually (free on public repos) | about $15-25 per review | your API tokens, typically cents per PR |
| Self-host | Enterprise plan only | no | yes, it is the only mode |
| Bring your own key | no | no | yes |
| Fully local models | no | no | yes (Ollama, vLLM, LM Studio) |
| Source | closed | closed | AGPL-3.0 |

<sub>Prices from [coderabbit.ai/pricing](https://www.coderabbit.ai/pricing) and [claude.com/resources/articles/code-review](https://claude.com/resources/articles/code-review), checked December 2026. Carrot is a focused single-pass reviewer, not a multi-agent deep review. Pick the tool that fits the PR.</sub>

## What it does

- **Reviews only what changed.** Comments land on lines the diff actually adds. Anything the model points elsewhere is discarded, never posted.
- **Ranks findings** as blocker, major, minor or nit, and shows only what clears your threshold.
- **One-click fixes.** When the model has a one-line fix, it comes as a GitHub suggested change.
- **Idempotent.** Push again and Carrot does not repeat itself: comments it already made are skipped, and the summary is edited in place.
- **Any model.** Anthropic, OpenAI, Gemini, Groq, OpenRouter, Ollama, or any OpenAI-compatible endpoint.
- **Safe on untrusted PRs.** The diff is treated as data. Instructions hidden in code comments are ignored. Fork PRs get read-only tokens, so Carrot prints findings to the job summary instead of failing.
- **Tough on edge cases.** Renames, binary files, deleted files, CRLF, quoted paths, huge diffs, truncated model output, rate limits and retries are all handled and tested.
- **Works anywhere.** Pipe `git diff` into it, or emit SARIF for GitHub code scanning.
- **Secret scrubbing.** Well-known token shapes (AWS, GitHub, Anthropic, OpenAI-style, Google, Slack keys, JWTs, private-key headers, `password = "..."` assignments) are replaced with `[REDACTED]` before the diff goes to the model. Best effort, on by default, switch off with `"redact_secrets": false`.
- **Know the cost before you send.** `carrot review --stdin --estimate` prints the prompt size and approximate input tokens and sends nothing. Add `--price-per-1k-tokens USD` to get a dollar figure at your provider's list price.
- **Zero dependencies.** Python standard library only. Installs in seconds.

## Run it anywhere

```bash
pip install git+https://github.com/mdayan8/carrot

# review the changes in your working tree, locally, before you push
git diff main | carrot review --stdin

# machine-readable output
git diff main | carrot review --stdin --format json
git diff main | carrot review --stdin --format sarif > carrot.sarif

# set up the GitHub workflow for you
carrot init --provider gemini

# a real PR, without posting anything
GITHUB_TOKEN=ghp_... ANTHROPIC_API_KEY=sk-... carrot review --pr owner/repo#42 --dry-run

# gate a CI job on severity
carrot review --fail-on major
```

### Other providers

```yaml
# Gemini
- uses: mdayan8/carrot@v0.3.0
  with:
    provider: gemini
    model: gemini-3.5-flash-lite
    api-key: ${{ secrets.GEMINI_API_KEY }}
    api-key-env: GEMINI_API_KEY
```

Local, nothing leaves your machine:

```bash
CARROT_PROVIDER=ollama CARROT_MODEL=qwen2.5-coder git diff | carrot review --stdin
```

Any OpenAI-compatible gateway: set `provider: openai-compatible`, `base_url`, and `api_key_env`.

## Configure

Drop a `.carrot.json` in your repo. Every key is optional and can also be set as `CARROT_<KEY>`.

```json
{
  "provider": "anthropic",
  "model": "claude-sonnet-4-5",
  "severity_threshold": "minor",
  "max_comments": 20,
  "max_files": 30,
  "max_patch_lines_per_file": 400,
  "ignore_paths": ["*.lock", "dist/*", "migrations/*"],
  "tone": "direct and helpful, like a senior engineer on the team",
  "extra_instructions": "This is a Django codebase. Flag N+1 queries.",
  "suggestions": true
}
```

Put `[skip carrot]` in a PR title or description to skip a review.

## What leaves your machine

The added and surrounding lines of a pull request go to the model provider you configured, using your key. That is all. Use a local model and nothing leaves. Carrot has no server, no telemetry, and no account. See [SECURITY.md](SECURITY.md).

## Roadmap

- GitLab and Bitbucket support
- Reviewing with whole-file context, not just the diff
- A hosted version for teams that want dashboards and zero setup. The self-hosted reviewer stays free.

Want one of these? Grab the matching [good first issue](https://github.com/mdayan8/carrot/labels/good%20first%20issue) or start a [discussion](https://github.com/mdayan8/carrot/discussions).

## Contributing

Reviews here are fast. Small PRs with tests get merged quickly, whether a human or a coding agent wrote them. Read [CONTRIBUTING.md](CONTRIBUTING.md), pick an issue, and open a PR.

## License

AGPL-3.0. Free to run and modify. If you offer Carrot as a hosted service, you share your changes. Nobody gets to close this up and charge you $72 a seat for it.
