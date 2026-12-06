"""Bounded cooperative grid scheduling for warehouse experiments, never actuator control."""

from __future__ import annotations

import heapq
import re
from typing import Any

from .missions import GridMission, astar, finite, point


def parse_fleet(raw: dict[str, Any]) -> tuple[GridMission, list[dict[str, Any]], int]:
    if not isinstance(raw, dict) or set(raw) - {
        "width",
        "height",
        "obstacles",
        "clearance_cells",
        "agents",
        "horizon",
    }:
        raise ValueError(
            "Expected a fleet grid, agents and optional horizon/clearance_cells"
        )
    agents = raw.get("agents")
    if not isinstance(agents, list) or not 1 <= len(agents) <= 8:
        raise ValueError("Provide 1–8 fleet agents")
    width, height = raw.get("width", 12), raw.get("height", 12)
    finite(width, "width", 2, 32)
    finite(height, "height", 2, 32)
    horizon = raw.get("horizon", 128)
    finite(horizon, "horizon", 1, 256)
    if int(horizon) != horizon:
        raise ValueError("horizon must be an integer")
    parsed = []
    for agent in agents:
        if not isinstance(agent, dict) or set(agent) != {"id", "start", "goal"}:
            raise ValueError("Each agent needs exactly id, start and goal")
        if not isinstance(agent["id"], str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,40}", agent["id"]
        ):
            raise ValueError(
                "Agent ids must contain 1–40 letters, digits, dashes or underscores"
            )
        start, goal = (
            point(agent["start"], int(width), int(height)),
            point(agent["goal"], int(width), int(height)),
        )
        parsed.append({"id": agent["id"], "start": list(start), "goal": list(goal)})
    if (
        len({a["id"] for a in parsed}) != len(parsed)
        or len({tuple(a["start"]) for a in parsed}) != len(parsed)
        or len({tuple(a["goal"]) for a in parsed}) != len(parsed)
    ):
        raise ValueError(
            "Agent ids, starts and goals must each be unique (stay-at-goal semantics)"
        )
    grid = GridMission.parse(
        {
            "width": width,
            "height": height,
            "start": parsed[0]["start"],
            "waypoints": [a["goal"] for a in parsed],
            "obstacles": raw.get("obstacles", []),
            "clearance_cells": raw.get("clearance_cells", 0),
        }
    )
    if any(tuple(a["start"]) in grid.blocked for a in parsed):
        raise ValueError("Agent start lies inside an obstacle or clearance zone")
    return grid, parsed, int(horizon)


def validate_fleet(raw: dict[str, Any], paths: list[dict[str, Any]]) -> dict[str, Any]:
    """Independent motion/conflict oracle. Does not use the planner's reservation table."""
    grid, agents, horizon = parse_fleet(raw)
    expected = {a["id"]: a for a in agents}
    if not isinstance(paths, list) or len(paths) != len(agents):
        raise ValueError("Supply one path per agent")
    normalized = {}
    blocked = grid.blocked
    errors = []
    for item in paths:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or item["id"] not in expected
            or item["id"] in normalized
        ):
            raise ValueError("Missing, duplicate or unknown agent id")
        route = item.get("path")
        if not isinstance(route, list) or not 1 <= len(route) <= horizon + 1:
            raise ValueError("Path exceeds the horizon or is empty")
        route = [point(p, grid.width, grid.height) for p in route]
        agent = expected[item["id"]]
        if list(route[0]) != agent["start"] or list(route[-1]) != agent["goal"]:
            errors.append({"kind": "endpoint", "agent": item["id"]})
        if any(p in blocked for p in route):
            errors.append({"kind": "obstacle", "agent": item["id"]})
        if any(
            abs(a[0] - b[0]) + abs(a[1] - b[1]) > 1 for a, b in zip(route, route[1:])
        ):
            errors.append({"kind": "illegal_move", "agent": item["id"]})
        normalized[item["id"]] = route
    makespan = max(len(p) - 1 for p in normalized.values())
    ids = list(normalized)
    for tick in range(makespan + 1):
        occupied = {}
        for agent_id, route in normalized.items():
            cell = route[min(tick, len(route) - 1)]
            if cell in occupied:
                errors.append(
                    {
                        "kind": "vertex",
                        "tick": tick,
                        "agents": [occupied[cell], agent_id],
                        "cell": list(cell),
                    }
                )
            occupied[cell] = agent_id
        if tick:
            for i, aid in enumerate(ids):
                a = normalized[aid]
                a0, a1 = a[min(tick - 1, len(a) - 1)], a[min(tick, len(a) - 1)]
                for bid in ids[i + 1 :]:
                    b = normalized[bid]
                    b0, b1 = b[min(tick - 1, len(b) - 1)], b[min(tick, len(b) - 1)]
                    if a0 == b1 and a1 == b0 and a0 != a1:
                        errors.append(
                            {"kind": "swap", "tick": tick, "agents": [aid, bid]}
                        )
    return {
        "valid": not errors,
        "conflict_count": len(errors),
        "errors": errors[:50],
        "makespan_ticks": makespan,
        "goal_policy": "stay_at_goal",
        "following_allowed": True,
        "model": "point_agents_discrete_grid",
    }


