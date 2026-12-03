"""Minimal stdlib HTTP client with retries, used for the GitHub and LLM APIs."""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from typing import Callable, Optional

RETRY_STATUSES = {408, 429, 500, 502, 503, 504, 529}
MAX_BACKOFF_SECONDS = 60


class ApiError(RuntimeError):
    def __init__(self, status: int, body: str, url: str = ""):
        super().__init__(f"HTTP {status} from {url or 'API'}: {body[:300]}")
        self.status = status
        self.body = body
        self.url = url


def _delay(attempt: int, retry_after: Optional[str]) -> float:
    if retry_after:
        try:
            return min(float(retry_after), MAX_BACKOFF_SECONDS)
        except ValueError:
            pass
    return min(2 ** attempt, MAX_BACKOFF_SECONDS)


def request_raw(method: str, url: str, headers: dict, payload: Optional[dict] = None,
                timeout: int = 120, retries: int = 3,
                opener: Callable = urllib.request.urlopen,
                sleep: Callable[[float], None] = time.sleep) -> tuple[str, dict]:
    """Return (body, response headers). Retries 429/5xx and network errors."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("User-Agent", "carrot-review")
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for key, value in headers.items():
            req.add_header(key, value)
        try:
            with opener(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace"), dict(resp.headers)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            hdrs = dict(e.headers or {})
            retryable = e.code in RETRY_STATUSES or (e.code == 403 and "Retry-After" in hdrs)
            if retryable and attempt < retries:
                sleep(_delay(attempt, hdrs.get("Retry-After")))
                continue
            raise ApiError(e.code, body, url) from e
        except (urllib.error.URLError, socket.timeout, ConnectionError) as e:
            if attempt < retries:
                sleep(_delay(attempt, None))
                continue
            raise ApiError(0, f"network error: {e}", url) from e
    raise AssertionError("unreachable")


def request(method: str, url: str, headers: dict, payload: Optional[dict] = None,
            **kwargs) -> dict | list:
    body, _ = request_raw(method, url, headers, payload, **kwargs)
    return json.loads(body) if body.strip() else {}
