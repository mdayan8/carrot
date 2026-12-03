import unittest

from carrot.config import Config, DEFAULTS
from carrot.diffparse import parse_unified_diff
from carrot.review import (Finding, format_inline, format_summary, parse_findings, run_review,
                           select_findings, should_ignore, should_skip, build_prompt, ReviewResult)

DIFF = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,2 +1,4 @@
 import os
+x = int(input())
+y = 1 / x
 end
diff --git a/yarn.lock b/yarn.lock
--- a/yarn.lock
+++ b/yarn.lock
@@ -1 +1 @@
-a
+b
diff --git a/logo.png b/logo.png
Binary files a/logo.png and b/logo.png differ
"""


def cfg(**over):
    return Config(values={**DEFAULTS, **over})


def finding(**kw):
    base = dict(file="app.py", line=2, severity="major", title="t", comment="c")
    return Finding(**{**base, **kw})


class ParseFindingsTest(unittest.TestCase):
    def test_clean_json_array(self):
        raw = '[{"file":"a.py","line":3,"severity":"major","title":"T","comment":"C"}]'
        self.assertEqual(parse_findings(raw), [Finding("a.py", 3, "major", "T", "C")])

    def test_code_fences_and_prose(self):
        raw = 'Sure!\n```json\n[{"file":"a.py","line":1,"severity":"nit","comment":"c"}]\n```\nDone.'
        self.assertEqual(len(parse_findings(raw)), 1)

    def test_wrapper_object(self):
        raw = '{"findings":[{"file":"a.py","line":1,"severity":"minor","comment":"c"}]}'
        self.assertEqual(len(parse_findings(raw)), 1)

    def test_truncated_output_keeps_complete_objects(self):
        raw = ('[{"file":"a.py","line":1,"severity":"major","comment":"one"},'
               '{"file":"a.py","line":2,"severity":"major","comm')
        self.assertEqual([f.line for f in parse_findings(raw)], [1])

    def test_garbage_and_empty(self):
        for raw in ("", "[]", "no json here", "{", "null", None):
            self.assertEqual(parse_findings(raw), [])

    def test_coerces_line_and_severity(self):
        raw = ('[{"file":"b/a.py","line":"7","severity":"CRITICAL","comment":"c"},'
               '{"file":"a.py","line":8.0,"severity":"weird","comment":"c"}]')
        got = parse_findings(raw)
        self.assertEqual([(f.file, f.line, f.severity) for f in got],
                         [("a.py", 7, "blocker"), ("a.py", 8, "minor")])

    def test_rejects_bad_lines_and_missing_fields(self):
        raw = ('[{"file":"a","line":0,"comment":"c"},{"file":"a","line":-3,"comment":"c"},'
               '{"file":"a","line":true,"comment":"c"},{"file":"a","line":"x","comment":"c"},'
               '{"file":"","line":1,"comment":"c"},{"file":"a","line":1,"comment":"  "},'
               '{"line":1,"comment":"c"}]')
        self.assertEqual(parse_findings(raw), [])

    def test_dedupe_keeps_highest_severity(self):
        raw = ('[{"file":"a","line":1,"severity":"nit","title":"Same","comment":"c"},'
               '{"file":"a","line":1,"severity":"blocker","title":"same","comment":"c"}]')
        got = parse_findings(raw)
        self.assertEqual([f.severity for f in got], ["blocker"])

    def test_braces_inside_strings_do_not_break_parsing(self):
        raw = '[{"file":"a","line":1,"severity":"minor","comment":"use {} not [] here }"}]'
        self.assertEqual(len(parse_findings(raw)), 1)

    def test_comment_length_is_capped(self):
        raw = '[{"file":"a","line":1,"comment":"%s"}]' % ("x" * 5000)
        self.assertEqual(len(parse_findings(raw)[0].comment), 2000)


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.files = parse_unified_diff(DIFF)[:1]

    def test_drops_context_unknown_file_and_out_of_range(self):
        fs = [finding(line=1), finding(line=2), finding(file="nope.py"), finding(line=99)]
        kept, total, dropped = select_findings(fs, self.files, cfg())
        self.assertEqual([f.line for f in kept], [2])
        self.assertEqual((total, dropped), (1, 3))

    def test_threshold_and_ranking_and_cap(self):
        fs = [finding(line=2, severity="minor", title="a"), finding(line=3, severity="blocker", title="b"),
              finding(line=3, severity="nit", title="c")]
        kept, total, _ = select_findings(fs, self.files, cfg(severity_threshold="minor"))
        self.assertEqual([f.severity for f in kept], ["blocker", "minor"])
        kept, total, _ = select_findings(fs, self.files, cfg(max_comments=1))
        self.assertEqual((len(kept), total), (1, 2))

    def test_nit_threshold_includes_everything(self):
        fs = [finding(severity="nit")]
        self.assertEqual(len(select_findings(fs, self.files, cfg(severity_threshold="nit"))[0]), 1)


class FileSelectionTest(unittest.TestCase):
    def test_ignore_patterns(self):
        pats = DEFAULTS["ignore_paths"]
        for path in ("yarn.lock", "a/b/c.min.js", "dist/x.js", "pkg/node_modules/a/b.js",
                     "package-lock.json", "web/package-lock.json"):
            self.assertTrue(should_ignore(path, pats), path)
        self.assertFalse(should_ignore("src/app.py", pats))

    def test_run_review_skips_lock_and_binary(self):
        seen = {}
        def fake(c, prompt):
            seen["prompt"] = prompt
            return '[{"file":"app.py","line":3,"severity":"major","title":"Div by zero","comment":"x may be 0"}]'
        res = run_review(DIFF, cfg(), complete=fake)
        self.assertEqual(res.files_reviewed, 1)
        self.assertNotIn("yarn.lock", seen["prompt"])
        self.assertNotIn("logo.png", seen["prompt"])
        self.assertEqual(res.findings[0].line, 3)

    def test_empty_and_unreviewable_diffs_never_call_the_model(self):
        def boom(*a, **k):
            raise AssertionError("model called")
        for diff in ("", DIFF.split("diff --git a/yarn.lock")[0].replace("+x", "-x").replace("+y", "-y")):
            res = run_review(diff, cfg(), complete=boom)
            self.assertEqual(res.files_reviewed, 0)
        res = run_review("diff --git a/d b/d\ndeleted file mode 100644\n--- a/d\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n",
                         cfg(), complete=boom)
        self.assertEqual(res.files_reviewed, 0)

    def test_max_files_reports_skipped(self):
        diff = "".join(f"diff --git a/f{i}.py b/f{i}.py\n--- a/f{i}.py\n+++ b/f{i}.py\n@@ -1 +1 @@\n-a\n+b\n"
                       for i in range(5))
        res = run_review(diff, cfg(max_files=2), complete=lambda c, p: "[]")
        self.assertEqual((res.files_reviewed, res.files_skipped), (2, 3))
        self.assertIn("3 file(s) skipped", format_summary(res))

    def test_prompt_budget_truncates_huge_files(self):
        big = "diff --git a/big.py b/big.py\n--- a/big.py\n+++ b/big.py\n@@ -0,0 +1,2000 @@\n" + \
              "".join(f"+line {i}\n" for i in range(2000))
        files = parse_unified_diff(big)
        prompt, truncated = build_prompt(files, cfg(max_patch_lines_per_file=100))
        self.assertEqual(truncated, 1)
        self.assertIn("diff truncated", prompt)
        self.assertLess(prompt.count("\n"), 120)
        prompt, truncated = build_prompt(parse_unified_diff(big), cfg(max_prompt_chars=2000, max_patch_lines_per_file=5000))
        self.assertLessEqual(len(prompt), 2200)
        self.assertEqual(truncated, 1)

    def test_prompt_wraps_diff_as_untrusted_data(self):
        prompt, _ = build_prompt(parse_unified_diff(DIFF)[:1], cfg())
        self.assertIn("<diff>", prompt)
        self.assertIn("</diff>", prompt)


class RenderingTest(unittest.TestCase):
    def test_inline_has_fingerprint_and_one_line_suggestion_only(self):
        f = finding(suggestion="y = 1 / max(x, 1)")
        body = format_inline(f)
        self.assertIn("```suggestion\ny = 1 / max(x, 1)\n```", body)
        self.assertIn(f"<!-- carrot:{f.fingerprint} -->", body)
        self.assertNotIn("```suggestion", format_inline(finding(suggestion="a\nb")))
        self.assertNotIn("```suggestion", format_inline(f, allow_suggestion=False))

    def test_fingerprint_is_stable_and_distinguishes_lines(self):
        self.assertEqual(finding().fingerprint, finding().fingerprint)
        self.assertNotEqual(finding(line=2).fingerprint, finding(line=3).fingerprint)

    def test_summary_variants(self):
        clean = format_summary(ReviewResult(files_reviewed=1, model="m"))
        self.assertIn("No issues found", clean)
        nothing = format_summary(ReviewResult(model="m"))
        self.assertIn("Nothing to review", nothing)
        res = ReviewResult(findings=[finding(severity="blocker", title="Boom")], total_found=4,
                           files_reviewed=2, model="m", files_truncated=1)
        text = format_summary(res)
        self.assertIn("**1 blocker**", text)
        self.assertIn("`app.py:2` Boom", text)
        self.assertIn("top 1 of 4", text)
        self.assertIn("partly reviewed", text)

    def test_skip_phrase(self):
        self.assertTrue(should_skip("WIP [Skip Carrot]", ""))
        self.assertTrue(should_skip("x", "please [skip carrot]"))
        self.assertFalse(should_skip("x", None))


if __name__ == "__main__":
    unittest.main()
