import unittest

from carrot.diffparse import parse_unified_diff
from carrot.config import load_config
from carrot.review import filter_findings, parse_findings, should_ignore, format_summary

SAMPLE_DIFF = """diff --git a/app.py b/app.py
index 111..222 100644
--- a/app.py
+++ b/app.py
@@ -10,6 +10,8 @@ def handler():
 context line
+added = risky_call()
+more = added + 1
-removed = old_stuff()
 context again
+final = more
diff --git a/package.lock b/package.lock
index 333..444 100644
--- a/package.lock
+++ b/package.lock
@@ -1,2 +1,2 @@
-a
+b
"""


class DiffParseTest(unittest.TestCase):
    def test_files_and_lines(self):
        files = parse_unified_diff(SAMPLE_DIFF)
        self.assertEqual([f.path for f in files], ["app.py", "package.lock"])
        app = files[0]
        # added lines carry new-file line numbers 11, 12 and 14
        self.assertEqual(app.changed_lines(), {11, 12, 14})
        self.assertEqual(app.added_lines, 3)


class ConfigTest(unittest.TestCase):
    def test_defaults_and_env_override(self):
        cfg = load_config(repo_root="/nonexistent",
                          environ={"CARROT_SEVERITY_THRESHOLD": "major",
                                   "CARROT_MAX_COMMENTS": "5"})
        self.assertEqual(cfg.model, "claude-sonnet-4-5")
        self.assertEqual(cfg.severity_threshold, "major")
        self.assertEqual(cfg.max_comments, 5)
        self.assertTrue(cfg.severity_allowed("blocker"))
        self.assertTrue(cfg.severity_allowed("major"))
        self.assertFalse(cfg.severity_allowed("minor"))
        self.assertFalse(cfg.severity_allowed("nit"))


class FindingsTest(unittest.TestCase):
    def setUp(self):
        self.files = parse_unified_diff(SAMPLE_DIFF)[:1]
        self.cfg = load_config(repo_root="/nonexistent", environ={})

    def test_parse_findings_extracts_json(self):
        raw = 'Here you go:\n[{"file": "app.py", "line": 11, "severity": "major", "title": "t", "comment": "c"}]'
        out = parse_findings(raw)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["line"], 11)

    def test_filter_drops_non_diff_lines_and_nits_below_threshold(self):
        findings = [
            {"file": "app.py", "line": 11, "severity": "major", "title": "ok", "comment": "c"},
            {"file": "app.py", "line": 99, "severity": "major", "title": "off-diff", "comment": "c"},
            {"file": "app.py", "line": 12, "severity": "nit", "title": "nit", "comment": "c"},
            {"file": "ghost.py", "line": 1, "severity": "blocker", "title": "ghost", "comment": "c"},
        ]
        cfg = load_config(repo_root="/nonexistent",
                          environ={"CARROT_SEVERITY_THRESHOLD": "major"})
        kept = filter_findings(findings, self.files, cfg)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["title"], "ok")

    def test_cap_and_order(self):
        findings = [
            {"file": "app.py", "line": 12, "severity": "minor", "title": "m", "comment": "c"},
            {"file": "app.py", "line": 11, "severity": "blocker", "title": "b", "comment": "c"},
            {"file": "app.py", "line": 14, "severity": "major", "title": "j", "comment": "c"},
        ]
        cfg = load_config(repo_root="/nonexistent", environ={"CARROT_MAX_COMMENTS": "2"})
        kept = filter_findings(findings, self.files, cfg)
        self.assertEqual([k["severity"] for k in kept], ["blocker", "major"])

    def test_ignore_paths(self):
        self.assertTrue(should_ignore("package.lock", ["*.lock"]))
        self.assertFalse(should_ignore("app.py", ["*.lock"]))

    def test_summary_mentions_blockers(self):
        findings = [{"file": "app.py", "line": 11, "severity": "blocker",
                     "title": "Boom", "comment": "c"}]
        md = format_summary(findings, 1, 1, "claude-sonnet-4-5")
        self.assertIn("Blockers", md)
        self.assertIn("app.py:11", md)


if __name__ == "__main__":
    unittest.main()
