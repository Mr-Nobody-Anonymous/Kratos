"""Operator-configured local services. No request may supply a network destination."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .missions import preview


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def local_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid service URL") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in {"127.0.0.1", "::1"}
        or not port
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Service URLs must use an explicit loopback IP and port, with no credentials/query/fragment"
        )
    return url.rstrip("/")


def request_json(url: str, body: dict, token: str = "", timeout: float = 15) -> dict:
    local_url(url)
    encoded = json.dumps(body, allow_nan=False).encode()
    if len(encoded) > 131072:
        raise ValueError("Service request exceeds 128 KB")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(url, data=encoded, headers=headers, method="POST")
    try:
        # Neither environment proxies nor redirects may bypass the loopback boundary.
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            request, timeout=timeout
        ) as response:
            data = response.read(262145)
        if len(data) > 262144:
            raise ValueError("Service response exceeds 256 KB")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError("Service response must be an object")
        return result
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        raise ValueError(
            "Local service request failed; inspect the service logs (no automatic retry)"
        ) from exc


class Services:
    """One-use proposal approvals and idempotent sidecar dispatch, with honest unknown outcomes."""

    ENGINES = {"airsim", "nav2", "px4_sitl", "ardupilot_sitl", "scenario"}

    def __init__(self, directory: Path, config: dict | None = None):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "services.sqlite3"
        self.lock = threading.RLock()
        if config is None:
            filename = os.environ.get("KRATOS_SERVICES_FILE")
            if filename:
                path = Path(filename)
                if path.stat().st_size > 32768:
                    raise ValueError("Service configuration too large")
                config = json.loads(path.read_text())
            else:
                config = {}
        if not isinstance(config, dict) or set(config) - {"bridges", "llm"}:
            raise ValueError("Invalid operator service configuration")
        self.config = config
        bridges = config.get("bridges", {})
        if not isinstance(bridges, dict) or set(bridges) - self.ENGINES:
            raise ValueError("Unknown bridge engine")
        for item in list(bridges.values()) + (
            [config["llm"]] if "llm" in config else []
        ):
            if not isinstance(item, dict) or set(item) - {
                "url",
                "token_env",
                "model",
                "allow_commands",
                "isolation",
            }:
                raise ValueError("Invalid service fields")
            local_url(item.get("url"))
            if "token_env" in item and (
                not isinstance(item["token_env"], str)
                or not item["token_env"].startswith("KRATOS_")
            ):
                raise ValueError("Token environment variable must start with KRATOS_")
            if "allow_commands" in item and type(item["allow_commands"]) is not bool:
                raise ValueError("allow_commands must be boolean")
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS proposals (id TEXT PRIMARY KEY, engine TEXT, spec TEXT, digest TEXT, expires REAL, approval TEXT, used INTEGER DEFAULT 0, result TEXT, config_digest TEXT)"
            )
            if "config_digest" not in [
                r[1] for r in db.execute("PRAGMA table_info(proposals)")
            ]:
                db.execute("ALTER TABLE proposals ADD COLUMN config_digest TEXT")

    def status(self) -> dict:
        return {
            "engines": [
                {
                    "engine": name,
                    "configured": name in self.config.get("bridges", {}),
                    "verified_running": False,
                    "hardware_supported": False,
                    "transport": "local_authenticated_sidecar",
                    "native_driver": {
                        "airsim": "optional AirSim RPC driver",
                        "nav2": "optional ROS 2 action driver",
                        "px4_sitl": "MAVSDK telemetry only; motion unsupported",
                        "ardupilot_sitl": "MAVLink telemetry only; motion unsupported",
                        "scenario": "typed civil scenario bridge contract",
                    }[name],
                }
                for name in sorted(self.ENGINES)
            ],
            "llm_configured": "llm" in self.config,
            "network_policy": "operator-configured loopback only; no redirects/proxies",
            "optional_packages": {
                p: importlib.util.find_spec(p) is not None
                for p in ("airsim", "rclpy", "mavsdk", "pymavlink", "ray")
            },
            "warning": "Configuration and remote simulation claims are not proof of isolation or integration testing.",
        }

    def _bridge(self, engine: str) -> dict:
        item = self.config.get("bridges", {}).get(engine)
        if item is None:
            raise ValueError("Bridge not configured by operator")
        return item

    def _call(self, engine: str, method: str, arguments: dict) -> dict:
        item = self._bridge(engine)
        if not os.environ.get(item.get("token_env", ""), ""):
            raise ValueError(
                "Bridge authentication token environment variable is missing"
            )
        return request_json(
            item["url"],
            {"protocol": "kratos.sim.v1", "method": method, "arguments": arguments},
            os.environ.get(item.get("token_env", ""), ""),
        )

    def probe(self, engine: str) -> dict:
        challenge = secrets.token_urlsafe(24)
        response = self._call(engine, "hello", {"challenge": challenge})
        if (
            response.get("protocol") != "kratos.sim.v1"
            or response.get("engine") != engine
            or response.get("simulation_only") is not True
            or response.get("challenge") != challenge
        ):
            raise ValueError(
                "Bridge protocol, engine, simulation claim or challenge mismatch"
            )
        return {
            **response,
            "verification": "authenticated protocol handshake only; operator must verify container isolation",
        }

    def _config_digest(self, engine):
        return hashlib.sha256(
            json.dumps(
                self._bridge(engine), sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()

    def propose(self, engine: str, spec: dict) -> dict:
        self._bridge(engine)
        if engine not in {"airsim", "nav2"}:
            raise ValueError("This engine has no navigation command driver")
        plan = preview(spec)
        if plan["distance_m"] > 200:
            raise ValueError("External simulation route limited to 200 meters")
        encoded = json.dumps(plan["spec"], sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(
            (engine + "\n" + encoded + "\n" + self._config_digest(engine)).encode()
        ).hexdigest()
        proposal_id = secrets.token_hex(16)
        expires = time.time() + 300
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute(
                "INSERT INTO proposals (id,engine,spec,digest,expires,config_digest) VALUES (?,?,?,?,?,?)",
                (
                    proposal_id,
                    engine,
                    encoded,
                    digest,
                    expires,
                    self._config_digest(engine),
                ),
            )
        return {
            "id": proposal_id,
            "engine": engine,
            "digest": digest,
            "expires_at": expires,
            "preview": plan,
            "bridge_profile": {
                k: self._bridge(engine).get(k)
                for k in ("url", "allow_commands", "isolation")
            },
            "requires_operator_approval": True,
            "executed": False,
        }

    def approve(self, proposal_id: str, digest: str) -> dict:
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT digest,expires,used,approval FROM proposals WHERE id=?",
                (proposal_id,),
            ).fetchone()
            if not row or row[0] != digest or row[1] < time.time() or row[2] or row[3]:
                raise ValueError(
                    "Proposal missing, expired, changed or already consumed"
                )
            secret = secrets.token_urlsafe(32)
            db.execute(
                "UPDATE proposals SET approval=? WHERE id=?",
                (hashlib.sha256(secret.encode()).hexdigest(), proposal_id),
            )
        return {
            "id": proposal_id,
            "approval": secret,
            "expires_at": row[1],
            "scope": "one reviewed simulation proposal only",
        }

    def dispatch(self, proposal_id: str, approval: str) -> dict:
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT engine,spec,expires,approval,used,result,config_digest FROM proposals WHERE id=?",
                (proposal_id,),
            ).fetchone()
            if (
                not row
                or row[2] < time.time()
                or row[3] != hashlib.sha256(approval.encode()).hexdigest()
                or row[4]
            ):
                raise ValueError("Approval invalid, expired or already consumed")
            if row[6] != self._config_digest(row[0]):
                raise ValueError("Bridge configuration changed since review")
            item = self._bridge(row[0])
            if (
                item.get("allow_commands") is not True
                or item.get("isolation") != "container_internal_no_devices"
            ):
                raise ValueError(
                    "Simulation command profile/isolation not enabled by operator"
                )
            # Consume before network I/O: a lost acknowledgment must never cause an automatic retry.
            db.execute(
                "UPDATE proposals SET used=1,result=? WHERE id=?",
                (
                    json.dumps(
                        {
                            "status": "unknown",
                            "reason": "dispatch attempted; query sidecar by request_id",
                        }
                    ),
                    proposal_id,
                ),
            )
        try:
            hello = self.probe(row[0])
            if "navigate" not in hello.get("features", []):
                raise ValueError("Bridge does not advertise navigation")
            result = self._call(
                row[0],
                "navigate",
                {"request_id": proposal_id, "spec": json.loads(row[1])},
            )
            if result.get("request_id") != proposal_id or result.get("status") not in {
                "queued",
                "running",
                "completed",
                "failed",
            }:
                raise ValueError("Invalid navigation acknowledgment")
        except ValueError:
            result = {
                "request_id": proposal_id,
                "status": "unknown",
                "reason": "No trustworthy acknowledgment; do not resubmit as a new mission. Query bridge_status.",
            }
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute(
                "UPDATE proposals SET result=? WHERE id=?",
                (json.dumps(result), proposal_id),
            )
        return result

    def command_status(self, proposal_id: str) -> dict:
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT engine,used,result,config_digest FROM proposals WHERE id=?",
                (proposal_id,),
            ).fetchone()
        if not row or not row[1]:
            raise ValueError("No dispatched proposal")
        if row[3] != self._config_digest(row[0]):
            raise ValueError(
                "Bridge configuration changed; reconcile the original endpoint offline"
            )
        return self._call(row[0], "status", {"request_id": proposal_id})

    def abort(self, proposal_id: str) -> dict:
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT engine,used,config_digest FROM proposals WHERE id=?",
                (proposal_id,),
            ).fetchone()
        if not row or not row[1]:
            raise ValueError("No dispatched proposal")
        if row[2] != self._config_digest(row[0]):
            raise ValueError(
                "Bridge configuration changed; reconcile the original endpoint offline"
            )
        return self._call(row[0], "abort", {"request_id": proposal_id})

    def draft_llm(self, text: str) -> dict:
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
            raise ValueError("Intent must contain 1–1000 characters")
        item = self.config.get("llm")
        if not item:
            raise ValueError("No local structured-planning service configured")
        body = {
            "model": item.get("model", "local-planner"),
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": "Return only a JSON grid mission. Fields: name, width and height (2..64), start [x,y], waypoints [[x,y]], obstacles [[x,y]], battery (1..100), reserve (5..50), velocity_mps (0.1..2), clearance_cells (0..3). Coordinates integer and in bounds. No code, tools, URLs, hardware, or extra keys. This is a reviewed simulation draft, never execution.",
                },
                {"role": "user", "content": text},
            ],
        }
        result = request_json(
            item["url"], body, os.environ.get(item.get("token_env", ""), ""), timeout=30
        )
        try:
            content = result["choices"][0]["message"]["content"]
            if not isinstance(content, str) or len(content) > 65536:
                raise ValueError("Invalid content")
            plan = preview(json.loads(content))
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError(
                "Planning service did not return a valid, reachable mission; no mission created"
            ) from exc
        return {
            "spec": plan["spec"],
            "preview": plan,
            "requires_review": True,
            "executed": False,
            "source": "configured_local_language_service",
        }
