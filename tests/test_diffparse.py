import unittest

from carrot.diffparse import clean_path, parse_unified_diff, render_file_diff


def parse_one(text):
    files = parse_unified_diff(text)
    assert len(files) == 1, files
    return files[0]


class HunkParsingTest(unittest.TestCase):
    def test_line_numbers_across_additions_removals_and_context(self):
        fd = parse_one(
            "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n"
            "@@ -10,4 +10,5 @@ def f():\n ctx\n+added\n-removed\n ctx2\n+tail\n")
        self.assertEqual(fd.path, "app.py")
        self.assertEqual(fd.added_line_numbers(), {11, 13})
        kinds = [(l.kind, l.old, l.new) for l in fd.hunks[0].lines]
        self.assertEqual(kinds, [(" ", 10, 10), ("+", None, 11), ("-", 11, None),
                                 (" ", 12, 12), ("+", None, 13)])

    def test_added_line_that_looks_like_a_file_header(self):
        fd = parse_one("--- a/x\n+++ b/x\n@@ -1 +1,2 @@\n keep\n++ looks like header\n")
        self.assertEqual(fd.added_line_numbers(), {2})
        self.assertEqual(fd.hunks[0].lines[-1].text, "+ looks like header")

    def test_removed_sql_comment_is_not_a_header(self):
        fd = parse_one("--- a/q.sql\n+++ b/q.sql\n@@ -1,2 +1,1 @@\n-- drop me\n keep\n")
        self.assertEqual(fd.hunks[0].lines[0].kind, "-")
        self.assertEqual(fd.added_line_numbers(), set())

    def test_multiple_hunks_and_multiple_files(self):
        text = ("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x\n+y\n"
                "@@ -20 +20,2 @@\n z\n+w\n"
                "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-p\n+q\n")
        files = parse_unified_diff(text)
        self.assertEqual([f.path for f in files], ["a.py", "b.py"])
        self.assertEqual(files[0].added_line_numbers(), {1, 21})

    def test_default_hunk_counts_of_one(self):
        fd = parse_one("--- a/f\n+++ b/f\n@@ -5 +5 @@\n-old\n+new\n")
        self.assertEqual(fd.added_line_numbers(), {5})

    def test_wrong_hunk_counts_do_not_swallow_next_file(self):
        text = ("diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1,50 +1,50 @@\n+one\n"
                "diff --git a/b b/b\n--- a/b\n+++ b/b\n@@ -1 +1 @@\n+two\n")
        files = parse_unified_diff(text)
        self.assertEqual([f.path for f in files], ["a", "b"])
        self.assertEqual(files[1].added_line_numbers(), {1})

    def test_no_newline_marker_is_ignored(self):
        fd = parse_one("--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n\\ No newline at end of file\n"
                       "+b\n\\ No newline at end of file\n")
        self.assertEqual(fd.added_line_numbers(), {1})

    def test_crlf_content_and_unicode_line_separators(self):
        text = "--- a/f\r\n+++ b/f\r\n@@ -1 +1,2 @@\r\n keep\r\n+has\x0cformfeed\u2028here\r\n"
        fd = parse_one(text)
        self.assertEqual(fd.added_line_numbers(), {2})
        self.assertEqual(fd.hunks[0].lines[1].text, "has\x0cformfeed\u2028here")

    def test_blank_context_line_with_stripped_space(self):
        fd = parse_one("--- a/f\n+++ b/f\n@@ -1,3 +1,4 @@\n a\n\n+new\n c\n")
        self.assertEqual(fd.added_line_numbers(), {3})

    def test_empty_input_and_garbage(self):
        self.assertEqual(parse_unified_diff(""), [])
        self.assertEqual(parse_unified_diff("not a diff\nat all\n"), [])


class FileKindsTest(unittest.TestCase):
    def test_new_file(self):
        fd = parse_one("diff --git a/n.py b/n.py\nnew file mode 100644\n--- /dev/null\n"
                       "+++ b/n.py\n@@ -0,0 +1,2 @@\n+a\n+b\n")
        self.assertTrue(fd.is_new)
        self.assertEqual(fd.added_line_numbers(), {1, 2})

    def test_deleted_file(self):
        fd = parse_one("diff --git a/d.py b/d.py\ndeleted file mode 100644\n--- a/d.py\n"
                       "+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n")
        self.assertTrue(fd.is_deleted)
        self.assertEqual(fd.path, "d.py")

    def test_pure_rename_has_no_hunks(self):
        fd = parse_one("diff --git a/old.py b/new.py\nsimilarity index 100%\n"
                       "rename from old.py\nrename to new.py\n")
        self.assertTrue(fd.is_rename)
        self.assertEqual((fd.old_path, fd.path), ("old.py", "new.py"))
        self.assertEqual(fd.hunks, [])

    def test_rename_with_edit(self):
        fd = parse_one("diff --git a/o b/n\nrename from o\nrename to n\n--- a/o\n+++ b/n\n"
                       "@@ -1 +1 @@\n-a\n+b\n")
        self.assertEqual(fd.path, "n")
        self.assertEqual(fd.added_line_numbers(), {1})

    def test_binary_file(self):
        fd = parse_one("diff --git a/i.png b/i.png\nindex 1..2 100644\n"
                       "Binary files a/i.png and b/i.png differ\n")
        self.assertTrue(fd.binary)

    def test_mode_change_only(self):
        fd = parse_one("diff --git a/run.sh b/run.sh\nold mode 100644\nnew mode 100755\n")
        self.assertEqual(fd.path, "run.sh")
        self.assertEqual(fd.hunks, [])

    def test_plain_diff_u_without_git_header_and_timestamps(self):
        text = ("--- old/f.txt\t2026-01-01 10:00:00\n+++ new/f.txt\t2026-01-02 10:00:00\n"
                "@@ -1 +1 @@\n-a\n+b\n--- old/g.txt\t2026-01-01\n+++ new/g.txt\t2026-01-02\n"
                "@@ -1 +1 @@\n-c\n+d\n")
        files = parse_unified_diff(text)
        self.assertEqual([f.path for f in files], ["new/f.txt", "new/g.txt"])


class PathTest(unittest.TestCase):
    def test_quoted_and_spaced_paths(self):
        self.assertEqual(clean_path('"b/dir/caf\\303\\251 file.txt"'), "dir/café file.txt")
        self.assertEqual(clean_path("b/with space/x.py"), "with space/x.py")
        self.assertEqual(clean_path('"b/tab\\there"'), "tab\there")

    def test_dev_null(self):
        self.assertIsNone(clean_path("/dev/null"))

    def test_git_header_with_spaces_and_no_hunks(self):
        fd = parse_one("diff --git a/my dir/a b.txt b/my dir/a b.txt\nold mode 100644\nnew mode 100755\n")
        self.assertEqual(fd.path, "my dir/a b.txt")


class RenderTest(unittest.TestCase):
    def test_numbers_and_truncation(self):
        fd = parse_one("--- a/f\n+++ b/f\n@@ -1,3 +1,3 @@\n a\n-b\n+c\n d\n")
        text = render_file_diff(fd)
        self.assertIn("    2 + c", text)
        self.assertIn("      - b", text)
        short = render_file_diff(fd, max_lines=2)
        self.assertTrue(fd.truncated)
        self.assertIn("diff truncated", short)


if __name__ == "__main__":
    unittest.main()
