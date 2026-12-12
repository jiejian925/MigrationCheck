import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from migration_check.core import ValidationError, compare
from migration_check.inputs import Input
from migration_check.jobs import compare_paths, file_settings, file_summary


class ComparisonJobs(unittest.TestCase):
    def test_invalid_workbook_returns_one_cli_error(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "private.xlsx"
            output = Path(directory) / "output.xlsx"
            with ZipFile(bad, "w") as archive:
                archive.writestr("private.txt", "synthetic")
            process = subprocess.run(
                [sys.executable, "-m", "agent.run", "files", str(bad), str(bad), "--report", str(output)],
                capture_output=True, text=True,
            )
            self.assertEqual(process.returncode, 3)
            self.assertEqual(process.stderr, "")
            self.assertNotIn("private", process.stdout)
            self.assertEqual(json.loads(process.stdout)["status"], "Could not complete")
            self.assertFalse(output.exists())

    def test_fact_row_count_only_difference(self):
        result = compare(Input(["value"], [(5,), (0,)]), Input(["value"], [(5,)]),
                         {"mode": "fact", "measures": "value"})
        self.assertEqual(result["difference_count"], 1)
        self.assertEqual(result["details"], [["Row count", "", 2, 1]])

    def test_blank_key_counts_distinct_rows(self):
        result = compare(Input(["id"], [(1,)]), Input(["id"], [(2,)]), {"mode": "file", "key": " "})
        self.assertEqual(file_summary(result)["difference_unit"], "distinct row values")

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
