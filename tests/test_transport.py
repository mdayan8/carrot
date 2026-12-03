import io
import json
import unittest
import urllib.error

from carrot import llm
from carrot.config import Config, DEFAULTS
from carrot.github_api import GitHub, action_context
from carrot.http import ApiError, request, request_raw


class FakeResponse:
    def __init__(self, body, headers=None):
        self.body, self.headers = body.encode(), headers or {}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body="", headers=None):
    return urllib.error.HTTPError("http://x", code, "err", headers or {}, io.BytesIO(body.encode()))


class Opener:
    """Replays a scripted list of responses or exceptions."""
    def __init__(self, *script):
        self.script, self.calls = list(script), []

    def __call__(self, req, timeout=0):
        self.calls.append(req)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def cfg(**over):
    return Config(values={**DEFAULTS, **over})


class RetryTest(unittest.TestCase):
    def test_retries_5xx_then_succeeds_with_backoff(self):
        opener, sleeps = Opener(http_error(503), http_error(502), FakeResponse('{"ok":1}')), []
        out = request("GET", "http://x", {}, opener=opener, sleep=sleeps.append)
        self.assertEqual(out, {"ok": 1})
        self.assertEqual(sleeps, [1, 2])

    def test_honors_retry_after_but_caps_it(self):
        opener, sleeps = Opener(http_error(429, headers={"Retry-After": "7"}),
                                http_error(429, headers={"Retry-After": "9999"}), FakeResponse("{}")), []
        request("GET", "http://x", {}, opener=opener, sleep=sleeps.append)
        self.assertEqual(sleeps, [7.0, 60])

    def test_gives_up_after_retries(self):
        opener = Opener(*[http_error(500, "boom")] * 4)
        with self.assertRaises(ApiError) as ctx:
            request("GET", "http://x", {}, opener=opener, sleep=lambda s: None)
        self.assertEqual(ctx.exception.status, 500)
        self.assertEqual(len(opener.calls), 4)

    def test_client_errors_are_not_retried(self):
        opener = Opener(http_error(401, "nope"))
        with self.assertRaises(ApiError):
            request("GET", "http://x", {}, opener=opener, sleep=lambda s: None)
        self.assertEqual(len(opener.calls), 1)

    def test_secondary_rate_limit_403_is_retried(self):
        opener = Opener(http_error(403, headers={"Retry-After": "1"}), FakeResponse("{}"))
        request("GET", "http://x", {}, opener=opener, sleep=lambda s: None)
        self.assertEqual(len(opener.calls), 2)

    def test_network_errors_retry_then_become_api_error(self):
        import socket
        opener = Opener(urllib.error.URLError("dns"), socket.timeout("slow"), FakeResponse("{}"))
        self.assertEqual(request("GET", "http://x", {}, opener=opener, sleep=lambda s: None), {})
        opener = Opener(*[urllib.error.URLError("down")] * 4)
        with self.assertRaises(ApiError) as ctx:
            request("GET", "http://x", {}, opener=opener, sleep=lambda s: None)
        self.assertEqual(ctx.exception.status, 0)

    def test_empty_body_returns_empty_dict_and_sends_json(self):
        opener = Opener(FakeResponse("  "))
        self.assertEqual(request("POST", "http://x", {"X-A": "1"}, {"a": 1}, opener=opener), {})
        req = opener.calls[0]
        self.assertEqual(json.loads(req.data), {"a": 1})
        self.assertEqual(req.get_header("X-a"), "1")
        self.assertEqual(req.get_header("Content-type"), "application/json")


