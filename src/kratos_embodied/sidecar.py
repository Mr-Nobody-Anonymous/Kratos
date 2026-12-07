"""Authenticated simulation sidecar with idempotency, watchdogs and bounded jobs."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .missions import preview


class SimulationBridge:
    def __init__(self, engine, driver, allow_commands=False):
        self.engine = engine
        self.driver = driver
        self.allow_commands = allow_commands
        self.jobs = {}
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.worker = threading.Thread(target=self._watch, daemon=True)
        self.worker.start()

    def close(self):
        self.stopping.set()
        self.worker.join(timeout=2)
        for item in self.jobs.values():
            if item["status"] in {"running", "queued"}:
                try:
                    self.driver.abort(item["job"])
                except Exception:
                    pass

    def _watch(self):
        while not self.stopping.wait(0.2):
            with self.lock:
                for item in self.jobs.values():
                    if item["status"] not in {"queued", "running"}:
                        continue
                    try:
                        if time.monotonic() > item["deadline"]:
                            self.driver.abort(item["job"])
                            item.update(status="failed", reason="deadline_exceeded")
                            continue
                        result = self.driver.poll(item["job"])
                        if result.get("status") not in {
                            "queued",
                            "running",
                            "completed",
                            "failed",
                            "aborted",
                        }:
                            raise ValueError("Invalid driver status")
                        telemetry = result.get("telemetry")
                        if result["status"] in {
                            "running",
                            "queued",
                            "completed",
                        } and not isinstance(telemetry, dict):
                            raise ValueError("Missing telemetry")
                        if telemetry and (
                            type(telemetry.get("timestamp")) not in (int, float)
                            or not math.isfinite(telemetry["timestamp"])
                            or not -0.25 <= time.time() - telemetry["timestamp"] <= 3
                        ):
                            raise ValueError("Stale telemetry")
                        if result["status"] == "failed":
                            self.driver.abort(item["job"])
                        item.update(result)
                    except Exception:
                        try:
                            self.driver.abort(item["job"])
                        except Exception:
                            pass
                        item.update(
                            status="failed", reason="driver_error_or_stale_telemetry"
                        )

    def call(self, method, args):
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
        with self.lock:
            if method == "hello":
                if (
                    set(args) != {"challenge"}
                    or not isinstance(args["challenge"], str)
                    or len(args["challenge"]) > 100
                ):
                    raise ValueError("Invalid challenge")
                return {
                    "protocol": "kratos.sim.v1",
                    "engine": self.engine,
                    "driver": self.driver.name,
                    "simulation_only": True,
                    "challenge": args["challenge"],
                    "features": [
                        f
                        for f in self.driver.features
                        if f != "navigate" or self.allow_commands
                    ],
                    "warning": "Simulation identity is a configuration claim, not hardware attestation.",
                }
            if method == "telemetry" and hasattr(self.driver, "telemetry"):
                return self.driver.telemetry()
            request_id = args.get("request_id")
            if not isinstance(request_id, str) or not re.fullmatch(
                "[a-f0-9]{32}", request_id
            ):
                raise ValueError("Invalid request_id")
            if method == "navigate":
                if not self.allow_commands or "navigate" not in self.driver.features:
                    raise ValueError("Navigation disabled")
                if set(args) != {"request_id", "spec"}:
                    raise ValueError("Unknown navigation fields")
                plan = preview(args["spec"])
                if plan["distance_m"] > 200:
                    raise ValueError("Route exceeds 200 meters")
                encoded = json.dumps(
                    plan["spec"], sort_keys=True, separators=(",", ":")
                )
                digest = hashlib.sha256(encoded.encode()).hexdigest()
                if request_id in self.jobs:
                    if self.jobs[request_id]["digest"] != digest:
                        raise ValueError("Idempotency conflict")
                    return self._public(request_id)
                if len(self.jobs) >= 128 or any(
                    j["status"] in {"queued", "running"} for j in self.jobs.values()
                ):
                    raise ValueError(
                        "Sidecar busy or job limit reached; restart only after reviewing all outcomes"
                    )
                job = self.driver.start(plan["spec"])
                self.jobs[request_id] = {
                    "job": job,
                    "digest": digest,
                    "status": "running",
                    "deadline": time.monotonic() + min(300, plan["duration_s"] + 30),
                }
                return self._public(request_id)
            if (
                method not in {"status", "abort"}
                or set(args) != {"request_id"}
                or request_id not in self.jobs
            ):
                raise ValueError("Unknown method or job")
            if method == "abort" and self.jobs[request_id]["status"] in {
                "queued",
                "running",
            }:
                self.driver.abort(self.jobs[request_id]["job"])
                self.jobs[request_id].update(
                    status="aborted", reason="operator_abort_requested"
                )
            return self._public(request_id)

    def _public(self, request_id):
        item = self.jobs[request_id]
        return {
            **{k: v for k, v in item.items() if k not in {"job", "deadline", "digest"}},
            "request_id": request_id,
            "driver": self.driver.name,
            "simulation_only": True,
        }


class BridgeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, bridge, token):
        if len(token) < 24:
            raise ValueError("Bridge token must contain at least 24 characters")
        self.bridge = bridge
        self.token = token
        super().__init__(address, BridgeHandler)

    def server_close(self):
        self.bridge.close()
        super().server_close()


class BridgeHandler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def do_POST(self):
        code = 200
        try:
            if self.path != "/rpc" or not hmac.compare_digest(
                self.headers.get("Authorization", "").encode(),
                ("Bearer " + self.server.token).encode(),
            ):
                code = 401
                raise ValueError("Unauthorized")
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 131072:
                raise ValueError("Invalid request size")
            body = json.loads(self.rfile.read(length))
            if (
                not isinstance(body, dict)
                or set(body) != {"protocol", "method", "arguments"}
                or body["protocol"] != "kratos.sim.v1"
            ):
                raise ValueError("Invalid protocol")
            if not isinstance(body["method"], str):
                raise ValueError("Invalid method")
            result = self.server.bridge.call(body["method"], body["arguments"])
        except Exception:
            if code == 200:
                code = 400
            result = {
                "error": "Request rejected; inspect bridge configuration, job state and input"
            }
        data = json.dumps(result, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Isolated simulation sidecar; not a hardware controller"
    )
    parser.add_argument(
        "--engine",
        choices=["airsim", "nav2", "px4_sitl", "ardupilot_sitl"],
        required=True,
    )
    parser.add_argument("--driver", choices=["mock", "native"], default="mock")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument(
        "--data-dir", type=Path, default=Path.home() / ".kratos-sidecar"
    )
    parser.add_argument("--allow-simulation-commands", action="store_true")
    args = parser.parse_args(argv)
    from .drivers import AirSimDriver, MockDriver, Nav2Driver, TelemetryOnlyDriver

    if args.driver == "native" and os.environ.get("KRATOS_SIM_ISOLATED") != "1":
        parser.error(
            "Native drivers require KRATOS_SIM_ISOLATED=1 and operator-verified container isolation"
        )
    token = os.environ.get("KRATOS_BRIDGE_TOKEN", "")
    if len(token) < 24:
        parser.error(
            "Set KRATOS_BRIDGE_TOKEN to a random token of at least 24 characters"
        )
    if args.driver == "mock":
        driver = MockDriver(args.data_dir)
    elif args.engine == "airsim":
        driver = AirSimDriver()
    elif args.engine == "nav2":
        driver = Nav2Driver()
    else:
        driver = TelemetryOnlyDriver(args.engine)
    bridge = SimulationBridge(args.engine, driver, args.allow_simulation_commands)
    server = BridgeHTTPServer(("127.0.0.1", args.port), bridge, token)
    print(
        f"{args.engine} {driver.name} sidecar on loopback:{args.port}; commands={args.allow_simulation_commands}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
