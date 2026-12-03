"""Carrot CLI: review a pull request from a GitHub Action or your terminal."""
from __future__ import annotations

import argparse
import sys

from .config import load_config
from .github_api import GitHub, action_context
from .http import ApiError
from .review import format_inline, run_review

BANNER = "🥕 carrot"


def cmd_review(args: argparse.Namespace) -> int:
    cfg = load_config(args.repo_root)
    ctx = action_context()
    token = args.token or ctx["token"]
    if args.pr:
        owner_repo, _, num = args.pr.partition("#")
        owner, _, repo = owner_repo.partition("/")
        number = int(num)
    else:
        owner, repo, number = ctx["owner"], ctx["repo"], ctx["number"]
    if not (token and owner and repo and number):
        print(f"{BANNER}: need --token and --pr owner/repo#number, "
              f"or a GitHub Actions pull_request environment", file=sys.stderr)
        return 2

    gh = GitHub(token)
    pr = gh.get_pr(owner, repo, number)
    head_sha = pr["head"]["sha"]
    diff_text = gh.get_pr_diff(owner, repo, number)
    print(f"{BANNER}: reviewing {owner}/{repo}#{number} "
          f"({pr.get('title', '').strip()}) with {cfg.provider}/{cfg.model}")

    findings, summary, total = run_review(diff_text, cfg)
    print(f"{BANNER}: {total} finding(s) at or above '{cfg.severity_threshold}'")

    if args.dry_run:
        print(summary)
        for f in findings:
            print(f"  - {f['file']}:{f['line']} [{f['severity']}] {f['title']}")
        return 0

    comments = [{"path": f["file"], "line": f["line"], "body": format_inline(f)}
                for f in findings]
    try:
        if comments:
            gh.create_review(owner, repo, number, head_sha, summary, comments)
        else:
            gh.create_issue_comment(owner, repo, number, summary)
        print(f"{BANNER}: posted review on #{number}")
    except ApiError as e:
        # Inline comments can 422 when a line falls outside the diff hunk;
        # fall back to one summary comment listing everything.
        print(f"{BANNER}: inline review failed ({e.status}), falling back to a summary comment",
              file=sys.stderr)
        appendix = "\n\n".join(f"- `{f['file']}:{f['line']}` **{f['severity']}** "
                               f"{f['title']}: {f['comment']}" for f in findings)
        gh.create_issue_comment(owner, repo, number,
                                summary + ("\n\n" + appendix if appendix else ""))
        print(f"{BANNER}: posted summary comment on #{number}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="carrot",
        description="🥕 Carrot: free, self-hosted AI code review. Your key, your code, your servers.")
    sub = parser.add_subparsers(dest="command", required=True)
    rev = sub.add_parser("review", help="review a pull request")
    rev.add_argument("--pr", help="owner/repo#number (defaults to the Actions event)")
    rev.add_argument("--token", help="GitHub token (defaults to GITHUB_TOKEN)")
    rev.add_argument("--repo-root", default=".", help="where .carrot.json lives")
    rev.add_argument("--dry-run", action="store_true", help="print instead of posting")
    rev.set_defaults(func=cmd_review)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