class ProviderTest(unittest.TestCase):
    def test_anthropic_request_shape_and_text_blocks(self):
        calls = []
        def http(method, url, headers, payload):
            calls.append((url, headers, payload))
            return {"content": [{"type": "text", "text": "[]"}, {"type": "tool_use"}, {"type": "text", "text": "x"}]}
        out = llm.complete(cfg(), "PROMPT", environ={"ANTHROPIC_API_KEY": "k"}, http=http)
        self.assertEqual(out, "[]x")
        url, headers, payload = calls[0]
        self.assertEqual(url, llm.ANTHROPIC_URL)
        self.assertEqual(headers["x-api-key"], "k")
        self.assertEqual(payload["messages"][0]["content"], "PROMPT")
        self.assertIn("untrusted", payload["system"])

    def test_openai_compatible_presets_and_overrides(self):
        calls = []
        def http(method, url, headers, payload):
            calls.append((url, headers))
            return {"choices": [{"message": {"content": "[]"}}]}
        llm.complete(cfg(provider="gemini", model="g"), "p", environ={"GEMINI_API_KEY": "gk"}, http=http)
        self.assertEqual(calls[-1][0], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
        self.assertEqual(calls[-1][1], {"Authorization": "Bearer gk"})
        llm.complete(cfg(provider="ollama", model="llama3"), "p", environ={}, http=http)
        self.assertEqual(calls[-1], ("http://localhost:11434/v1/chat/completions", {}))
        llm.complete(cfg(provider="openai-compatible", base_url="https://gw.example/v1/", api_key_env="GW_KEY"),
                     "p", environ={"GW_KEY": "z"}, http=http)
        self.assertEqual(calls[-1][0], "https://gw.example/v1/chat/completions")

    def test_configuration_errors(self):
        with self.assertRaises(llm.LLMError):
            llm.complete(cfg(), "p", environ={}, http=None)
        with self.assertRaises(llm.LLMError):
            llm.complete(cfg(provider="nope"), "p", environ={}, http=None)
        with self.assertRaises(llm.LLMError):
            llm.complete(cfg(provider="openai-compatible"), "p", environ={"OPENAI_API_KEY": "k"}, http=None)

    def test_unexpected_response_shapes(self):
        with self.assertRaises(llm.LLMError):
            llm.complete(cfg(provider="openai"), "p", environ={"OPENAI_API_KEY": "k"}, http=lambda *a: {"error": "x"})
        out = llm.complete(cfg(provider="openai"), "p", environ={"OPENAI_API_KEY": "k"},
                           http=lambda *a: {"choices": [{"message": {"content": None}}]})
        self.assertEqual(out, "")
        self.assertEqual(llm.complete(cfg(), "p", environ={"ANTHROPIC_API_KEY": "k"}, http=lambda *a: {}), "")

    def test_extra_instructions_reach_the_system_prompt(self):
        self.assertIn("never use eval", llm.system_prompt(cfg(extra_instructions="never use eval")))


class GitHubTest(unittest.TestCase):
    def test_diff_falls_back_to_per_file_patches_when_too_large(self):
        calls = []
        def raw(method, url, headers, *a, **k):
            calls.append(url)
            raise ApiError(406, "too large", url)
        def http(method, url, headers, payload=None):
            calls.append(url)
            if "page=1" in url:
                return [{"filename": "a.py", "patch": "@@ -1 +1 @@\n-a\n+b"}, {"filename": "img.png"}]
            return []
        gh = GitHub("t", http=http, http_raw=raw)
        diff = gh.get_pr_diff("o", "r", 1)
        self.assertIn("diff --git a/a.py b/a.py", diff)
        self.assertNotIn("img.png", diff)

    def test_other_diff_errors_propagate(self):
        def raw(*a, **k):
            raise ApiError(404, "nf")
        with self.assertRaises(ApiError):
            GitHub("t", http_raw=raw).get_pr_diff("o", "r", 1)

    def test_pagination_stops_on_short_page(self):
        pages = [[{"id": i} for i in range(100)], [{"id": 100}]]
        gh = GitHub("t", http=lambda m, u, h, p=None: pages.pop(0))
        self.assertEqual(len(gh.list_review_comments("o", "r", 1)), 101)

    def test_upsert_updates_existing_marker_comment(self):
        sent = []
        def http(method, url, headers, payload=None):
            sent.append((method, url))
            return [{"id": 9, "body": "x <!-- m --> y"}] if method == "GET" else {}
        GitHub("t", http=http).upsert_summary("o", "r", 3, "<!-- m -->", "new")
        self.assertEqual(sent[-1][0], "PATCH")
        self.assertTrue(sent[-1][1].endswith("/issues/comments/9"))

    def test_upsert_creates_when_absent(self):
        sent = []
        def http(method, url, headers, payload=None):
            sent.append(method)
            return [] if method == "GET" else {}
        GitHub("t", http=http).upsert_summary("o", "r", 3, "<!-- m -->", "new")
        self.assertEqual(sent[-1], "POST")


class ActionContextTest(unittest.TestCase):
    def test_reads_pr_number_from_event_file(self):
        import os, tempfile
        path = os.path.join(tempfile.mkdtemp(), "e.json")
        json.dump({"pull_request": {"number": 42}}, open(path, "w"))
        ctx = action_context({"GITHUB_EVENT_PATH": path, "GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t"})
        self.assertEqual((ctx["owner"], ctx["repo"], ctx["number"], ctx["token"]), ("o", "r", 42, "t"))

    def test_missing_or_corrupt_event_file(self):
        import os, tempfile
        bad = os.path.join(tempfile.mkdtemp(), "e.json")
        open(bad, "w").write("{broken")
        self.assertEqual(action_context({"GITHUB_EVENT_PATH": bad})["number"], 0)
        self.assertEqual(action_context({})["number"], 0)


if __name__ == "__main__":
    unittest.main()