def _space_time_route(agent, grid, horizon, vertices, edges, budget):
    start, goal = tuple(agent["start"]), tuple(agent["goal"])
    blocked = grid.blocked
    initial = (*start, 0)
    frontier = [(abs(start[0] - goal[0]) + abs(start[1] - goal[1]), 0, initial)]
    previous = {initial: None}
    while frontier:
        _, _, state = heapq.heappop(frontier)
        budget[0] -= 1
        if budget[0] < 0:
            return None
        x, y, tick = state
        if (x, y) == goal and all(
            (*goal, t) not in vertices for t in range(tick, horizon + 1)
        ):
            route = []
            while state is not None:
                route.append([state[0], state[1]])
                state = previous[state]
            return route[::-1]
        if tick == horizon:
            continue
        for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1), (0, 0)):
            nxt = x + dx, y + dy
            successor = (*nxt, tick + 1)
            if (
                not (0 <= nxt[0] < grid.width and 0 <= nxt[1] < grid.height)
                or nxt in blocked
            ):
                continue
            if (
                successor in vertices
                or (nxt, (x, y), tick) in edges
                or successor in previous
            ):
                continue
            previous[successor] = (x, y, tick)
            heuristic = abs(nxt[0] - goal[0]) + abs(nxt[1] - goal[1])
            heapq.heappush(frontier, (tick + 1 + heuristic, tick + 1, successor))
    return None


def plan_fleet(raw: dict[str, Any]) -> dict[str, Any]:
    grid, agents, horizon = parse_fleet(raw)
    base = {
        "simulation_only": True,
        "execution": "offline_schedule_only",
        "spec": {
            "width": grid.width,
            "height": grid.height,
            "obstacles": [list(p) for p in sorted(grid.obstacles)],
            "clearance_cells": grid.clearance_cells,
            "agents": agents,
            "horizon": horizon,
        },
        "planner": "bounded_prioritized_space_time_astar",
        "horizon": horizon,
        "limitations": [
            "Not complete or globally optimal; bounded priority retries can fail on solvable instances",
            "Point agents; discrete synchronized ticks; no dynamics, battery, communications or hardware control",
            "No coupling to independently running single-robot missions",
        ],
    }
    distances = {}
    for a in agents:
        try:
            distances[a["id"]] = (
                len(
                    astar(
                        tuple(a["start"]),
                        tuple(a["goal"]),
                        grid.width,
                        grid.height,
                        grid.blocked,
                    )
                )
                - 1
            )
        except ValueError:
            return {
                **base,
                "ok": False,
                "reason": "An agent's goal is disconnected",
                "agents": [],
            }
    by_distance = sorted(agents, key=lambda a: -distances[a["id"]])
    orders = [agents, by_distance, list(reversed(agents)), agents[1:] + agents[:1]]
    budget = [120000]
    for attempt, order in enumerate(orders, 1):
        vertices, edges, planned = set(), set(), []
        for agent in order:
            route = _space_time_route(agent, grid, horizon, vertices, edges, budget)
            if route is None:
                break
            for tick in range(horizon + 1):
                p = tuple(route[min(tick, len(route) - 1)])
                vertices.add((*p, tick))
                if tick < horizon:
                    nxt = tuple(route[min(tick + 1, len(route) - 1)])
                    edges.add((p, nxt, tick))
            moves = sum(a != b for a, b in zip(route, route[1:]))
            planned.append(
                {
                    **agent,
                    "path": route,
                    "moves": moves,
                    "waits": len(route) - 1 - moves,
                    "arrival_tick": len(route) - 1,
                }
            )
        else:
            validation = validate_fleet(raw, planned)
            if not validation["valid"]:
                raise ValueError(
                    "Internal fleet validation failed; refusing to return a schedule"
                )
            return {
                **base,
                "ok": True,
                "agents": planned,
                "validation": validation,
                "attempts": attempt,
                "priority_order": [a["id"] for a in order],
                "expanded_states": 120000 - budget[0],
                "makespan_ticks": validation["makespan_ticks"],
                "sum_of_arrival_ticks": sum(a["arrival_tick"] for a in planned),
                "total_distance_cells": sum(a["moves"] for a in planned),
            }
        if budget[0] < 0:
            break
    return {
        **base,
        "ok": False,
        "agents": [],
        "reason": "No schedule found within the horizon, priority retries and 120000-state budget",
        "expanded_states": min(120000, 120000 - budget[0]),
    }


def fleet_demo() -> dict[str, Any]:
    return {
        "width": 12,
        "height": 12,
        "horizon": 96,
        "clearance_cells": 0,
        "obstacles": [[5, y] for y in range(2, 10) if y != 6],
        "agents": [
            {"id": "robot-a", "start": [1, 1], "goal": [10, 10]},
            {"id": "robot-b", "start": [10, 1], "goal": [1, 10]},
            {"id": "robot-c", "start": [1, 10], "goal": [10, 1]},
            {"id": "robot-d", "start": [10, 10], "goal": [1, 1]},
        ],
    }
