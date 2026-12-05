"""Carrot CLI: review a pull request, a diff file, or ``git diff`` piped on stdin."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Optional

from . import __version__
from .config import SEVERITIES, ConfigError, load_config
from .github_api import GitHub, action_context
from .http import ApiError
from .init_cmd import run_init
from .llm import LLMError
from .review import (SUMMARY_MARKER, ReviewResult, format_inline, format_summary,
                     run_review, should_skip)
from .sarif import to_sarif

BANNER = "carrot"


def log(message: str) -> None:
    print(f"{BANNER}: {message}", file=sys.stderr)


def render_text(result: ReviewResult) -> str:
    lines = [f"{f.file}:{f.line} [{f.severity}] {f.title}\n    {f.comment}" for f in result.findings]
    return "\n".join(lines) if lines else "no findings"


def emit_local(result: ReviewResult, fmt: str) -> None:
    if fmt == "json":
        print(json.dumps([f.__dict__ for f in result.findings], indent=2))
    elif fmt == "sarif":
        print(json.dumps(to_sarif(result.findings), indent=2))
    else:
        print(render_text(result))


def write_step_summary(markdown: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")


def post_review(gh: GitHub, owner: str, repo: str, number: int, head_sha: str,
                result: ReviewResult, allow_suggestions: bool) -> None:
    """Post inline comments (skipping ones already posted), then update the summary."""
    summary = format_summary(result)
    posted = {c.get("body", "") for c in gh.list_review_comments(owner, repo, number)}
    fresh = [f for f in result.findings
             if not any(f"<!-- carrot:{f.fingerprint} -->" in body for body in posted)]
    comments = [{"path": f.file, "line": f.line, "body": format_inline(f, allow_suggestions)}
                for f in fresh]
    try:
        if comments:
            gh.create_review(owner, repo, number, head_sha, "", comments)
        gh.upsert_summary(owner, repo, number, SUMMARY_MARKER, summary)
        log(f"posted {len(comments)} new inline comment(s) on #{number}")
        return
    except ApiError as e:
        if e.status == 403:       # fork PRs get a read-only token: show results in the run log instead
            log("token cannot write to this PR (fork?). Findings are in the job summary.")
            write_step_summary(summary + "\n\n" + render_text(result))
            print(render_text(result))
            return
        log(f"inline review failed ({e.status}), falling back to one summary comment")
    appendix = "\n".join(f"- `{f.file}:{f.line}` **{f.severity}** {f.title}: {f.comment}"
                         for f in result.findings)
    gh.upsert_summary(owner, repo, number, SUMMARY_MARKER,
                      summary + ("\n\n" + appendix if appendix else ""))
    log(f"posted summary comment on #{number}")


def cmd_review(args: argparse.Namespace) -> int:
    cfg = load_config(args.repo_root)
    local = args.diff_file is not None or args.stdin
    gh: Optional[GitHub] = None
    owner = repo = ""
    number = 0
    head_sha = ""
    if local:
        diff_text = sys.stdin.read() if args.stdin or args.diff_file == "-" else \
            open(args.diff_file, "r", encoding="utf-8", errors="replace").read()
    else:
        ctx = action_context()
        token = args.token or ctx["token"]
        if args.pr:
            owner_repo, _, num = args.pr.partition("#")
            owner, _, repo = owner_repo.partition("/")
            number = int(num) if num.isdigit() else 0
        else:
            owner, repo, number = ctx["owner"], ctx["repo"], ctx["number"]
        if not (token and owner and repo and number):
            log("need --pr owner/repo#number and a token (or a GitHub Actions pull_request "
                "event). For local use pass --stdin or --diff-file.")
            return 2
        gh = GitHub(token)
        pr = gh.get_pr(owner, repo, number)
        if should_skip(pr.get("title", ""), pr.get("body") or ""):
            log("skipped: PR asks to skip review")
            return 0
        head_sha = pr["head"]["sha"]
        diff_text = gh.get_pr_diff(owner, repo, number)
        log(f"reviewing {owner}/{repo}#{number} with {cfg.provider}/{cfg.model}")

    result = run_review(diff_text, cfg, estimate_only=args.estimate)
    if result.secrets_redacted:
        log(f"redacted {result.secrets_redacted} likely secret(s) from the prompt")
    if args.estimate:
        # rough rule of thumb (about 4 characters per token); real counts depend on the model
        tokens = result.prompt_chars // 4
        print(f"files: {result.files_reviewed}  prompt: {result.prompt_chars} chars  "
              f"approx input tokens: {tokens}  "
              f"provider/model: {cfg.provider}/{cfg.model}")
        if args.price_per_1k_tokens is not None:
            cost = tokens / 1000 * args.price_per_1k_tokens
            print(f"approx input cost at ${args.price_per_1k_tokens:g} per 1K input tokens: ${cost:.4f}")
        else:
            print("pass --price-per-1k-tokens USD to add a cost estimate.")
        print("nothing was sent.")
        return 0
    log(f"{result.total_found} finding(s) at or above '{cfg.severity_threshold}' "
        f"in {result.files_reviewed} file(s)")

    if local or args.dry_run:
        emit_local(result, args.format)
    else:
        post_review(gh, owner, repo, number, head_sha, result, cfg.suggestions)

    if args.fail_on:
        limit = SEVERITIES.index(args.fail_on)
        if any(SEVERITIES.index(f.severity) <= limit for f in result.findings):
            return 1
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    code, messages = run_init(args.root, args.provider, args.model, args.force)
    for m in messages:
        log(m)
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="carrot",
        description="Carrot: free, self-hosted AI code review. Your key, your code, your servers.")
    parser.add_argument("--version", action="version", version=f"carrot {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    rev = sub.add_parser("review", help="review a pull request or a diff")
    rev.add_argument("--pr", help="owner/repo#number (defaults to the Actions event)")
    rev.add_argument("--token", help="GitHub token (defaults to GITHUB_TOKEN)")
    rev.add_argument("--repo-root", default=".", help="directory holding .carrot.json")
    rev.add_argument("--diff-file", help="review a unified diff file instead of a PR ('-' for stdin)")
    rev.add_argument("--stdin", action="store_true", help="read a unified diff from stdin")
    rev.add_argument("--dry-run", action="store_true", help="print findings instead of posting")
    rev.add_argument("--format", choices=["text", "json", "sarif"], default="text",
                     help="output format for --dry-run, --stdin and --diff-file")
    rev.add_argument("--fail-on", choices=SEVERITIES,
                     help="exit 1 if a finding at this severity or worse is shown")
    rev.add_argument("--estimate", action="store_true",
                     help="print prompt size and approximate input tokens, send nothing")
    rev.add_argument("--price-per-1k-tokens", type=float, metavar="USD",
                     help="with --estimate, also print the approximate input cost at this "
                          "price per 1K input tokens")
    rev.set_defaults(func=cmd_review)
    ini = sub.add_parser("init", help="write a GitHub Actions workflow for Carrot")
    ini.add_argument("--provider", default="anthropic", help="anthropic, openai, gemini, groq or openrouter")
    ini.add_argument("--model", default="", help="model name to write into .carrot.json")
    ini.add_argument("--root", default=".", help="repository root")
    ini.add_argument("--force", action="store_true", help="overwrite an existing workflow")
    ini.set_defaults(func=cmd_init)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, LLMError) as e:
        log(f"error: {e}")
        return 2
    except ApiError as e:
        log(f"error: {e}")
        return 3
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
