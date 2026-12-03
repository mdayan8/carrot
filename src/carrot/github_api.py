"""GitHub REST API wrapper: PR diffs, review comments, summary comments."""
from __future__ import annotations

import json
import os

from .http import ApiError, request

API = "https://api.github.com"


class GitHub:
    def __init__(self, token: str):
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def get_pr(self, owner: str, repo: str, number: int) -> dict:
        return request("GET", f"{API}/repos/{owner}/{repo}/pulls/{number}", self.headers)

    def get_pr_diff(self, owner: str, repo: str, number: int) -> str:
        headers = dict(self.headers)
        headers["Accept"] = "application/vnd.github.diff"
        import urllib.request, urllib.error
        req = urllib.request.Request(f"{API}/repos/{owner}/{repo}/pulls/{number}")
        for k, v in headers.items():
            req.add_header(k, v)
        req.add_header("User-Agent", "carrot-review")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            raise ApiError(e.code, e.read().decode("utf-8", errors="replace")) from e

    def create_review(self, owner: str, repo: str, number: int, commit_id: str,
                      body: str, comments: list[dict]) -> dict:
        """comments: [{path, line, body}] posted as RIGHT-side inline review comments."""
        payload = {
            "commit_id": commit_id,
            "body": body,
            "event": "COMMENT",
            "comments": [
                {"path": c["path"], "line": c["line"], "side": "RIGHT", "body": c["body"]}
                for c in comments
            ],
        }
        return request("POST", f"{API}/repos/{owner}/{repo}/pulls/{number}/reviews",
                       self.headers, payload)

    def create_issue_comment(self, owner: str, repo: str, number: int, body: str) -> dict:
        return request("POST", f"{API}/repos/{owner}/{repo}/issues/{number}/comments",
                       self.headers, {"body": body})


def action_context(environ: dict | None = None) -> dict:
    """Resolve owner/repo/pr/token from GitHub Actions environment."""
    env = environ if environ is not None else os.environ
    token = env.get("GITHUB_TOKEN") or env.get("CARROT_GITHUB_TOKEN", "")
    repo_full = env.get("GITHUB_REPOSITORY", "")
    owner, _, repo = repo_full.partition("/")
    number = 0
    event_path = env.get("GITHUB_EVENT_PATH", "")
    if event_path and os.path.exists(event_path):
        with open(event_path, "r", encoding="utf-8") as fh:
            event = json.load(fh)
        number = (event.get("pull_request") or {}).get("number") or event.get("number") or 0
    return {"token": token, "owner": owner, "repo": repo, "number": int(number)}
