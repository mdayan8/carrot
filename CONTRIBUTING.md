# Contributing to Carrot

Carrot is built in the open and designed for drive-by contributions, from humans and from coding agents. Reviews are fast: expect a response within a day or two.

## Ground rules

1. **Real fixes, real tests.** Run `python3 -m unittest discover tests` before opening a PR. The suite is stdlib-only; no setup needed.
2. **AI assistance is welcome, disclosure is required.** If an agent wrote part of your PR, say so in the description. That's it.
3. **Small PRs win.** One finding type, one provider, one bug per PR.

## Good first issues

Look for the [`good first issue`](https://github.com/mdayan8/carrot/labels/good%20first%20issue) label. Each one is scoped to be finished in a single sitting and names the file to start in.

## Development setup

```bash
git clone https://github.com/mdayan8/carrot
cd carrot
pip install -e .
python3 -m unittest discover tests
# dry-run a review against any public PR without posting:
GITHUB_TOKEN=... ANTHROPIC_API_KEY=... carrot review --pr owner/repo#123 --dry-run
```

## Project layout

- `src/carrot/diffparse.py` — unified diff parsing and line mapping
- `src/carrot/llm.py` — Anthropic/OpenAI backends (BYOK)
- `src/carrot/review.py` — prompt building, finding filtering, markdown
- `src/carrot/github_api.py` — GitHub REST wrapper
- `action.yml` — the composite GitHub Action

## License

By contributing you agree your work is licensed under AGPL-3.0, same as the project.
