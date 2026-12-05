import contextlib
import io
import os
import re
import tempfile
import unittest

from carrot import cli
from carrot.config import load_config
from carrot.init_cmd import render_workflow, run_init
from carrot.redact import redact_text
from carrot.review import run_review

DIFF = ('diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1,3 @@\n a\n'
        '+AWS = "AKIAABCDEFGHIJKLMNOP"\n+x = 1\n')


class RedactTest(unittest.TestCase):
    def test_known_shapes(self):
        for secret in ("AKIAABCDEFGHIJKLMNOP", "ghp_" + "a" * 36, "sk-ant-" + "b" * 30,
                       "AIza" + "c" * 35, "xoxb-1234567890-abcdef"):
            out, n = redact_text(f"key = {secret}")
            self.assertEqual(n, 1, secret)
            self.assertNotIn(secret, out)

    def test_assignment_and_line_count_preserved(self):
        text = 'a = 1\npassword = "hunter2hunter2"\nb = 2'
        out, n = redact_text(text)
        self.assertEqual(n, 1)
        self.assertEqual(out.count("\n"), text.count("\n"))
        self.assertIn('password = "[REDACTED]"', out)

    def test_normal_code_untouched(self):
        text = 'token_count = len(items)\nname = "carrot"\n'
        self.assertEqual(redact_text(text), (text, 0))

    def test_prompt_is_redacted_and_estimate_sends_nothing(self):
        cfg = load_config(tempfile.mkdtemp(), environ={})
        seen = {}
        res = run_review(DIFF, cfg, complete=lambda c, p: seen.setdefault("p", p) and "[]")
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", seen["p"])
        self.assertEqual(res.secrets_redacted, 1)
        calls = []
        res = run_review(DIFF, cfg, complete=lambda c, p: calls.append(p) or "[]", estimate_only=True)
        self.assertEqual(calls, [])
        self.assertGreater(res.prompt_chars, 0)

    def test_redaction_can_be_disabled(self):
        cfg = load_config(tempfile.mkdtemp(), environ={"CARROT_REDACT_SECRETS": "false"})
        seen = {}
        run_review(DIFF, cfg, complete=lambda c, p: seen.setdefault("p", p) and "[]")
        self.assertIn("AKIAABCDEFGHIJKLMNOP", seen["p"])


class EstimatePriceTest(unittest.TestCase):
    def run_estimate(self, extra):
        root = tempfile.mkdtemp()
        diff_path = os.path.join(root, "d.diff")
        with open(diff_path, "w") as f:
            f.write(DIFF)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["review", "--diff-file", diff_path, "--repo-root", root,
                             "--estimate"] + extra)
        return code, buf.getvalue()

    def test_price_per_1k_tokens_prints_cost(self):
        code, out = self.run_estimate(["--price-per-1k-tokens", "3"])
        self.assertEqual(code, 0)
        self.assertIn("nothing was sent.", out)
        tokens = int(re.search(r"approx input tokens: (\d+)", out).group(1))
        self.assertGreater(tokens, 0)
        self.assertIn(f"approx input cost at $3 per 1K input tokens: ${tokens / 1000 * 3:.4f}", out)

    def test_without_price_suggests_flag(self):
        code, out = self.run_estimate([])
        self.assertEqual(code, 0)
        self.assertIn("--price-per-1k-tokens", out)
        self.assertNotIn("approx input cost", out)


class InitTest(unittest.TestCase):
    def test_writes_workflow_and_refuses_overwrite(self):
        root = tempfile.mkdtemp()
        code, _ = run_init(root, "anthropic", "", False)
        self.assertEqual(code, 0)
        text = open(os.path.join(root, ".github/workflows/carrot.yml")).read()
        self.assertIn("anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}", text)
        self.assertEqual(run_init(root, "anthropic", "", False)[0], 1)
        self.assertEqual(run_init(root, "anthropic", "", True)[0], 0)

    def test_other_provider_and_unknown(self):
        self.assertIn("api-key-env: GEMINI_API_KEY", render_workflow("gemini"))
        self.assertEqual(run_init(tempfile.mkdtemp(), "nope", "", False)[0], 2)
