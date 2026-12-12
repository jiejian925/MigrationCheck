import json
import tempfile
import unittest
from pathlib import Path

from migration_check.core import ValidationError, compare
from migration_check.inputs import Input
from migration_check.jobs import compare_paths, file_settings


class ComparisonJobs(unittest.TestCase):
    def test_hidden_dimensions_do_not_affect_row_modes(self):
        for mode in ("sql", "file"):
            result = compare(Input(["id"], [(1,)]), Input(["ID"], [(1,)]),
                             {"mode": mode, "dimensions": "previous_ref_column"})
            self.assertEqual(result["status"], "Matched")

    def test_totals_include_differences_beyond_workbook_limit(self):
        for mode, key in (("file", ""), ("sql", "id"), ("ref", "")):
            with self.subTest(mode=mode, key=key):
                rows = [(n, "same") for n in range(2003)]
                result = compare(Input(["id", "label"], rows), Input(["id", "label"], []),
                                 {"mode": mode, "key": key})
                self.assertEqual(len(result["details"]), 2000)
                self.assertEqual(result["difference_count"], 2004 if mode == "ref" else 2003)
                self.assertTrue(all(not check[3] for check in result["checks"]))

    def test_desktop_and_native_file_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source, target, config = folder / "a.csv", folder / "b.csv", folder / "job.json"
            source.write_text("a;name\n5.00;Smith\n")
            target.write_text("b,name\n5,smith\n")
            settings = {"mapping": {"a": "b", "name": "name"}, "rules": {"a": {"type": "decimal"}},
                        "source_delimiter": ";", "strict": False}
            config.write_text(json.dumps(settings))
            self.assertEqual(compare_paths(source, target, file_settings(config))["status"], "Matched")
            config.write_text(json.dumps({**settings, "mode": "file", "strict": "on",
                                          "mapping": json.dumps(settings["mapping"]),
                                          "rules": json.dumps(settings["rules"])}))
            result = compare_paths(source, target, file_settings(config))
            self.assertEqual(result["difference_count"], 2)
            config.write_text('{"mode":"sql"}')
            with self.assertRaises(ValidationError):
                file_settings(config)
