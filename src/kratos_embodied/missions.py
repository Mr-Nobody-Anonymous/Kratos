"""Validated, persistent, simulation-only mission execution. No hardware or shell access."""

from __future__ import annotations

import heapq
import json
import math
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TERMINAL = {"completed", "aborted", "failed"}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def finite(value: Any, name: str, low: float, high: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{name} must be a finite number between {low} and {high}")
    return float(value)


def point(value: Any, width: int, height: int) -> tuple[int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("A grid point must contain x and y")
    x, y = value
    finite(x, "x", 0, width - 1)
    finite(y, "y", 0, height - 1)
    if int(x) != x or int(y) != y:
        raise ValueError("Grid coordinates must be integers")
    return int(x), int(y)


def astar(
    start: tuple[int, int],
    goal: tuple[int, int],
    width: int,
    height: int,
    obstacles: set[tuple[int, int]],
) -> list[list[int]]:
    """Bounded four-neighbor shortest path: entire route, not just destination checks."""
    if start in obstacles or goal in obstacles:
        raise ValueError("Start and goal must not be blocked")
    frontier = [(0, start)]
    previous: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
    costs = {start: 0}
    while frontier:
        _, current = heapq.heappop(frontier)
        if current == goal:
            path = []
            cursor: tuple[int, int] | None = goal
            while cursor is not None:
                path.append(list(cursor))
                cursor = previous[cursor]
            return path[::-1]
        for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            nxt = current[0] + dx, current[1] + dy
            if not (0 <= nxt[0] < width and 0 <= nxt[1] < height) or nxt in obstacles:
                continue
            cost = costs[current] + 1
            if cost < costs.get(nxt, math.inf):
                costs[nxt] = cost
                previous[nxt] = current
                priority = cost + abs(nxt[0] - goal[0]) + abs(nxt[1] - goal[1])
                heapq.heappush(frontier, (priority, nxt))
    raise ValueError("No collision-free route exists")


def inflate_obstacles(
    width: int, height: int, obstacles: set[tuple[int, int]], radius: int = 0
) -> set[tuple[int, int]]:
    """Conservative square clearance, including the grid boundary. Not Nav2's cost decay."""
    blocked = set(obstacles)
    if radius:
        for x, y in obstacles:
            blocked.update(
                (xx, yy)
                for xx in range(max(0, x - radius), min(width, x + radius + 1))
                for yy in range(max(0, y - radius), min(height, y + radius + 1))
            )
        blocked.update(
            (x, y)
            for x in range(width)
            for y in range(height)
            if x < radius or y < radius or x >= width - radius or y >= height - radius
        )
    return blocked


@dataclass(frozen=True)
class GridMission:
    name: str
    width: int
    height: int
    start: tuple[int, int]
    waypoints: tuple[tuple[int, int], ...]
    obstacles: frozenset[tuple[int, int]]
    battery: float
    reserve: float
    velocity: float
    clearance_cells: int = 0

    @property
    def blocked(self) -> set[tuple[int, int]]:
        return inflate_obstacles(
            self.width, self.height, set(self.obstacles), self.clearance_cells
        )

    @classmethod
    def parse(cls, raw: dict[str, Any]) -> "GridMission":
        if not isinstance(raw, dict):
            raise ValueError("Mission must be a JSON object")
        allowed = {
            "name",
            "width",
            "height",
            "start",
            "waypoints",
            "obstacles",
            "battery",
            "reserve",
            "velocity_mps",
            "backend",
            "frame",
            "clearance_cells",
        }
        if set(raw) - allowed:
            raise ValueError(
                "Unknown mission fields: " + ", ".join(sorted(set(raw) - allowed))
            )
        if (
            raw.get("backend", "builtin_grid") != "builtin_grid"
            or raw.get("frame", "grid_enu_m") != "grid_enu_m"
        ):
            raise ValueError(
                "Only the isolated builtin_grid backend and grid_enu_m frame are supported"
            )
        width, height = raw.get("width", 20), raw.get("height", 16)
        for name, value in (("width", width), ("height", height)):
            finite(value, name, 2, 64)
            if int(value) != value:
                raise ValueError("Grid dimensions must be integers")
        width, height = int(width), int(height)
        name = raw.get("name", "Inspection simulation")
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise ValueError("Mission name must contain 1–200 characters")
        obs = raw.get("obstacles", [])
        goals = raw.get("waypoints", [[width - 2, height - 2]])
        if not isinstance(obs, list) or len(obs) > 4096:
            raise ValueError("At most 4096 obstacle cells allowed")
        if not isinstance(goals, list) or not 1 <= len(goals) <= 32:
            raise ValueError("Provide 1–32 waypoints")
        start = point(raw.get("start", [1, 1]), width, height)
        obstacles = frozenset(point(p, width, height) for p in obs)
        waypoints = tuple(point(p, width, height) for p in goals)
        radius = raw.get("clearance_cells", 0)
        finite(radius, "clearance_cells", 0, 3)
        if int(radius) != radius:
            raise ValueError("clearance_cells must be an integer")
        blocked = inflate_obstacles(width, height, set(obstacles), int(radius))
        if start in blocked or any(p in blocked for p in waypoints):
            raise ValueError(
                "Start and waypoints must be outside obstacles and clearance zones"
            )
        return cls(
            name.strip(),
            width,
            height,
            start,
            waypoints,
            obstacles,
            finite(raw.get("battery", 100), "battery", 1, 100),
            finite(raw.get("reserve", 15), "reserve", 5, 50),
            finite(raw.get("velocity_mps", 1), "velocity_mps", 0.1, 2),
            int(radius),
        )

    def document(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "start": list(self.start),
            "waypoints": [list(p) for p in self.waypoints],
            "obstacles": [list(p) for p in sorted(self.obstacles)],
            "battery": self.battery,
            "reserve": self.reserve,
            "velocity_mps": self.velocity,
            "backend": "builtin_grid",
            "frame": "grid_enu_m",
            "clearance_cells": self.clearance_cells,
        }


def preview(raw: dict[str, Any]) -> dict[str, Any]:
    mission = GridMission.parse(raw)
    blocked = mission.blocked
    route = [list(mission.start)]
    cursor = mission.start
    for waypoint in mission.waypoints:
        segment = astar(cursor, waypoint, mission.width, mission.height, blocked)
        route.extend(segment[1:])
        cursor = waypoint
        if len(route) > 4096:
            raise ValueError("Mission exceeds 4096 simulated movement steps")
    return_route = astar(cursor, mission.start, mission.width, mission.height, blocked)
    distance = len(route) - 1
    return {
        "spec": mission.document(),
        "route": route,
        "distance_m": distance,
        "duration_s": distance / mission.velocity,
        "estimated_battery_cost": round((distance + len(return_route) - 1) * 0.35, 2),
        "simulation_only": True,
        "planner": "four_neighbor_astar",
        "inflated_obstacles": [
            list(p) for p in sorted(blocked - set(mission.obstacles))
        ],
    }


def intent_template(text: str) -> dict[str, Any]:
    """Explicit deterministic template, not an LLM or a general language interpreter."""
    if not isinstance(text, str) or not text.strip() or len(text) > 200:
        raise ValueError("Intent must contain 1–200 characters")
    if any(word in text.lower() for word in ("survey", "patrol", "perimeter")):
        waypoints = [[17, 2], [17, 13], [2, 13], [1, 1]]
        template = "perimeter_survey"
    else:
        waypoints = [[16, 12], [1, 1]]
        template = "inspection_round_trip"
    spec = GridMission.parse(
        {
            "name": text,
            "waypoints": waypoints,
            "obstacles": [[9, y] for y in range(2, 13) if y != 7],
        }
    ).document()
    return {
        "template": template,
        "requires_review": True,
        "interpreter": "deterministic_keyword_template",
        "spec": spec,
        "preview": preview(spec),
    }


class MissionStore:
    """Atomic state + append-only snapshots. SQLite is local, not a command transport."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS missions (id TEXT PRIMARY KEY, updated TEXT NOT NULL, state TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS events (mission_id TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL, at TEXT NOT NULL, snapshot TEXT NOT NULL, PRIMARY KEY(mission_id, seq))"
            )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def _save(self, state: dict[str, Any], kind: str) -> dict[str, Any]:
        state["updated_at"] = utcnow()
        state["sequence"] += 1
        encoded = json.dumps(state, allow_nan=False)
        # Large immutable maps/routes are logged only at creation or route changes.
        snapshot = (
            state
            if kind in {"created", "low_battery_return", "replanned"}
            else {k: v for k, v in state.items() if k not in {"spec", "route"}}
        )
        with self.connect() as db:
            if state["sequence"] == 1:
                db.execute(
                    "INSERT INTO missions VALUES (?, ?, ?)",
                    (state["id"], state["updated_at"], encoded),
                )
            else:
                changed = db.execute(
                    "UPDATE missions SET updated=?, state=? WHERE id=? AND json_extract(state, '$.sequence')=?",
                    (state["updated_at"], encoded, state["id"], state["sequence"] - 1),
                ).rowcount
                if changed != 1:
                    raise ValueError(
                        "Mission changed concurrently; reload state and retry"
                    )
            db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?)",
                (
                    state["id"],
                    state["sequence"],
                    kind,
                    state["updated_at"],
                    json.dumps(snapshot, allow_nan=False),
                ),
            )
        return state

    def create(self, raw: dict[str, Any]) -> dict[str, Any]:
        plan = preview(raw)
        state = {
            "id": uuid.uuid4().hex,
            "status": "queued",
            "spec": plan["spec"],
            "route": plan["route"],
            "position": plan["spec"]["start"],
            "route_index": 0,
            "waypoint_index": 0,
            "battery": plan["spec"]["battery"],
            "distance_m": 0,
            "elapsed_s": 0,
            "returning": False,
            "outcome": None,
            "backend": "builtin_grid",
            "simulation_only": True,
            "sequence": 0,
            "created_at": utcnow(),
            "telemetry": {
                "source": "builtin_grid",
                "connected": True,
                "frame": "grid_enu_m",
            },
        }
        with self.lock:
            if len(self.active()) >= 16:
                raise ValueError("At most 16 active simulation missions are allowed")
            return self._save(state, "created")

    def get(self, mission_id: str) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute(
                "SELECT state FROM missions WHERE id=?", (mission_id,)
            ).fetchone()
        if row is None:
            raise ValueError("Unknown mission")
        return json.loads(row[0])

    def list(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT state FROM missions ORDER BY updated DESC LIMIT 100"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def control(self, mission_id: str, action: str) -> dict[str, Any]:
        with self.lock:
            state = self.get(mission_id)
            status = state["status"]
            if action == "abort" and status not in TERMINAL:
                state.update(status="aborted", outcome="operator_abort")
            elif action == "start" and status == "queued":
                state["status"] = "running"
            elif action == "pause" and status == "running":
                state["status"] = "paused"
            elif action == "resume" and status == "paused":
                state["status"] = "running"
            else:
                raise ValueError(f"Cannot {action} a {status} mission")
            return self._save(state, action)

    def step(self, mission_id: str, count: int = 1) -> dict[str, Any]:
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 1 <= count <= 5000
        ):
            raise ValueError("step count must be an integer between 1 and 5000")
        with self.lock:
            state = self.get(mission_id)
            blocked = GridMission.parse(state["spec"]).blocked
            for _ in range(count):
                if state["status"] != "running":
                    break
                spec = state["spec"]
                if not state["returning"]:
                    cursor = state.get("waypoint_index", 0)
                    while (
                        cursor < len(spec["waypoints"])
                        and state["position"] == spec["waypoints"][cursor]
                    ):
                        cursor += 1
                    state["waypoint_index"] = cursor
                if state["route_index"] == len(state["route"]) - 1:
                    state.update(
                        status="completed",
                        outcome="returned_to_base"
                        if state["returning"]
                        else "waypoints_reached",
                    )
                    self._save(state, "completed")
                    break
                base_path = astar(
                    tuple(state["position"]),
                    tuple(spec["start"]),
                    spec["width"],
                    spec["height"],
                    blocked,
                )
                # Reserve covers the return path as well as an operator-configured floor.
                if (
                    not state["returning"]
                    and state["battery"]
                    <= spec["reserve"] + (len(base_path) + 1) * 0.35
                ):
                    state.update(returning=True, route=base_path, route_index=0)
                    self._save(state, "low_battery_return")
                    if len(base_path) == 1:
                        state.update(status="completed", outcome="returned_to_base")
                        self._save(state, "completed")
                        break
                if state["battery"] < 0.35:
                    state.update(status="failed", outcome="battery_exhausted")
                    self._save(state, "failed")
                    break
                state["route_index"] += 1
                state["position"] = state["route"][state["route_index"]]
                state["battery"] = round(state["battery"] - 0.35, 4)
                state["distance_m"] += 1
                state["elapsed_s"] = round(
                    state["elapsed_s"] + 1 / spec["velocity_mps"], 4
                )
                state["telemetry"]["timestamp"] = utcnow()
                self._save(state, "telemetry")
            return state

    def replan(self, mission_id: str, obstacles: list[list[int]]) -> dict[str, Any]:
        """Apply an obstacle-map revision only while paused, preserving an auditable route change."""
        with self.lock:
            state = self.get(mission_id)
            if state["status"] != "paused":
                raise ValueError("Pause the mission before changing its obstacle map")
            mission = GridMission.parse({**state["spec"], "obstacles": obstacles})
            blocked = mission.blocked
            current = tuple(state["position"])
            # Check the return route even when the remaining inspection route is reachable.
            astar(current, mission.start, mission.width, mission.height, blocked)
            goals = (
                (mission.start,)
                if state["returning"]
                else mission.waypoints[state.get("waypoint_index", 0) :]
            )
            route = [list(current)]
            for goal in goals:
                segment = astar(
                    tuple(route[-1]), goal, mission.width, mission.height, blocked
                )
                route.extend(segment[1:])
                if len(route) > 4096:
                    raise ValueError("Replanned route exceeds 4096 steps")
            state.update(spec=mission.document(), route=route, route_index=0)
            return self._save(state, "replanned")

    def events(
        self, mission_id: str, after: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]:
        self.get(mission_id)
        if (
            not isinstance(after, int)
            or after < 0
            or not isinstance(limit, int)
            or not 1 <= limit <= 1000
        ):
            raise ValueError("after must be nonnegative and limit must be 1–1000")
        with self.connect() as db:
            rows = db.execute(
                "SELECT seq, kind, at, snapshot FROM events WHERE mission_id=? AND seq>? ORDER BY seq LIMIT ?",
                (mission_id, after, limit),
            ).fetchall()
        return [
            {"sequence": r[0], "kind": r[1], "at": r[2], "state": json.loads(r[3])}
            for r in rows
        ]

    def replay(self, mission_id: str, sequence: int | None = None) -> dict[str, Any]:
        self.get(mission_id)
        with self.connect() as db:
            row = db.execute(
                "SELECT snapshot FROM events WHERE mission_id=? AND seq<=? ORDER BY seq DESC LIMIT 1",
                (mission_id, sequence if sequence is not None else 2**31),
            ).fetchone()
        if row is None:
            raise ValueError("No event at this sequence")
        snapshot = json.loads(row[0])
        if "route" not in snapshot:
            with self.connect() as db:
                base = db.execute(
                    "SELECT snapshot FROM events WHERE mission_id=? AND seq<=? AND json_type(snapshot, '$.route') IS NOT NULL ORDER BY seq DESC LIMIT 1",
                    (mission_id, snapshot["sequence"]),
                ).fetchone()
            original = json.loads(base[0])
            snapshot = {
                "spec": original["spec"],
                "route": original["route"],
                **snapshot,
            }
        return {"read_only": True, "state": snapshot}

    def recover(self) -> None:
        """Never silently resume interrupted missions on server startup."""
        with self.lock:
            for state in self.active():
                if state["status"] == "running":
                    state["status"] = "paused"
                    self._save(state, "restart_paused")

    def active(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT state FROM missions WHERE json_extract(state, '$.status') NOT IN ('completed', 'aborted', 'failed')"
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def emergency_stop(self) -> dict[str, Any]:
        stopped = []
        with self.lock:
            for state in self.active():
                if state["status"] not in TERMINAL:
                    stopped.append(self.control(state["id"], "abort")["id"])
        return {"aborted": stopped, "scope": "builtin_grid_only"}

    def benchmark(self, specs: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(specs, list) or not 1 <= len(specs) <= 16:
            raise ValueError("Provide 1–16 benchmark missions")
        results = []
        for raw in specs:
            try:
                p = preview(raw)
                results.append(
                    {
                        "name": p["spec"]["name"],
                        "reachable": True,
                        "distance_m": p["distance_m"],
                        "duration_s": p["duration_s"],
                        "estimated_battery_cost": p["estimated_battery_cost"],
                    }
                )
            except ValueError as exc:
                results.append({"reachable": False, "error": str(exc)})
        return {"backend": "builtin_grid", "results": results, "executed": False}
