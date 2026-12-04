"""Standalone unit tests for kratos-embodied."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kratos_embodied.c2_engine import GridThreatPlanner  # noqa: E402
from kratos_embodied.catalog import KRATOS_REPOS, by_tool  # noqa: E402
from kratos_embodied.cli import main as cli_main  # noqa: E402
from kratos_embodied.runtime import KratosRuntime, SafetyGate  # noqa: E402


class TestKratosEmbodied(unittest.TestCase):
    def test_20_repos_and_unique_tools(self) -> None:
        self.assertEqual(len(KRATOS_REPOS), 20)
        self.assertEqual(len(by_tool()), 20)

    def test_all_tools_inspect_assets_and_safety_gate_blocks_live_kinetic(self) -> None:
        rt = KratosRuntime(ROOT)
        self.assertEqual(len(rt.export_mcp_tools()), 20)
        for repo in KRATOS_REPOS:
            res = rt.invoke(repo.tool_name, action="inspect", dry_run=True)
            self.assertTrue(res["ok"])
            self.assertIn("inspector", res["assets"])

        live_rt = KratosRuntime(ROOT, gate=SafetyGate(simulation_only=False, require_hitl_for_kinetic=True))
        blocked = live_rt.invoke("px4_autopilot", action="execute", params={"velocity_mps": 9.0}, dry_run=False)
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["clamped_params"]["velocity_mps"], 2.0)

    def test_real_c2_mission_fusion_and_threat_routing(self) -> None:
        rt = KratosRuntime(ROOT)
        drones = [
            {"id": "uav-alpha", "battery": 85.0, "x": 0.0, "y": 0.0, "target_x": 30.0, "target_y": 29.0},
            {"id": "uav-bravo", "battery": 15.0, "x": 12.0, "y": 14.0, "target_x": 45.0, "target_y": 45.0},
        ]
        plan = rt.plan_mission("Survey coastal radar and deliver sensor payload", drones=drones)
        self.assertEqual(plan["coalition"][0]["strategy"], "AVOID_THREATS")
        self.assertEqual(plan["coalition"][1]["strategy"], "RETURN_TO_BASE")

        # Verify real cloned repo data was extracted when available on disk
        if rt.resolve_repo("panopticon"):
            self.assertTrue(plan["cop_summary"]["loaded"])
            self.assertGreaterEqual(len(plan["cop_summary"]["blade_actions_sample"]), 1)
        if rt.resolve_repo("SMART-LLM"):
            self.assertTrue(plan["smart_llm_team"]["loaded_from_repo"])
            self.assertGreaterEqual(plan["smart_llm_team"]["catalog_size"], 10)
            self.assertGreaterEqual(len(plan["smart_llm_team"]["team"]), 1)
        if rt.resolve_repo("embodied-drone-agents"):
            self.assertIn("takeoff", plan["mavsdk_skills_available"])

    def test_grid_threat_planner_direct_route(self) -> None:
        assessed = GridThreatPlanner.assess(
            drones=[{"id": "uav-clear", "battery": 95.0, "x": 0.0, "y": 0.0, "target_x": 5.0, "target_y": 5.0}],
            threat_zones=[{"id": "hss-9", "x": 80.0, "y": 80.0, "kill_zone_radius": 5.0}],
        )
        self.assertEqual(assessed["platforms"][0]["strategy"], "DIRECT")

    def test_cli_cop_and_plan_commands(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["cop", "--scenario", "default_scenario"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertIn("panopticon_cop", parsed)
        self.assertIn("adjudication_stack", parsed)


if __name__ == "__main__":
    unittest.main()
