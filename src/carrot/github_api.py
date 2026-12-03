"""GitHub REST wrapper: PR diffs, review comments, and an updatable summary comment."""
from __future__ import annotations

import json
import os
from typing import Callable

from .http import ApiError, request, request_raw

API = "https://api.github.com"
MAX_PAGES = 10


class GitHub:
    def __init__(self, token: str, http: Callable = request, http_raw: Callable = request_raw,
                 api: str = API):
        self.api = api.rstrip("/")
        self._http, self._raw = http, http_raw
        self.headers = {"Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}

    def _paged(self, path: str) -> list[dict]:
        out: list[dict] = []
        for page in range(1, MAX_PAGES + 1):
            sep = "&" if "?" in path else "?"
            batch = self._http("GET", f"{self.api}{path}{sep}per_page=100&page={page}", self.headers)
            out.extend(batch)
            if len(batch) < 100:
                break
        return out

    def get_pr(self, owner: str, repo: str, number: int) -> dict:
        return self._http("GET", f"{self.api}/repos/{owner}/{repo}/pulls/{number}", self.headers)

    def get_pr_diff(self, owner: str, repo: str, number: int) -> str:
        """The full diff, or, when GitHub refuses to render a huge one, a diff rebuilt per file."""
        url = f"{self.api}/repos/{owner}/{repo}/pulls/{number}"
        try:
            body, _ = self._raw("GET", url, {**self.headers, "Accept": "application/vnd.github.diff"})
            return body
        except ApiError as e:
            if e.status not in (406, 422):
                raise
        chunks = []
        for item in self._paged(f"/repos/{owner}/{repo}/pulls/{number}/files"):
            patch = item.get("patch")
            if not patch:
                continue  # binary, or too large for GitHub to include
            name = item["filename"]
            chunks.append(f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n{patch}")
        return "\n".join(chunks) + "\n"

    def create_review(self, owner: str, repo: str, number: int, commit_id: str,
                      body: str, comments: list[dict]) -> dict:
        payload = {"commit_id": commit_id, "body": body, "event": "COMMENT",
                   "comments": [{"path": c["path"], "line": c["line"], "side": "RIGHT",
                                 "body": c["body"]} for c in comments]}
        return self._http("POST", f"{self.api}/repos/{owner}/{repo}/pulls/{number}/reviews",
                          self.headers, payload)

    def list_review_comments(self, owner: str, repo: str, number: int) -> list[dict]:
        return self._paged(f"/repos/{owner}/{repo}/pulls/{number}/comments")

    def list_issue_comments(self, owner: str, repo: str, number: int) -> list[dict]:
        return self._paged(f"/repos/{owner}/{repo}/issues/{number}/comments")

    def upsert_summary(self, owner: str, repo: str, number: int, marker: str, body: str) -> None:
        """Edit Carrot's earlier summary comment in place, or post the first one."""
        for comment in self.list_issue_comments(owner, repo, number):
            if marker in (comment.get("body") or ""):
                self._http("PATCH", f"{self.api}/repos/{owner}/{repo}/issues/comments/{comment['id']}",
                           self.headers, {"body": body})
                return
        self._http("POST", f"{self.api}/repos/{owner}/{repo}/issues/{number}/comments",
                   self.headers, {"body": body})


def action_context(environ: dict | None = None) -> dict:
    """Resolve owner, repo, PR number and token from the GitHub Actions environment."""
    env = environ if environ is not None else os.environ
    token = env.get("GITHUB_TOKEN") or env.get("CARROT_GITHUB_TOKEN", "")
    owner, _, repo = env.get("GITHUB_REPOSITORY", "").partition("/")
    number = 0
    event_path = env.get("GITHUB_EVENT_PATH", "")
    if event_path and os.path.exists(event_path):
        try:
            with open(event_path, "r", encoding="utf-8") as fh:
                event = json.load(fh)
            number = (event.get("pull_request") or {}).get("number") or event.get("number") or 0
        except (OSError, json.JSONDecodeError):
            number = 0
    return {"token": token, "owner": owner, "repo": repo, "number": int(number)}
