import json
import os
import tempfile
import unittest

from carrot.config import ConfigError, load_config


class ConfigTest(unittest.TestCase):
    def write(self, payload, raw=False):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, ".carrot.json"), "w") as fh:
            fh.write(payload if raw else json.dumps(payload))
        return d

    def test_defaults_without_file(self):
        cfg = load_config(tempfile.mkdtemp(), environ={})
        self.assertEqual(cfg.severity_threshold, "minor")
        self.assertTrue(cfg.suggestions)

    def test_file_then_env_override_with_types(self):
        d = self.write({"max_comments": 5, "model": "m1", "unknown_future_key": 1})
        cfg = load_config(d, environ={"CARROT_MODEL": "m2", "CARROT_MAX_FILES": "7",
                                      "CARROT_IGNORE_PATHS": "a/*, b/* ,", "CARROT_SUGGESTIONS": "false"})
        self.assertEqual((cfg.max_comments, cfg.model, cfg.max_files), (5, "m2", 7))
        self.assertEqual(cfg.ignore_paths, ["a/*", "b/*"])
        self.assertFalse(cfg.suggestions)

    def test_empty_env_value_does_not_override(self):
        cfg = load_config(tempfile.mkdtemp(), environ={"CARROT_MODEL": "", "CARROT_BASE_URL": ""})
        self.assertEqual(cfg.model, "claude-sonnet-4-5")

    def test_bad_values_name_the_key(self):
        cases = [({"max_comments": "lots"}, "max_comments"), ({"severity_threshold": "huge"}, "severity_threshold"),
                 ({"max_files": 0}, "max_files"), ({"suggestions": "maybe"}, "suggestions")]
        for payload, key in cases:
            with self.assertRaises(ConfigError) as ctx:
                load_config(self.write(payload), environ={})
            self.assertIn(key, str(ctx.exception))
        with self.assertRaises(ConfigError):
            load_config(tempfile.mkdtemp(), environ={"CARROT_MAX_COMMENTS": "x"})

    def test_invalid_json_and_wrong_shape(self):
        with self.assertRaises(ConfigError):
            load_config(self.write("{nope", raw=True), environ={})
        with self.assertRaises(ConfigError):
            load_config(self.write("[1]", raw=True), environ={})

    def test_severity_helpers(self):
        cfg = load_config(tempfile.mkdtemp(), environ={"CARROT_SEVERITY_THRESHOLD": "major"})
        self.assertTrue(cfg.severity_allowed("blocker"))
        self.assertFalse(cfg.severity_allowed("minor"))
        self.assertFalse(cfg.severity_allowed("bogus"))


if __name__ == "__main__":
    unittest.main()
