"""Standalone unit tests for kratos-embodied."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kratos_embodied.catalog import KRATOS_REPOS, by_tool  # noqa: E402
from kratos_embodied.runtime import KratosRuntime, SafetyGate  # noqa: E402


class TestKratosEmbodied(unittest.TestCase):
    def test_20_repos_and_unique_tools(self) -> None:
        self.assertEqual(len(KRATOS_REPOS), 20)
        self.assertEqual(len(by_tool()), 20)

    def test_all_tools_inspect_and_safety_gate_blocks_live_kinetic(self) -> None:
        rt = KratosRuntime(ROOT)
        self.assertEqual(len(rt.export_mcp_tools()), 20)
        for repo in KRATOS_REPOS:
            res = rt.invoke(repo.tool_name, action="inspect", dry_run=True)
            self.assertTrue(res["ok"])

        live_rt = KratosRuntime(ROOT, gate=SafetyGate(simulation_only=False, require_hitl_for_kinetic=True))
        blocked = live_rt.invoke("px4_autopilot", action="execute", params={"velocity_mps": 9.0}, dry_run=False)
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["clamped_params"]["velocity_mps"], 2.0)

    def test_mission_plan(self) -> None:
        rt = KratosRuntime(ROOT)
        plan = rt.plan_mission("Survey northern valley")
        self.assertEqual(len(plan["coalition"]), 2)
        self.assertEqual(plan["coalition"][1]["strategy"], "RETURN_TO_BASE")


if __name__ == "__main__":
    unittest.main()
