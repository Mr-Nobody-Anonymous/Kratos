"""Research-driven map bridge, clearance, cooperative planning and report regressions."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from kratos_embodied.fleet import fleet_demo, plan_fleet, validate_fleet
from kratos_embodied.maps import MapLibrary, export_map, read_metadata, read_pgm
from kratos_embodied.missions import GridMission, MissionStore, preview
from kratos_embodied.operations import Operations
from kratos_embodied.reports import mission_report
from kratos_embodied.runtime import KratosRuntime

META = "image: toy.pgm\nresolution: 0.05\norigin: [0, 0, 0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n"


class MapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "rbot" / "maps"
        self.folder.mkdir(parents=True)
        (self.folder / "toy.yaml").write_text(META)
        self.library = MapLibrary(KratosRuntime(self.root))

    def image(self, data):
        (self.folder / "toy.pgm").write_bytes(data)

    def test_p5_preserves_whitespace_and_comment_valued_pixels(self):
        pixels = bytes([10, 32, 13, 35])
        self.assertEqual(
            read_pgm(b"P5\n# comment\n2 2\n255\n" + pixels), (2, 2, pixels)
        )
        self.assertEqual(read_pgm(b"P5\r\n2 2\r\n255\r\n" + pixels), (2, 2, pixels))

    def test_p2_comments_and_scaling(self):
        self.assertEqual(
            read_pgm(b"P2\n2 2\n15\n0 15 # comment\n 3 6\n")[2],
            bytes([0, 255, 51, 102]),
        )

    def test_invalid_pgm_rejected(self):
        samples = [
            b"P5\n2 2\n255\n\0",
            b"P6\n2 2\n255\n0000",
            b"P2\n2 2\n255\n0 1 -1 3",
            b"P2\n2 2\n255\n0 1 2 3 4",
            b"P5\n99999 2\n255\n",
            b"P5\n2 2\n65535\n0000",
            b"P5\n2 2\n15\n" + bytes([0, 16, 2, 3]),
            b"P2\n2 2\n255\n0 1 2",
        ]
        for data in samples:
            with self.subTest(data=data), self.assertRaises(ValueError):
                read_pgm(data)

    def test_unsafe_and_unsupported_metadata(self):
        variants = [
            META.replace("toy.pgm", "../toy.pgm"),
            META.replace("toy.pgm", "/etc/passwd"),
            META.replace("0.05", "nan"),
            META.replace("[0, 0, 0]", "[0, 0, 1]"),
            META.replace("negate: 0", "negate: 2"),
            META + "mode: raw\n",
            META + "image: other.pgm\n",
            META + "!!python/object\n",
            META.replace("0.65", "0.1"),
        ]
        for text in variants:
            with self.subTest(text=text), self.assertRaises(ValueError):
                read_metadata(text)

    def test_unknown_space_blocked_and_image_y_flipped(self):
        self.image(
            b"P5\n3 3\n255\n" + bytes([0, 128, 254, 254, 254, 254, 254, 254, 254])
        )
        out = self.library.load("rbot:maps/toy.yaml", 8)
        self.assertIn([0, 2], out["spec"]["obstacles"])
        self.assertIn([1, 2], out["spec"]["obstacles"])
        self.assertNotIn([2, 2], out["spec"]["obstacles"])
        self.assertEqual(out["unknown_pixels_blocked"], 1)
        self.assertEqual(out["source_metadata"]["resolution"], 0.05)
        self.assertIn("rescaled", out["notice"])
        preview(out["spec"])

    def test_negated_map(self):
        (self.folder / "toy.yaml").write_text(META.replace("negate: 0", "negate: 1"))
        self.image(b"P5\n2 2\n255\n" + bytes([0, 0, 0, 255]))
        out = self.library.load("rbot:maps/toy.yaml", 8)
        self.assertEqual(out["spec"]["obstacles"], [[1, 0]])

    def test_pooling_never_erases_a_single_obstacle(self):
        pixels = bytearray([254] * 256)
        pixels[3 * 16 + 5] = 0
        self.image(b"P5\n16 16\n255\n" + pixels)
        out = self.library.load("rbot:maps/toy.yaml", 8)
        self.assertEqual(out["pooling_factor"], 2)
        self.assertIn([2, 6], out["spec"]["obstacles"])

    def test_no_free_space_fails_without_clearing_obstacles(self):
        self.image(b"P5\n2 2\n255\n" + bytes([0, 0, 0, 0]))
        with self.assertRaisesRegex(ValueError, "No connected free region"):
            self.library.load("rbot:maps/toy.yaml", 8)

    def test_map_ids_and_symlinks_are_rejected(self):
        self.image(b"P5\n2 2\n255\n" + bytes([254] * 4))
        for map_id in ("rbot:../../README.md", "file:///etc/passwd", "missing"):
            with self.subTest(map_id=map_id), self.assertRaises(ValueError):
                self.library.load(map_id)
        (self.folder / "toy.pgm").unlink()
        (self.folder / "toy.pgm").symlink_to(ROOT / "README.md")
        self.assertFalse(self.library.catalog()["maps"][0]["supported"])
        with self.assertRaises(ValueError):
            self.library.load("rbot:maps/toy.yaml")

    def test_grid_export_round_trip(self):
        spec = GridMission.parse(
            {
                "width": 4,
                "height": 4,
                "obstacles": [[0, 0], [3, 3]],
                "waypoints": [[2, 2]],
            }
        ).document()
        out = export_map(spec)
        pixels = read_pgm(out["files"]["kratos-map.pgm"].encode())[2]
        self.assertEqual(pixels[3], 0)
        self.assertEqual(pixels[12], 0)
        self.assertEqual(
            read_metadata(out["files"]["kratos-map.yaml"])["resolution"], 1
        )

    def test_bundled_maps_load_without_ros(self):
        library = MapLibrary(KratosRuntime(ROOT))
        self.assertGreaterEqual(len(library.catalog()["maps"]), 3)
        result = library.load("rbot:maps/small_warehouse.yaml", 32)
        self.assertLessEqual(max(result["spec"]["width"], result["spec"]["height"]), 32)
        self.assertEqual(result["provenance"]["repo"], "rbot")
        preview(result["spec"])


class ClearanceTests(unittest.TestCase):
    def test_clearance_inflates_static_obstacles_and_boundaries(self):
        spec = {
            "width": 12,
            "height": 12,
            "start": [2, 2],
            "waypoints": [[9, 9]],
            "obstacles": [[5, 5]],
            "clearance_cells": 1,
        }
        plan = preview(spec)
        blocked = GridMission.parse(spec).blocked
        self.assertIn((4, 4), blocked)
        self.assertIn((0, 10), blocked)
        self.assertTrue(all(tuple(p) not in blocked for p in plan["route"]))
        self.assertEqual(plan["spec"]["clearance_cells"], 1)

    def test_clearance_blocks_too_narrow_corridor(self):
        walls = [[x, y] for x in (3, 5) for y in range(9)]
        raw = {
            "width": 9,
            "height": 9,
            "start": [4, 1],
            "waypoints": [[4, 7]],
            "obstacles": walls,
        }
        self.assertGreater(preview(raw)["distance_m"], 0)
        with self.assertRaisesRegex(ValueError, "clearance"):
            preview({**raw, "clearance_cells": 1})

    def test_invalid_clearance_rejected(self):
        for value in (-1, 4, 0.5, True, "1", float("nan")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                GridMission.parse({"clearance_cells": value})

    def test_simulation_and_replan_honor_clearance(self):
        with tempfile.TemporaryDirectory() as folder:
            store = MissionStore(Path(folder) / "db.sqlite3")
            spec = {
                "width": 12,
                "height": 12,
                "start": [2, 2],
                "waypoints": [[9, 9]],
                "obstacles": [[5, 5]],
                "clearance_cells": 1,
            }
            state = store.create(spec)
            mid = state["id"]
            store.control(mid, "start")
            store.step(mid, 3)
            before = store.control(mid, "pause")
            with self.assertRaises(ValueError):
                store.replan(mid, [[before["position"][0] + 1, before["position"][1]]])
            self.assertEqual(store.get(mid), before)
            store.control(mid, "resume")
            final = store.step(mid, 100)
            blocked = GridMission.parse(spec).blocked
            for event in store.events(mid):
                self.assertNotIn(tuple(event["state"]["position"]), blocked)
            self.assertEqual(final["status"], "completed")


class FleetTests(unittest.TestCase):
    def test_demo_returns_independently_valid_schedule(self):
        raw = fleet_demo()
        out = plan_fleet(raw)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["agents"]), 4)
        self.assertTrue(validate_fleet(raw, out["agents"])["valid"])
        self.assertEqual(out["execution"], "offline_schedule_only")
        self.assertLessEqual(out["expanded_states"], 120000)

    def test_two_robots_swap_via_detour_not_head_on(self):
        raw = {
            "width": 2,
            "height": 2,
            "horizon": 10,
            "agents": [
                {"id": "a", "start": [0, 0], "goal": [1, 0]},
                {"id": "b", "start": [1, 0], "goal": [0, 0]},
            ],
        }
        out = plan_fleet(raw)
        self.assertTrue(out["ok"])
        self.assertGreater(out["makespan_ticks"], 1)
        self.assertEqual(out["validation"]["conflict_count"], 0)

    def test_unsolvable_swap_does_not_return_partial_paths(self):
        raw = {
            "width": 2,
            "height": 2,
            "horizon": 8,
            "obstacles": [[0, 1], [1, 1]],
            "agents": [
                {"id": "a", "start": [0, 0], "goal": [1, 0]},
                {"id": "b", "start": [1, 0], "goal": [0, 0]},
            ],
        }
        result = plan_fleet(raw)
        self.assertFalse(result["ok"])
        self.assertEqual(result["agents"], [])

    def test_validator_detects_vertex_and_swap(self):
        raw = {
            "width": 3,
            "height": 3,
            "agents": [
                {"id": "a", "start": [0, 1], "goal": [2, 1]},
                {"id": "b", "start": [1, 0], "goal": [1, 2]},
            ],
        }
        result = validate_fleet(
            raw,
            [
                {"id": "a", "path": [[0, 1], [1, 1], [2, 1]]},
                {"id": "b", "path": [[1, 0], [1, 1], [1, 2]]},
            ],
        )
        self.assertIn("vertex", {e["kind"] for e in result["errors"]})
        raw = {
            "width": 2,
            "height": 2,
            "agents": [
                {"id": "a", "start": [0, 0], "goal": [1, 0]},
                {"id": "b", "start": [1, 0], "goal": [0, 0]},
            ],
        }
        result = validate_fleet(
            raw,
            [
                {"id": "a", "path": [[0, 0], [1, 0]]},
                {"id": "b", "path": [[1, 0], [0, 0]]},
            ],
        )
        self.assertIn("swap", {e["kind"] for e in result["errors"]})

    def test_finished_robot_remains_on_its_goal(self):
        raw = {
            "width": 3,
            "height": 2,
            "agents": [
                {"id": "a", "start": [0, 0], "goal": [1, 0]},
                {"id": "b", "start": [2, 0], "goal": [0, 0]},
            ],
        }
        result = validate_fleet(
            raw,
            [
                {"id": "a", "path": [[0, 0], [1, 0]]},
                {"id": "b", "path": [[2, 0], [2, 1], [1, 1], [1, 0], [0, 0]]},
            ],
        )
        self.assertFalse(result["valid"])
        self.assertIn(3, [e["tick"] for e in result["errors"] if e["kind"] == "vertex"])

    def test_illegal_movement_and_obstacles_detected(self):
        raw = {
            "width": 4,
            "height": 4,
            "obstacles": [[1, 1]],
            "agents": [{"id": "a", "start": [0, 0], "goal": [3, 3]}],
        }
        out = validate_fleet(raw, [{"id": "a", "path": [[0, 0], [1, 1], [3, 3]]}])
        self.assertEqual(
            {e["kind"] for e in out["errors"]}, {"obstacle", "illegal_move"}
        )

    def test_invalid_fleet_inputs(self):
        demo = fleet_demo()
        for raw in (
            {**demo, "horizon": 0},
            {**demo, "horizon": 257},
            {**demo, "horizon": True},
            {**demo, "width": 64},
            {**demo, "agents": demo["agents"] * 3},
            {**demo, "agents": [demo["agents"][0]] * 2},
            {**demo, "agents": [{"id": "bad/id", "start": [1, 1], "goal": [2, 2]}]},
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                plan_fleet(raw)

    def test_seeded_random_schedules_match_pairwise_oracle(self):
        rng = random.Random(91)
        successes = 0
        for _ in range(20):
            cells = [(x, y) for x in range(7) for y in range(7)]
            chosen = rng.sample(cells, 6)
            obstacle = rng.sample([p for p in cells if p not in chosen], 5)
            raw = {
                "width": 7,
                "height": 7,
                "horizon": 40,
                "obstacles": [list(p) for p in obstacle],
                "agents": [
                    {
                        "id": str(i),
                        "start": list(chosen[i]),
                        "goal": list(chosen[i + 3]),
                    }
                    for i in range(3)
                ],
            }
            out = plan_fleet(raw)
            if not out["ok"]:
                continue
            successes += 1
            for t in range(out["makespan_ticks"] + 1):
                cells_at = [
                    a["path"][min(t, len(a["path"]) - 1)] for a in out["agents"]
                ]
                self.assertEqual(len({tuple(p) for p in cells_at}), len(cells_at))
                if t:
                    prev = [
                        a["path"][min(t - 1, len(a["path"]) - 1)] for a in out["agents"]
                    ]
                    for i in range(3):
                        for j in range(i + 1, 3):
                            self.assertFalse(
                                prev[i] == cells_at[j] and prev[j] == cells_at[i]
                            )
        self.assertGreater(successes, 10)

    def test_horizon_failure_is_explicit(self):
        raw = fleet_demo()
        raw["horizon"] = 1
        out = plan_fleet(raw)
        self.assertFalse(out["ok"])
        self.assertEqual(out["agents"], [])


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ops = Operations(KratosRuntime(ROOT), Path(self.temp.name))
        self.store = self.ops.store
        state = self.store.create(
            {
                "name": "=not-a-csv-formula",
                "width": 8,
                "height": 8,
                "waypoints": [[6, 6]],
            }
        )
        self.mid = state["id"]
        self.store.control(self.mid, "start")
        self.store.step(self.mid, 100)

    def test_report_read_only_and_csv_matches_movement(self):
        before = self.store.get(self.mid)
        report = mission_report(self.store, self.mid)
        self.assertEqual(before, self.store.get(self.mid))
        records = list(csv.DictReader(io.StringIO(report["telemetry_csv"])))
        self.assertEqual(len(records), before["distance_m"])
        self.assertNotIn("=not-a-csv", report["telemetry_csv"])
        self.assertEqual(
            report["metrics"]["unique_cells_visited"],
            len({tuple(p) for p in report["actual_path"]}),
        )
        self.assertEqual(report["metrics"]["status"], "completed")

    def test_event_fingerprint_is_reproducible(self):
        report = mission_report(self.store, self.mid)
        digest = hashlib.sha256()
        for event in self.store.events(self.mid):
            digest.update(
                json.dumps(
                    event, sort_keys=True, separators=(",", ":"), allow_nan=False
                ).encode()
            )
            digest.update(b"\n")
        self.assertEqual(report["audit"]["sha256"], digest.hexdigest())
        self.assertEqual(report["audit"], mission_report(self.store, self.mid)["audit"])

    def test_clone_new_id_queued_without_changing_original(self):
        before = self.store.get(self.mid)
        clone = self.ops.call("clone", {"id": self.mid})
        self.assertNotEqual(clone["id"], self.mid)
        self.assertEqual(clone["status"], "queued")
        self.assertEqual(clone["spec"], before["spec"])
        self.assertEqual(self.store.get(self.mid), before)

    def test_operations_expose_all_new_features(self):
        names = {t["name"] for t in self.ops.tools()}
        for name in (
            "maps",
            "load_map",
            "export_map",
            "fleet_plan",
            "fleet_validate",
            "fleet_demo",
            "report",
            "clone",
        ):
            self.assertIn("kratos_" + name, names)
        out = self.ops.call("fleet_plan", {"spec": self.ops.call("fleet_demo")})
        self.assertTrue(
            self.ops.call(
                "fleet_validate", {"spec": out["spec"], "paths": out["agents"]}
            )["valid"]
        )


if __name__ == "__main__":
    unittest.main()
