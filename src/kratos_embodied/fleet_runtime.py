"""Persistent, synchronized fleet execution in the shared point-agent grid model."""

from __future__ import annotations

import json
import uuid

from .fleet import plan_fleet, validate_fleet
from .missions import MissionStore, utcnow


class FleetRuntime:
    def __init__(self, store: MissionStore):
        self.store = store
        with store.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS fleet_runs (id TEXT PRIMARY KEY, state TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS fleet_events (id TEXT, seq INTEGER, snapshot TEXT, PRIMARY KEY(id,seq))"
            )

    def _save(self, state):
        old = state["sequence"]
        state["sequence"] += 1
        state["updated_at"] = utcnow()
        data = json.dumps(state, allow_nan=False)
        with self.store.connect() as db:
            if old == 0:
                db.execute("INSERT INTO fleet_runs VALUES (?,?)", (state["id"], data))
            elif (
                db.execute(
                    "UPDATE fleet_runs SET state=? WHERE id=? AND json_extract(state,'$.sequence')=?",
                    (data, state["id"], old),
                ).rowcount
                != 1
            ):
                raise ValueError("Fleet changed concurrently")
            db.execute(
                "INSERT INTO fleet_events VALUES (?,?,?)",
                (state["id"], state["sequence"], data),
            )
        return state

    def create(self, spec):
        schedule = plan_fleet(spec)
        if not schedule["ok"]:
            raise ValueError(schedule["reason"])
        with self.store.lock:
            if len(self.active()) >= 8:
                raise ValueError("At most eight active fleet runs")
            return self._save(
                {
                    "id": uuid.uuid4().hex,
                    "sequence": 0,
                    "status": "queued",
                    "tick": 0,
                    "executed_ticks": 0,
                    "replans": 0,
                    "schedule": schedule,
                    "positions": {a["id"]: a["start"] for a in schedule["agents"]},
                    "fault": None,
                    "simulation_only": True,
                    "backend": "builtin_fleet",
                    "created_at": utcnow(),
                }
            )

    def get(self, run_id):
        with self.store.connect() as db:
            row = db.execute(
                "SELECT state FROM fleet_runs WHERE id=?", (run_id,)
            ).fetchone()
        if row is None:
            raise ValueError("Unknown fleet run")
        return json.loads(row[0])

    def list(self):
        with self.store.connect() as db:
            rows = db.execute(
                "SELECT state FROM fleet_runs ORDER BY rowid DESC LIMIT 100"
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def control(self, run_id, action):
        with self.store.lock:
            state = self.get(run_id)
            status = state["status"]
            if action == "abort" and status not in {"completed", "failed", "aborted"}:
                state["status"] = "aborted"
            elif action == "start" and status == "queued":
                state["status"] = "running"
            elif action == "pause" and status == "running":
                state["status"] = "paused"
            elif action == "acknowledge" and status == "paused" and state["fault"]:
                state["fault"] = None
            elif action == "resume" and status == "paused" and state["fault"] is None:
                state["status"] = "running"
            else:
                raise ValueError(
                    "Illegal fleet transition; unresolved faults must be acknowledged before resume"
                )
            return self._save(state)

    def step(self, run_id, count=1):
        if type(count) is not int or not 1 <= count <= 256:
            raise ValueError("count must be 1–256")
        with self.store.lock:
            state = self.get(run_id)
            if not validate_fleet(
                state["schedule"]["spec"], state["schedule"]["agents"]
            )["valid"]:
                raise ValueError("Stored schedule invalid")
            for _ in range(count):
                if state["status"] != "running":
                    break
                state["executed_ticks"] = state.get("executed_ticks", 0) + 1
                state["tick"] = min(
                    state["tick"] + 1, state["schedule"]["makespan_ticks"]
                )
                state["positions"] = {
                    a["id"]: a["path"][min(state["tick"], len(a["path"]) - 1)]
                    for a in state["schedule"]["agents"]
                }
                if state["tick"] == state["schedule"]["makespan_ticks"]:
                    state["status"] = "completed"
                self._save(state)
            return state

    def fault(self, run_id, kind):
        if kind not in {"delay", "telemetry_loss", "collision"}:
            raise ValueError("Unsupported simulated fault")
        with self.store.lock:
            state = self.get(run_id)
            if state["status"] != "running":
                raise ValueError("Only running fleets accept fault injection")
            state.update(
                status="failed" if kind == "collision" else "paused", fault=kind
            )
            return self._save(state)

    def replan(self, run_id, obstacles):
        with self.store.lock:
            state = self.get(run_id)
            if state["status"] != "paused":
                raise ValueError("Pause the entire fleet before replanning")
            spec = {
                **state["schedule"]["spec"],
                "obstacles": obstacles,
                "agents": [
                    {**a, "start": state["positions"][a["id"]]}
                    for a in state["schedule"]["spec"]["agents"]
                ],
            }
            schedule = plan_fleet(spec)
            if not schedule["ok"]:
                raise ValueError(schedule["reason"])
            state.update(
                schedule=schedule,
                tick=0,
                fault=None,
                replans=state.get("replans", 0) + 1,
            )
            return self._save(state)

    def active(self):
        with self.store.connect() as db:
            rows = db.execute(
                "SELECT state FROM fleet_runs WHERE json_extract(state,'$.status') NOT IN ('completed','aborted','failed')"
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def recover(self):
        for state in self.active():
            if state["status"] == "running":
                self.control(state["id"], "pause")

    def stop_all(self):
        stopped = []
        for state in self.active():
            if state["status"] not in {"completed", "aborted", "failed"}:
                self.control(state["id"], "abort")
                stopped.append(state["id"])
        return {"aborted": stopped, "scope": "builtin_fleet_only"}

    def events(self, run_id, after=0):
        self.get(run_id)
        if type(after) is not int or after < 0:
            raise ValueError("after must be nonnegative")
        with self.store.connect() as db:
            rows = db.execute(
                "SELECT snapshot FROM fleet_events WHERE id=? AND seq>? ORDER BY seq LIMIT 100",
                (run_id, after),
            ).fetchall()
        return [json.loads(r[0]) for r in rows]
