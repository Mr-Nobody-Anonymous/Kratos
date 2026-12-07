from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from kratos_embodied.drivers import MockDriver
from kratos_embodied.experiments import (
    batch_evaluate,
    policy_suggest,
    run_vendor_rounds,
    train_policy,
)
from kratos_embodied.maintenance import backup_create, metrics
from kratos_embodied.operations import Operations
from kratos_embodied.perception import integrate_scan
from kratos_embodied.runtime import KratosRuntime
from kratos_embodied.security import AccessPolicy, create_principal
from kratos_embodied.server import DashboardServer
from kratos_embodied.services import Services, request_json
from kratos_embodied.sidecar import BridgeHTTPServer, SimulationBridge

ROOT = Path(__file__).resolve().parents[1]
SPEC = {
    "name": "Integration test",
    "width": 10,
    "height": 10,
    "start": [1, 1],
    "waypoints": [[7, 1], [7, 7]],
}


@contextmanager
def running(server):
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def post(port, operation, arguments=None, token="a" * 40):
    request = Request(
        f"http://127.0.0.1:{port}/api/rpc",
        data=json.dumps(
            {"operation": operation, "arguments": arguments or {}}
        ).encode(),
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=3) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        return exc.code, json.load(exc)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.ops = Operations(KratosRuntime(ROOT), self.folder)

    def tearDown(self):
        self.temp.cleanup()

    def scan(self, **changes):
        return {
            "timestamp": time.time(),
            "frame": "grid_enu_m",
            "pose": [1, 1, 0],
            "angle_min": 0,
            "angle_increment": 0.5,
            "range_max": 8,
            "ranges": [3],
            **changes,
        }

    def test_perception_hits_and_unknown(self):
        result = integrate_scan(SPEC, self.scan())
        self.assertIn([4, 1], result["hits"])
        self.assertIn([2, 1], result["observed_free"])
        self.assertIn([9, 9], result["unknown"])
        self.assertFalse(result["executed"])

    def test_scan_no_hit_and_occlusion(self):
        spec = {**SPEC, "obstacles": [[3, 1]]}
        result = integrate_scan(spec, self.scan(ranges=[6]))
        self.assertNotIn([7, 1], result["hits"])
        self.assertIn([4, 1], result["unknown"])
        self.assertIn([3, 1], result["obstacles"])

    def test_bad_scans_fail_closed(self):
        for value in [
            self.scan(timestamp=time.time() - 5),
            self.scan(timestamp=time.time() + 5),
            self.scan(timestamp=float("nan")),
            self.scan(frame="map"),
            self.scan(ranges=[-1]),
            self.scan(ranges=[float("inf")]),
            self.scan(ranges=[0]),
            self.scan(ranges=[1] * 721),
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                integrate_scan(SPEC, value)

    def test_scan_apply_requires_pause_and_matching_pose(self):
        state = self.ops.call("create", {"spec": SPEC})
        with self.assertRaises(ValueError):
            self.ops.call("apply_scan", {"id": state["id"], "scan": self.scan()})
        self.ops.call("control", {"id": state["id"], "action": "start"})
        self.ops.call("control", {"id": state["id"], "action": "pause"})
        with self.assertRaises(ValueError):
            self.ops.call(
                "apply_scan", {"id": state["id"], "scan": self.scan(pose=[2, 1, 0])}
            )
        updated = self.ops.call("apply_scan", {"id": state["id"], "scan": self.scan()})
        self.assertEqual(updated["status"], "paused")
        self.assertIn([4, 1], updated["spec"]["obstacles"])

    def fleet(self):
        return self.ops.call(
            "fleet_create",
            {
                "spec": {
                    "width": 8,
                    "height": 8,
                    "agents": [
                        {"id": "a", "start": [1, 1], "goal": [6, 1]},
                        {"id": "b", "start": [6, 1], "goal": [1, 1]},
                    ],
                }
            },
        )

    def test_fleet_persistence_and_fault_lifecycle(self):
        state = self.fleet()
        fid = state["id"]
        self.ops.call("fleet_control", {"id": fid, "action": "start"})
        advanced = self.ops.call("fleet_step", {"id": fid, "count": 2})
        self.assertEqual(advanced["tick"], 2)
        self.ops.call("fleet_fault", {"id": fid, "kind": "delay"})
        with self.assertRaises(ValueError):
            self.ops.call("fleet_control", {"id": fid, "action": "resume"})
        paused = self.ops.call("fleet_step", {"id": fid, "count": 3})
        self.assertEqual(paused["tick"], 2)
        self.ops.call("fleet_control", {"id": fid, "action": "acknowledge"})
        self.ops.call("fleet_control", {"id": fid, "action": "resume"})
        final = self.ops.call("fleet_step", {"id": fid, "count": 256})
        self.assertEqual(final["status"], "completed")
        other = Operations(KratosRuntime(ROOT), self.folder)
        self.assertEqual(other.call("fleet_run", {"id": fid})["status"], "completed")
        self.assertGreater(len(other.call("fleet_events", {"id": fid})), 5)

    def test_fleet_replan_never_moves_or_resumes_and_invalid_is_atomic(self):
        state = self.fleet()
        fid = state["id"]
        self.ops.fleets.control(fid, "start")
        state = self.ops.fleets.step(fid)
        self.ops.fleets.fault(fid, "telemetry_loss")
        before = self.ops.fleets.get(fid)
        with self.assertRaises(ValueError):
            self.ops.fleets.replan(fid, [state["positions"]["a"]])
        self.assertEqual(before, self.ops.fleets.get(fid))
        changed = self.ops.call("fleet_replan", {"id": fid, "obstacles": [[4, 1]]})
        self.assertEqual(changed["status"], "paused")
        self.assertEqual(changed["positions"], state["positions"])
        self.assertEqual(changed["replans"], 1)
        self.assertEqual(changed["executed_ticks"], 1)
        self.ops.fleets.control(fid, "resume")
        final = self.ops.fleets.step(fid, 256)
        self.assertEqual(final["status"], "completed")

    def test_fleet_collision_terminal_and_emergency_scope(self):
        state = self.fleet()
        fid = state["id"]
        self.ops.fleets.control(fid, "start")
        self.ops.fleets.fault(fid, "collision")
        with self.assertRaises(ValueError):
            self.ops.fleets.control(fid, "resume")
        other = self.fleet()
        result = self.ops.call("emergency_stop")
        self.assertIn(other["id"], result["fleet_aborted"])
        self.assertIn("external sidecars", result["scope"])

    def test_fleet_recovery_pauses_and_invalid_counts(self):
        state = self.fleet()
        self.ops.fleets.control(state["id"], "start")
        self.ops.fleets.recover()
        self.assertEqual(self.ops.fleets.get(state["id"])["status"], "paused")
        for count in [True, 0, 257]:
            with self.assertRaises(ValueError):
                self.ops.fleets.step(state["id"], count)

    def test_training_checkpoint_is_real_bounded_and_review_only(self):
        result = train_policy(self.folder, samples=64, epochs=2, seed=3)
        self.assertTrue(0 <= result["metrics"]["teacher_accuracy"] <= 1)
        model = json.loads(
            (self.folder / "models" / (result["model_id"] + ".json")).read_text()
        )
        self.assertEqual(len(model["weights"]), 4)
        suggestion = policy_suggest(self.folder, result["model_id"], SPEC)
        self.assertFalse(suggestion["executed"])
        self.assertTrue(suggestion["requires_review"])
        with self.assertRaises(ValueError):
            train_policy(self.folder, samples=100000)
        with self.assertRaises(ValueError):
            policy_suggest(self.folder, "../../secrets", SPEC)
        model["weights"][0][0] = float("nan")
        (self.folder / "models" / (result["model_id"] + ".json")).write_text(
            json.dumps(model)
        )
        with self.assertRaises(ValueError):
            policy_suggest(self.folder, result["model_id"], SPEC)

    def test_parallel_evaluation_and_ray_fail_closed(self):
        result = batch_evaluate([SPEC, {"width": -1}], workers=2)
        self.assertTrue(result["results"][0]["ok"])
        self.assertFalse(result["results"][1]["ok"])
        with patch.dict(os.environ, {"KRATOS_RAY_ADDRESS": ""}):
            with self.assertRaises(ValueError):
                batch_evaluate([SPEC], backend="ray")
        with self.assertRaises(ValueError):
            batch_evaluate([SPEC], workers=32)

    def test_pinned_vendor_engine_opt_in(self):
        with patch.dict(os.environ, {"KRATOS_ENABLE_VENDOR_RUNNERS": "0"}):
            with self.assertRaises(ValueError):
                run_vendor_rounds(self.ops.runtime, [[{"ACTIVITY": "inspect"}]])
        with patch.dict(os.environ, {"KRATOS_ENABLE_VENDOR_RUNNERS": "1"}):
            result = run_vendor_rounds(
                self.ops.runtime, [[{"ACTIVITY": "inspect", "CELL": [2, 2]}]]
            )
            self.assertEqual(result["engine"], "WargamesAI.GameRunner")
            self.assertFalse(result["vehicle_commands"])
            with self.assertRaises(ValueError):
                run_vendor_rounds(self.ops.runtime, [[{"ACTIVITY": "execute_code"}]])

    def test_online_backup_and_metrics(self):
        self.ops.call("create", {"spec": SPEC})
        self.fleet()
        counters = metrics(self.ops.store)
        self.assertEqual(counters["missions_by_status"]["queued"], 1)
        result = backup_create(self.ops.store)
        self.assertEqual(result["integrity"], "ok")
        file = self.folder / "backups" / result["file"]
        self.assertEqual(
            hashlib.sha256(file.read_bytes()).hexdigest(), result["sha256"]
        )
        self.assertIn("NOT service proposals", result["scope"])

    def test_service_principals_hash_only_and_roles(self):
        path = self.folder / "principals.json"
        account = create_principal(path, "observer", "viewer")
        self.assertNotIn(account["token"], path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        policy = AccessPolicy("a" * 40, path)
        identity = policy.identify(account["token"])
        self.assertEqual(identity["role"], "viewer")
        self.assertTrue(policy.allowed(identity, "missions"))
        self.assertFalse(policy.allowed(identity, "queue"))
        self.assertFalse(policy.allowed({"role": "operator"}, "bridge_approve"))
        self.assertIsNone(policy.identify("bad"))
        with self.assertRaises(ValueError):
            create_principal(path, "observer", "admin")

    def test_http_role_enforcement(self):
        path = self.folder / "principals.json"
        viewer = create_principal(path, "observer", "viewer")
        operator = create_principal(path, "runner", "operator")
        with patch.dict(os.environ, {"KRATOS_AUTH_FILE": str(path)}):
            server = DashboardServer(
                ("127.0.0.1", 0), self.ops, token="a" * 40, autostep=False
            )
        with running(server) as port:
            status, result = post(port, "identity", token=viewer["token"])
            self.assertEqual(status, 200)
            self.assertEqual(result["result"]["subject"], "observer")
            self.assertEqual(post(port, "metrics", token=viewer["token"])[0], 200)
            self.assertEqual(
                post(port, "create", {"spec": SPEC}, token=viewer["token"])[0], 403
            )
            self.assertEqual(
                post(port, "backup_create", token=operator["token"])[0], 403
            )
            self.assertEqual(
                post(port, "create", {"spec": SPEC}, token=operator["token"])[0], 200
            )
            self.assertEqual(post(port, "backup_create")[0], 200)
            self.assertEqual(post(port, "identity", token="bad")[0], 401)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.bridge = SimulationBridge(
            "airsim", MockDriver(self.folder / "bridge"), True
        )
        self.server = BridgeHTTPServer(("127.0.0.1", 0), self.bridge, "b" * 40)
        self.config = self.folder / "services.json"
        self.config.write_text(
            json.dumps(
                {
                    "bridges": {
                        "airsim": {
                            "url": f"http://127.0.0.1:{self.server.server_address[1]}/rpc",
                            "token_env": "KRATOS_TEST_TOKEN",
                            "allow_commands": True,
                            "isolation": "container_internal_no_devices",
                        }
                    }
                }
            )
        )
        self.environment = patch.dict(
            os.environ,
            {"KRATOS_SERVICES_FILE": str(self.config), "KRATOS_TEST_TOKEN": "b" * 40},
        )
        self.environment.start()
        self.services = Services(self.folder / "ops")

    def tearDown(self):
        self.server.server_close()
        self.environment.stop()
        self.temp.cleanup()

    def test_handshake_approval_dispatch_status_abort_and_one_use(self):
        with running(self.server):
            hello = self.services.probe("airsim")
            self.assertEqual(hello["driver"], "mock_grid")
            self.assertIn("navigate", hello["features"])
            proposal = self.services.propose("airsim", SPEC)
            with self.assertRaises(ValueError):
                self.services.approve(proposal["id"], "0" * 64)
            approval = self.services.approve(proposal["id"], proposal["digest"])
            with self.assertRaises(ValueError):
                self.services.approve(proposal["id"], proposal["digest"])
            with self.assertRaises(ValueError):
                self.services.dispatch(proposal["id"], "wrong")
            result = self.services.dispatch(proposal["id"], approval["approval"])
            self.assertEqual(result["status"], "running")
            status = self.services.command_status(proposal["id"])
            self.assertEqual(status["driver"], "mock_grid")
            with self.assertRaises(ValueError):
                self.services.dispatch(proposal["id"], approval["approval"])
            self.assertEqual(self.services.abort(proposal["id"])["status"], "aborted")

    def test_dispatch_not_retried_after_acknowledgment_loss(self):
        with running(self.server):
            proposal = self.services.propose("airsim", SPEC)
            approval = self.services.approve(proposal["id"], proposal["digest"])
            with patch.object(
                self.services, "_call", side_effect=ValueError("lost acknowledgment")
            ):
                result = self.services.dispatch(proposal["id"], approval["approval"])
            self.assertEqual(result["status"], "unknown")
            with self.assertRaises(ValueError):
                self.services.dispatch(proposal["id"], approval["approval"])

    def test_expired_or_changed_configuration_blocks_dispatch(self):
        with running(self.server):
            proposal = self.services.propose("airsim", SPEC)
            with sqlite3.connect(self.services.path) as db:
                db.execute(
                    "UPDATE proposals SET expires=? WHERE id=?",
                    (time.time() - 1, proposal["id"]),
                )
            with self.assertRaises(ValueError):
                self.services.approve(proposal["id"], proposal["digest"])
            proposal = self.services.propose("airsim", SPEC)
            approval = self.services.approve(proposal["id"], proposal["digest"])
            self.services.config["bridges"]["airsim"]["url"] = "http://127.0.0.1:99/rpc"
            with self.assertRaises(ValueError):
                self.services.dispatch(proposal["id"], approval["approval"])

    def test_native_motion_not_claimed_for_autopilot(self):
        with running(self.server):
            for engine in ["px4_sitl", "ardupilot_sitl", "gazebo", "unknown"]:
                with self.assertRaises(ValueError):
                    self.services.propose(engine, SPEC)

    def test_sidecar_authentication_and_fail_closed_url(self):
        with running(self.server) as port:
            with self.assertRaises(ValueError):
                request_json(
                    f"http://127.0.0.1:{port}/rpc",
                    {
                        "protocol": "kratos.sim.v1",
                        "method": "hello",
                        "arguments": {"challenge": "test"},
                    },
                    token="wrong",
                )
        for url in [
            "http://example.org:9000/rpc",
            "http://localhost:9000/rpc",
            "http://user:password@127.0.0.1:9000/rpc",
            "http://127.0.0.1:9000/rpc?x=y",
        ]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                request_json(url, {})

    def test_bridge_idempotency_and_busy_gate(self):
        result = self.bridge.call("navigate", {"request_id": "1" * 32, "spec": SPEC})
        again = self.bridge.call("navigate", {"request_id": "1" * 32, "spec": SPEC})
        self.assertEqual(result["request_id"], again["request_id"])
        self.assertEqual(len(self.bridge.jobs), 1)
        with self.assertRaises(ValueError):
            self.bridge.call(
                "navigate",
                {"request_id": "1" * 32, "spec": {**SPEC, "name": "different"}},
            )
        with self.assertRaises(ValueError):
            self.bridge.call("navigate", {"request_id": "2" * 32, "spec": SPEC})
        self.bridge.call("abort", {"request_id": "1" * 32})
        self.assertEqual(
            self.bridge.call("status", {"request_id": "1" * 32})["status"], "aborted"
        )

    def test_driver_deadline_and_stale_telemetry_abort(self):
        class Driver:
            name = "test"
            features = ["navigate"]

            def __init__(self):
                self.cancelled = False

            def start(self, spec):
                return "job"

            def poll(self, job):
                return {"status": "running", "telemetry": {"timestamp": float("nan")}}

            def abort(self, job):
                self.cancelled = True

        driver = Driver()
        bridge = SimulationBridge("airsim", driver, True)
        try:
            bridge.call("navigate", {"request_id": "3" * 32, "spec": SPEC})
            # One bounded wait for the watchdog's next cycle.
            bridge.stopping.wait(0.35)
            self.assertEqual(
                bridge.call("status", {"request_id": "3" * 32})["status"], "failed"
            )
            self.assertTrue(driver.cancelled)
        finally:
            bridge.close()

    def test_watchdog_deadline_aborts_before_poll(self):
        class Driver:
            name = "deadline_test"
            features = ["navigate"]

            def __init__(self):
                self.cancelled = False

            def start(self, spec):
                return "job"

            def poll(self, job):
                raise AssertionError("Expired jobs must not be polled")

            def abort(self, job):
                self.cancelled = True

        driver = Driver()
        bridge = SimulationBridge("airsim", driver, True)
        try:
            with bridge.lock:
                bridge.call("navigate", {"request_id": "5" * 32, "spec": SPEC})
                bridge.jobs["5" * 32]["deadline"] = time.monotonic() - 1
            bridge.stopping.wait(0.35)
            state = bridge.call("status", {"request_id": "5" * 32})
            self.assertEqual(state["status"], "failed")
            self.assertEqual(state["reason"], "deadline_exceeded")
            self.assertTrue(driver.cancelled)
        finally:
            bridge.close()

    def test_transport_rejects_redirects_and_oversized_responses(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.server.paths.append(self.path)
                self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header(
                        "Location",
                        "http://127.0.0.1:"
                        + str(self.server.server_address[1])
                        + "/must-not-follow",
                    )
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    data = b"x" * 262145
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.paths = []
        with running(server) as port:
            with self.assertRaises(ValueError):
                request_json(f"http://127.0.0.1:{port}/redirect", {})
            self.assertEqual(server.paths, ["/redirect"])
            with self.assertRaises(ValueError):
                request_json(f"http://127.0.0.1:{port}/large", {})

    def test_disabled_sidecar_does_not_advertise_motion(self):
        bridge = SimulationBridge("airsim", MockDriver(self.folder / "disabled"), False)
        try:
            self.assertNotIn(
                "navigate", bridge.call("hello", {"challenge": "test"})["features"]
            )
            with self.assertRaises(ValueError):
                bridge.call("navigate", {"request_id": "4" * 32, "spec": SPEC})
        finally:
            bridge.close()


class LLMTests(unittest.TestCase):
    def test_local_model_validated_draft_never_executes(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.server.received = body
                data = json.dumps(
                    {"choices": [{"message": {"content": json.dumps(SPEC)}}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            with running(server) as port:
                config = folder / "services.json"
                config.write_text(
                    json.dumps(
                        {
                            "llm": {
                                "url": f"http://127.0.0.1:{port}/v1/chat/completions",
                                "model": "test",
                            }
                        }
                    )
                )
                with patch.dict(os.environ, {"KRATOS_SERVICES_FILE": str(config)}):
                    result = Services(folder).draft_llm("Inspect the warehouse")
                    self.assertTrue(result["requires_review"])
                    self.assertFalse(result["executed"])
                    self.assertEqual(result["spec"]["start"], [1, 1])
                    self.assertEqual(server.received["temperature"], 0)
                    with self.assertRaises(ValueError):
                        Services(folder).draft_llm("x" * 2001)


if __name__ == "__main__":
    unittest.main()
