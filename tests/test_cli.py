import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from carrot import cli
from carrot.http import ApiError
from carrot.review import Finding
from carrot.sarif import to_sarif

DIFF = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1,2 @@\n a\n+b = 1 / 0\n"
FINDING_JSON = '[{"file":"app.py","line":2,"severity":"blocker","title":"Zero division","comment":"always raises"}]'


def run_cli(argv, stdin="", env=None, complete=FINDING_JSON):
    out, err = io.StringIO(), io.StringIO()
    env = {"ANTHROPIC_API_KEY": "k", **(env or {})}
    with mock.patch.dict(os.environ, env, clear=True), mock.patch("sys.stdin", io.StringIO(stdin)), \
            mock.patch("carrot.llm.complete", return_value=complete), redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class LocalModeTest(unittest.TestCase):
    def test_stdin_text_json_and_sarif(self):
        code, out, _ = run_cli(["review", "--stdin"], DIFF)
        self.assertEqual(code, 0)
        self.assertIn("app.py:2 [blocker] Zero division", out)
        code, out, _ = run_cli(["review", "--stdin", "--format", "json"], DIFF)
        self.assertEqual(json.loads(out)[0]["line"], 2)
        code, out, _ = run_cli(["review", "--stdin", "--format", "sarif"], DIFF)
        sarif = json.loads(out)
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["region"]["startLine"], 2)

    def test_diff_file_and_fail_on(self):
        path = os.path.join(tempfile.mkdtemp(), "p.diff")
        open(path, "w").write(DIFF)
        self.assertEqual(run_cli(["review", "--diff-file", path, "--fail-on", "blocker"])[0], 1)
        self.assertEqual(run_cli(["review", "--diff-file", path, "--fail-on", "blocker"], complete="[]")[0], 0)
        minor = FINDING_JSON.replace("blocker", "minor")
        self.assertEqual(run_cli(["review", "--diff-file", path, "--fail-on", "major"], complete=minor)[0], 0)

    def test_empty_stdin_is_a_clean_pass(self):
        code, out, _ = run_cli(["review", "--stdin"], "")
        self.assertEqual((code, out.strip()), (0, "no findings"))

    def test_config_and_provider_errors_exit_2_with_message(self):
        code, _, err = run_cli(["review", "--stdin"], DIFF, env={"CARROT_SEVERITY_THRESHOLD": "huge"})
        self.assertEqual(code, 2)
        self.assertIn("severity_threshold", err)

    def test_missing_pr_context_exits_2(self):
        code, _, err = run_cli(["review"], env={})
        self.assertEqual(code, 2)
        self.assertIn("--stdin", err)


class FakeGitHub:
    def __init__(self, existing=None, fail_review=None, title="Add b"):
        self.existing, self.fail_review, self.title = existing or [], fail_review, title
        self.reviews, self.summaries = [], []

    def get_pr(self, *a):
        return {"title": self.title, "body": "", "head": {"sha": "abc"}}

    def get_pr_diff(self, *a):
        return DIFF

    def list_review_comments(self, *a):
        return self.existing

    def create_review(self, owner, repo, number, sha, body, comments):
        if self.fail_review:
            raise self.fail_review
        self.reviews.append(comments)

    def upsert_summary(self, owner, repo, number, marker, body):
        self.summaries.append(body)


def run_pr(fake, **kw):
    with mock.patch("carrot.cli.GitHub", return_value=fake):
        return run_cli(["review", "--pr", "o/r#5", "--token", "t"], **kw)


class PullRequestModeTest(unittest.TestCase):
    def test_posts_inline_comment_and_summary(self):
        fake = FakeGitHub()
        code, _, _ = run_pr(fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.reviews[0][0]["line"], 2)
        self.assertIn("carrot:summary", fake.summaries[0])

    def test_rerun_does_not_duplicate_inline_comments(self):
        f = Finding("app.py", 2, "blocker", "Zero division", "always raises")
        fake = FakeGitHub(existing=[{"body": f"old <!-- carrot:{f.fingerprint} -->"}])
        run_pr(fake)
        self.assertEqual(fake.reviews, [])
        self.assertEqual(len(fake.summaries), 1)

    def test_422_falls_back_to_one_summary_comment_listing_findings(self):
        fake = FakeGitHub(fail_review=ApiError(422, "bad line"))
        code, _, _ = run_pr(fake)
        self.assertEqual(code, 0)
        self.assertIn("`app.py:2` **blocker**", fake.summaries[0])

    def test_fork_pr_403_prints_findings_instead_of_failing(self):
        fake = FakeGitHub(fail_review=ApiError(403, "Resource not accessible by integration"))
        step = os.path.join(tempfile.mkdtemp(), "summary.md")
        code, out, err = run_pr(fake, env={"GITHUB_STEP_SUMMARY": step})
        self.assertEqual(code, 0)
        self.assertIn("Zero division", out)
        self.assertIn("Zero division", open(step).read())
        self.assertEqual(fake.summaries, [])

    def test_skip_phrase_in_title_skips_review(self):
        fake = FakeGitHub(title="wip [skip carrot]")
        code, _, err = run_pr(fake)
        self.assertEqual(code, 0)
        self.assertIn("skipped", err)
        self.assertEqual(fake.reviews, [])

    def test_dry_run_posts_nothing(self):
        fake = FakeGitHub()
        with mock.patch("carrot.cli.GitHub", return_value=fake):
            code, out, _ = run_cli(["review", "--pr", "o/r#5", "--token", "t", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("Zero division", out)
        self.assertEqual((fake.reviews, fake.summaries), ([], []))

    def test_api_error_during_fetch_exits_3(self):
        fake = FakeGitHub()
        fake.get_pr = mock.Mock(side_effect=ApiError(404, "not found"))
        self.assertEqual(run_pr(fake)[0], 3)


class SarifTest(unittest.TestCase):
    def test_levels_and_empty(self):
        self.assertEqual(to_sarif([])["runs"][0]["results"], [])
        f = [Finding("a", 1, "nit", "t", "c"), Finding("a", 2, "major", "t", "c")]
        levels = [r["level"] for r in to_sarif(f)["runs"][0]["results"]]
        self.assertEqual(levels, ["note", "error"])


if __name__ == "__main__":
    unittest.main()
