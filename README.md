# 🥕 Carrot

**AI code review that costs nothing. Bring your own key. Self-hosted. No per-seat pricing, ever.**

CodeRabbit charges **$24–72 per developer per month** and won't let you self-host below Enterprise. Claude Code Review bills **$15–25 per single review**.

Carrot reviews your pull requests with *your* Anthropic or OpenAI key, inside *your* GitHub Actions runners. Your code never touches a third-party review server. There is no seat count, because there is no one to charge you per seat.

```yaml
# .github/workflows/carrot.yml — that's the whole setup
name: carrot
on: [pull_request]
permissions:
  pull-requests: write
jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: mdayan8/carrot@v1
        with:
          anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
```

Every PR gets inline, severity-ranked comments plus a summary:

> ## 🥕 Carrot review
> Found **1 blocker**, 2 major across 3 file(s).
> **Blockers:** `app.py:11` Unhandled None when the queue is empty

## Why not just pay for CodeRabbit?

| | CodeRabbit | Claude Code Review | 🥕 Carrot |
|---|---|---|---|
| Price | $24–72/**dev**/month | $15–25/**review** | your API key, ~cents per PR |
| Self-hosted | Enterprise only | no | **only** self-hosted |
| Bring your own key | no | no | yes |
| Your code leaves your infra | yes | yes | no |
| License | closed | closed | AGPL-3.0 |

*(Competitor prices as listed on their public pricing pages, November 2026.)*

## What it does

- Reviews only the changed lines, ranks findings **blocker / major / minor / nit**
- Inline review comments on the exact lines, plus one summary comment
- Works with Anthropic or OpenAI keys (your key, your bill, your model choice)
- Configure it with a `.carrot.json` in your repo: model, severity threshold, comment cap, ignored paths, review tone
- Zero dependencies: pure Python standard library, installs in seconds

## Configure

```json
// .carrot.json
{
  "model": "claude-sonnet-4-5",
  "severity_threshold": "minor",
  "max_comments": 20,
  "ignore_paths": ["*.lock", "dist/*"],
  "extra_instructions": "This is a Django codebase; flag N+1 queries."
}
```

Or run it on any PR from your terminal:

```bash
pip install carrot-review
GITHUB_TOKEN=ghp_... ANTHROPIC_API_KEY=sk-... carrot review --pr owner/repo#42
```

## The deal

Carrot is free and open source (AGPL-3.0). A hosted version is coming for teams that want dashboards and zero setup, but the reviewer you're looking at will always be free to run yourself. If a hosted dashboard ever costs money, running it yourself will still cost nothing.

## Contributing

Issues labeled [`good first issue`](https://github.com/mdayan8/carrot/labels/good%20first%20issue) are designed to be finished in one sitting, by a human or by your coding agent. See [CONTRIBUTING.md](CONTRIBUTING.md). AI-assisted PRs are welcome here — just say so in the PR description.

## License

AGPL-3.0. Free to run, free to modify, and if you offer Carrot as a service you must share your modifications. That's the whole trick: nobody gets to close this up and charge you $72/seat for it.
