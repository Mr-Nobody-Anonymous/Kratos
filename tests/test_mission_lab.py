"""Simulation, security, source workbench, persistence, CLI and MCP regressions."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import math
import random
import sys
import tempfile
import threading
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from kratos_embodied.cli import _serve_mcp, main
from kratos_embodied.missions import (
    GridMission,
    MissionStore,
    astar,
    intent_template,
    preview,
)
from kratos_embodied.operations import Operations
from kratos_embodied.runtime import KratosRuntime, SafetyGate
from kratos_embodied.server import DashboardServer
from kratos_embodied.workbench import Workbench


class LabTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.store = MissionStore(self.directory / "missions.sqlite3")
        self.ops = Operations(KratosRuntime(ROOT), self.directory)

    def create(self, **changes):
        spec = {"width": 12, "height": 12, "waypoints": [[9, 9]]}
        spec.update(changes)
        return self.store.create(spec)

    def test_astar_routes_around_wall(self):
        wall = {(4, y) for y in range(9)}
        route = astar((1, 1), (8, 1), 12, 12, wall)
        self.assertGreater(len(route), 8)
        self.assertFalse(wall & {tuple(p) for p in route})
        self.assertTrue(
            all(
                abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1
                for a, b in zip(route, route[1:])
            )
        )

    def test_astar_unreachable(self):
        with self.assertRaisesRegex(ValueError, "No collision-free"):
            astar((0, 0), (3, 3), 4, 4, {(1, y) for y in range(4)})

    def test_astar_matches_bfs_on_random_maps(self):
        rng = random.Random(17)
        for _ in range(25):
            wall = {
                (x, y) for x in range(8) for y in range(8) if rng.random() < 0.24
            } - {(0, 0), (7, 7)}
            queue, seen, expected = deque([((0, 0), 0)]), {(0, 0)}, None
            while queue:
                pos, length = queue.popleft()
                if pos == (7, 7):
                    expected = length
                    break
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    p = (pos[0] + dx, pos[1] + dy)
                    if (
                        0 <= p[0] < 8
                        and 0 <= p[1] < 8
                        and p not in wall
                        and p not in seen
                    ):
                        seen.add(p)
                        queue.append((p, length + 1))
            if expected is None:
                with self.assertRaises(ValueError):
                    astar((0, 0), (7, 7), 8, 8, wall)
            else:
                self.assertEqual(len(astar((0, 0), (7, 7), 8, 8, wall)) - 1, expected)

    def test_reject_invalid_specs(self):
        invalid = [
            {"width": 0},
            {"height": 65},
            {"width": 3.5},
            {"width": True},
            {"battery": float("nan")},
            {"velocity_mps": float("inf")},
            {"reserve": -1},
            {"waypoints": []},
            {"waypoints": [[-1, 0]]},
            {"waypoints": [[1.5, 2]]},
            {"start": [True, 1]},
            {"obstacles": [[1, 1]]},
            {"backend": "mavsdk"},
            {"frame": "gps"},
            {"shell": "anything"},
            {"name": ""},
            {"name": 3},
            {"velocity_mps": "1"},
            {"waypoints": [[2, 2]] * 33},
        ]
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                GridMission.parse(raw)

    def test_noop_mission_completes(self):
        state = self.create(waypoints=[[1, 1]])
        self.store.control(state["id"], "start")
        self.assertEqual(self.store.step(state["id"])["outcome"], "waypoints_reached")

    def test_simulation_end_to_end(self):
        state = self.create(obstacles=[[5, y] for y in range(10) if y != 6])
        mission_id = state["id"]
        self.assertEqual(state["status"], "queued")
        self.store.control(mission_id, "start")
        state = self.store.step(mission_id, 100)
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["position"], [9, 9])
        self.assertLess(state["battery"], 100)
        self.assertEqual(self.store.replay(mission_id)["state"], state)
        self.assertTrue(state["simulation_only"])

    def test_pause_resume_abort(self):
        mission_id = self.create()["id"]
        self.store.control(mission_id, "start")
        self.store.step(mission_id)
        paused = self.store.control(mission_id, "pause")
        self.assertEqual(self.store.step(mission_id, 10), paused)
        self.store.control(mission_id, "resume")
        self.assertEqual(self.store.step(mission_id)["distance_m"], 2)
        final = self.store.control(mission_id, "abort")
        self.assertEqual(self.store.step(mission_id, 20), final)
        with self.assertRaises(ValueError):
            self.store.control(mission_id, "resume")

    def test_illegal_transition_is_not_logged(self):
        mission_id = self.create()["id"]
        with self.assertRaises(ValueError):
            self.store.control(mission_id, "resume")
        with self.assertRaises(ValueError):
            self.store.control(mission_id, "run_bash_script")
        self.assertEqual(self.store.get(mission_id)["sequence"], 1)

    def test_low_battery_returns_home(self):
        mission_id = self.create(battery=20)["id"]
        self.store.control(mission_id, "start")
        state = self.store.step(mission_id, 100)
        self.assertEqual(state["outcome"], "returned_to_base")
        self.assertEqual(state["position"], [1, 1])
        self.assertGreaterEqual(state["battery"], 15)
        self.assertIn(
            "low_battery_return", [e["kind"] for e in self.store.events(mission_id)]
        )
        self.assertEqual(self.store.replay(mission_id)["state"], state)

    def test_battery_reserve_can_prevent_departure(self):
        mission_id = self.create(battery=10)["id"]
        self.store.control(mission_id, "start")
        state = self.store.step(mission_id, 10)
        self.assertEqual(state["distance_m"], 0)
        self.assertEqual(state["outcome"], "returned_to_base")

    def test_speed_controls_simulated_time(self):
        first, second = self.create(velocity_mps=0.5), self.create(velocity_mps=2)
        for state in (first, second):
            self.store.control(state["id"], "start")
        self.assertEqual(self.store.step(first["id"])["elapsed_s"], 2)
        self.assertEqual(self.store.step(second["id"])["elapsed_s"], 0.5)

    def test_persistence_and_restart_pause(self):
        mission_id = self.create()["id"]
        self.store.control(mission_id, "start")
        self.store.step(mission_id, 3)
        restored = MissionStore(self.store.path)
        restored.recover()
        state = restored.get(mission_id)
        self.assertEqual(state["status"], "paused")
        self.assertEqual(state["distance_m"], 3)
        self.assertEqual(restored.events(mission_id)[-1]["kind"], "restart_paused")

    def test_event_pagination_and_replay_dont_mutate(self):
        mission_id = self.create()["id"]
        self.store.control(mission_id, "start")
        self.store.step(mission_id, 5)
        before = self.store.get(mission_id)
        events = self.store.events(mission_id, after=2, limit=2)
        self.assertEqual([e["sequence"] for e in events], [3, 4])
        historical = self.store.replay(mission_id, 3)["state"]
        self.assertEqual(historical["distance_m"], 1)
        self.assertIn("spec", historical)
        self.assertIn("route", historical)
        self.assertEqual(before, self.store.get(mission_id))

    def test_estop_all_active_and_queued(self):
        first, second = self.create(), self.create()
        self.store.control(first["id"], "start")
        stopped = self.store.emergency_stop()
        self.assertEqual(set(stopped["aborted"]), {first["id"], second["id"]})
        self.assertEqual(self.store.active(), [])

    def test_concurrent_state_overwrite_rejected(self):
        state = self.create()
        other = dict(state)
        self.store.control(state["id"], "start")
        with self.assertRaisesRegex(ValueError, "concurrently"):
            self.store._save(other, "stale")
        self.assertEqual(self.store.get(state["id"])["status"], "running")

    def test_active_mission_limit(self):
        for _ in range(16):
            self.create()
        with self.assertRaisesRegex(ValueError, "16"):
            self.create()

    def test_replan_requires_pause(self):
        mission_id = self.create()["id"]
        with self.assertRaisesRegex(ValueError, "Pause"):
            self.store.replan(mission_id, [])

    def test_paused_obstacle_edit_replans_without_movement(self):
        mission_id = self.create()["id"]
        self.store.control(mission_id, "start")
        self.store.step(mission_id, 3)
        before = self.store.control(mission_id, "pause")
        obstacle = before["route"][before["route_index"] + 1]
        state = self.store.replan(mission_id, [obstacle])
        self.assertEqual(state["position"], before["position"])
        self.assertEqual(state["status"], "paused")
        self.assertNotIn(obstacle, state["route"])
        self.assertEqual(self.store.replay(mission_id)["state"], state)
        self.store.control(mission_id, "resume")
        self.assertEqual(
            self.store.step(mission_id, 100)["outcome"], "waypoints_reached"
        )
        self.assertEqual(
            self.store.replay(mission_id, before["sequence"])["state"]["spec"][
                "obstacles"
            ],
            [],
        )

    def test_unreachable_replan_is_atomic(self):
        mission_id = self.create()["id"]
        self.store.control(mission_id, "start")
        state = self.store.control(mission_id, "pause")
        with self.assertRaises(ValueError):
            self.store.replan(mission_id, [[5, y] for y in range(12)])
        self.assertEqual(self.store.get(mission_id), state)

    def test_step_bounds(self):
        mission_id = self.create()["id"]
        for count in (0, 5001, True, 1.5):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.store.step(mission_id, count)

    def test_templates_are_explicit_and_validated(self):
        out = intent_template("Survey the warehouse perimeter")
        self.assertTrue(out["requires_review"])
        self.assertEqual(out["interpreter"], "deterministic_keyword_template")
        self.assertGreater(preview(out["spec"])["distance_m"], 0)

    def test_benchmark_does_not_create_runs(self):
        out = self.store.benchmark([{}, {"waypoints": []}])
        self.assertTrue(out["results"][0]["reachable"])
        self.assertFalse(out["results"][1]["reachable"])
        self.assertFalse(out["executed"])
        self.assertEqual(self.store.list(), [])

    def test_operations_validate_arguments(self):
        for name, args in [
            ("shell", {}),
            ("create", {}),
            (
                "create",
                {
                    "spec": [],
                },
            ),
            ("mission", {"id": True}),
            ("doctor", {"extra": 1}),
        ]:
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                self.ops.call(name, args)

    def test_all_20_source_tools_and_readiness(self):
        report = self.ops.call("doctor")
        self.assertEqual(report["repository_count"], 20)
        self.assertTrue(
            all(
                r["execution_adapter"] == "not_implemented"
                for r in report["repositories"]
            )
        )
        self.assertTrue(
            all(not r["connection_verified"] for r in report["repositories"])
        )
        for repo in report["repositories"]:
            self.assertFalse(
                self.ops.call("inspect", {"tool": repo["tool"]})["executed"]
            )
            self.assertEqual(
                self.ops.call("recipe", {"tool": repo["tool"]})["mode"],
                "manual_setup_only",
            )

    def test_dossier_consults_every_project(self):
        out = self.ops.call("dossier", {"text": "Inspect the warehouse"})
        self.assertEqual(out["inspected_repositories"], 20)
        self.assertEqual(len({r["tool_name"] for r in out["source_reports"]}), 20)
        self.assertTrue(all(not r["executed"] for r in out["source_reports"]))

    def test_source_and_ast_symbols(self):
        source = self.ops.call(
            "source",
            {"tool": "droneswarm_neural_head", "path": "drone_swarm_gpt/main.py"},
        )
        self.assertGreater(source["total_lines"], 0)
        self.assertTrue(source["symbols"])
        self.assertEqual(source["execution"], "read_only")

    def test_source_path_and_symlink_boundaries(self):
        root = self.directory / "root"
        repo = root / "DroneSwarmGPT"
        repo.mkdir(parents=True)
        (repo / "ok.py").write_text("def hello():\n    pass\n")
        (repo / "leak.py").symlink_to(ROOT / "README.md")
        wb = Workbench(KratosRuntime(root))
        for path in (
            "../README.md",
            "/etc/passwd",
            ".git/config",
            "leak.py",
            "missing.py",
            "binary.png",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                wb.source("droneswarm_neural_head", path)
        self.assertIn("hello", wb.source("droneswarm_neural_head", "ok.py")["content"])
        self.assertNotIn("leak.py", wb.files("droneswarm_neural_head")["files"])

    def test_missing_source_is_honest(self):
        with patch.dict("os.environ", {"KRATOS_ROOT": str(self.directory / "missing")}):
            report = Workbench(KratosRuntime(self.directory)).doctor()
        # Desktop fallback may exist on other systems; source_missing never claims a build.
        self.assertTrue(all(not r["build_verified"] for r in report["repositories"]))

    def test_scenario_path_traversal_rejected(self):
        for name in ("../README", "/etc/passwd", "foo/../../bar", "", None):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.ops.runtime.build_cop(name)

    def test_vendor_dispatch_rejected_even_if_approved(self):
        state = self.ops.runtime.invoke(
            "mavsdk_drone_agent", "takeoff", dry_run=False, approved=True
        )
        self.assertFalse(state["ok"])
        self.assertFalse(state["executed"])
        self.assertIn("not implemented", state["gate_reason"])
        self.assertFalse(
            self.ops.runtime.invoke("mavsdk_drone_agent", "run_bash_script")["ok"]
        )

    def test_safety_rejects_nonfinite_values_and_string_booleans(self):
        for value in (float("nan"), float("inf"), True, "2"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                SafetyGate().check("takeoff", {"velocity_mps": value})
        for options in (
            {"simulation_only": "false"},
            {"max_velocity_mps": -1},
            {"max_position_step_m": math.inf},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                SafetyGate(**options)

    def test_cli_persistent_workflow(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(
                [
                    "--data-dir",
                    str(self.directory),
                    "op",
                    "create",
                    "--args",
                    json.dumps({"spec": {}}),
                ]
            )
        self.assertEqual(code, 0)
        state = json.loads(output.getvalue())
        self.assertEqual(self.store.get(state["id"])["status"], "queued")

    def test_mcp_recovers_from_bad_requests(self):
        requests = [
            "{invalid",
            json.dumps({"jsonrpc": "2.0", "method": "tools/list", "id": 1}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": "tools/call",
                    "id": 2,
                    "params": {"name": "unknown"},
                }
            ),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": "tools/call",
                    "id": 3,
                    "params": {"name": "kratos_preview", "arguments": {"spec": {}}},
                }
            ),
        ]
        output = io.StringIO()
        with (
            patch("sys.stdin", io.StringIO("\n".join(requests))),
            contextlib.redirect_stdout(output),
        ):
            _serve_mcp(self.ops.runtime, self.ops)
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(results), 4)
        self.assertEqual(results[0]["error"]["code"], -32700)
        self.assertEqual(
            len(results[1]["result"]["tools"]), 20 + len(self.ops.tools()) + 2
        )
        self.assertIn("error", results[2])
        self.assertIn("result", results[3])


class HTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        ops = Operations(KratosRuntime(ROOT), Path(self.temp.name))
        self.server = DashboardServer(
            ("127.0.0.1", 0), ops, token="test-only-token", autostep=False
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, body=None, auth=True, **headers):
        conn = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_address[1], timeout=5
        )
        self.addCleanup(conn.close)
        if auth:
            headers["Authorization"] = "Bearer test-only-token"
        if body is not None:
            body = json.dumps(body)
            headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        payload = response.read()
        return response.status, response.getheaders(), payload

    def test_health_and_assets(self):
        for path in ("/health", "/", "/app.js", "/style.css"):
            status, headers, body = self.request("GET", path, auth=False)
            self.assertEqual(status, 200)
            self.assertTrue(body)
            self.assertIn("Content-Security-Policy", dict(headers))

    def test_api_requires_token(self):
        status, _, body = self.request(
            "POST", "/api/rpc", {"operation": "missions"}, auth=False
        )
        self.assertEqual(status, 401)
        self.assertNotIn(b"test-only-token", body)

    def test_simulation_over_http(self):
        code, _, data = self.request(
            "POST", "/api/rpc", {"operation": "create", "arguments": {"spec": {}}}
        )
        self.assertEqual(code, 200)
        mission_id = json.loads(data)["result"]["id"]
        for operation, args in [
            ("control", {"id": mission_id, "action": "start"}),
            ("step", {"id": mission_id, "count": 100}),
        ]:
            code, _, data = self.request(
                "POST", "/api/rpc", {"operation": operation, "arguments": args}
            )
            self.assertEqual(code, 200)
        self.assertEqual(json.loads(data)["result"]["status"], "completed")

    def test_reject_cross_origin_and_dns_rebinding(self):
        for headers in ({"Origin": "https://evil.example"}, {"Host": "evil.example"}):
            code, _, _ = self.request(
                "POST", "/api/rpc", {"operation": "missions"}, **headers
            )
            self.assertEqual(code, 403)

    def test_preview_host_allowed(self):
        code, _, _ = self.request("GET", "/", Host="8080-example.e2b.app")
        self.assertEqual(code, 200)

    def test_invalid_operations_are_json_errors(self):
        for body in (
            {"operation": "shell"},
            {"operation": "step", "arguments": {"id": "none", "count": True}},
            {"operation": "create", "arguments": {"spec": {"battery": -1}}},
        ):
            code, _, payload = self.request("POST", "/api/rpc", body)
            self.assertEqual(code, 400)
            self.assertIn("error", json.loads(payload))

    def test_fleet_planning_and_validation_over_http(self):
        code, _, payload = self.request("POST", "/api/rpc", {"operation": "fleet_demo"})
        self.assertEqual(code, 200)
        spec = json.loads(payload)["result"]
        code, _, payload = self.request(
            "POST", "/api/rpc", {"operation": "fleet_plan", "arguments": {"spec": spec}}
        )
        self.assertEqual(code, 200)
        schedule = json.loads(payload)["result"]
        self.assertTrue(schedule["ok"])
        code, _, payload = self.request(
            "POST",
            "/api/rpc",
            {
                "operation": "fleet_validate",
                "arguments": {"spec": spec, "paths": schedule["agents"]},
            },
        )
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(payload)["result"]["valid"])

    def test_map_bridge_and_reports_over_http(self):
        code, _, payload = self.request(
            "POST",
            "/api/rpc",
            {
                "operation": "load_map",
                "arguments": {
                    "map_id": "rbot:maps/small_warehouse.yaml",
                    "max_side": 32,
                },
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(payload)["result"]["provenance"]["repo"], "rbot")
        code, _, payload = self.request(
            "POST", "/api/rpc", {"operation": "create", "arguments": {"spec": {}}}
        )
        mid = json.loads(payload)["result"]["id"]
        code, _, payload = self.request(
            "POST", "/api/rpc", {"operation": "report", "arguments": {"id": mid}}
        )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(payload)["result"]["metrics"]["status"], "queued")
        code, _, payload = self.request(
            "POST",
            "/api/rpc",
            {"operation": "load_map", "arguments": {"map_id": "../../etc/passwd"}},
        )
        self.assertEqual(code, 400)

    def test_api_does_not_allow_arbitrary_files(self):
        code, _, _ = self.request("GET", "/../../pyproject.toml")
        self.assertEqual(code, 404)


if __name__ == "__main__":
    unittest.main()
