"""Exercise MCP through a real stdio subprocess, with synthetic data only."""

import asyncio
import json
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]


def client(*args):
    from mcp import Client, StdioServerParameters

    return Client(StdioServerParameters(
        command=sys.executable, args=["-m", "agent.mcp_server", *map(str, args)], cwd=ROOT,
    ), read_timeout_seconds=120)


@unittest.skipUnless(find_spec("mcp"), "Install requirements-mcp.txt to test the optional server")
class MigrationCheckMCP(unittest.TestCase):
    def test_default_tools_and_rules(self):
        async def check():
            async with client() as session:
                tools = (await session.list_tools()).tools
                self.assertEqual({tool.name for tool in tools}, {"run_sample", "run_offline_checks", "check_rule"})
                self.assertTrue(all(tool.annotations.read_only_hint and tool.output_schema for tool in tools))
                sample = (await session.call_tool("run_sample")).structured_content
                self.assertEqual(sample["rows"], [4, 4])
                self.assertEqual(sample["difference_count"], 4)
                self.assertEqual(sample["evidence"], "Synthetic sample")
                self.assertNotIn("report", sample)
                denied = await session.call_tool("run_sample", {"save_report": True})
                self.assertTrue(denied.is_error)
                args = {"rule": {"type": "decimal"}, "cases": [
                    {"source": "5.00", "target": 5, "match": True},
                    {"source": "5.01", "target": 5, "match": False},
                ]}
                self.assertEqual((await session.call_tool("check_rule", args)).structured_content["cases"], 2)
                args["cases"][1]["match"] = True
                self.assertTrue((await session.call_tool("check_rule", args)).is_error)
                suite = (await session.call_tool("run_offline_checks")).structured_content
                self.assertEqual((suite["directions"], suite["checks"], suite["failures"]), (30, 270, 0))

        asyncio.run(check())

    def test_export_scope_privacy_and_local_report(self):
        async def check(folder):
            source, target = folder / "source-private.csv", folder / "target-private.csv"
            source.write_text("internal_id,other\nprotected-value,1\n")
            target.write_text("id,other\nprotected-value,2\n")
            config = folder / "settings.json"
            config.write_text(json.dumps({"mapping": {"internal_id": "id"}, "key": "internal_id"}))
            async with client("--source", source, "--target", target, "--config", config,
                              "--report-dir", folder) as session:
                tools = {t.name: t for t in (await session.list_tools()).tools}
                self.assertEqual(set(tools["compare_exports"].input_schema["properties"]), {"save_report"})
                result = await session.call_tool("compare_exports")
                summary = result.structured_content
                self.assertTrue(summary["partial"])
                self.assertEqual(summary["status"], "Matched selected columns")
                self.assertEqual(list(folder.glob("*.xlsx")), [])
                target.write_text("id,other\nsecond-value,2\n")
                saved = await session.call_tool("compare_exports", {"save_report": True})
                self.assertEqual(saved.structured_content["difference_count"], 2)
                self.assertEqual(saved.structured_content["difference_unit"], "unique keys")
                workbook = load_workbook(folder / saved.structured_content["report"], read_only=True)
                self.assertEqual(len(list(workbook["Differences"].values)), 3)
                workbook.close()
                source.write_text("internal_id,internal_id\nprotected-value,1\n")
                failed = await session.call_tool("compare_exports")
                self.assertTrue(failed.is_error)
                for response in (result, saved, failed):
                    for private in (str(folder), source.name, "protected-value", "internal_id", "second-value"):
                        self.assertNotIn(private, str(response))

        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(check(Path(directory)))
