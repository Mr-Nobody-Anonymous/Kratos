"""Read-only run analytics and portable exports. Checksums are not signatures."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from typing import Any

from .missions import MissionStore


def mission_report(store: MissionStore, mission_id: str) -> dict[str, Any]:
    with store.lock, store.connect() as db:
        db.execute("BEGIN")
        row = db.execute(
            "SELECT state FROM missions WHERE id=?", (mission_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Unknown mission")
        state = json.loads(row[0])
        events = db.execute(
            "SELECT seq, kind, at, snapshot FROM events WHERE mission_id=? AND seq<=? ORDER BY seq LIMIT 20001",
            (mission_id, state["sequence"]),
        ).fetchall()
    if len(events) > 20000:
        raise ValueError("Report exceeds 20000 events; use paginated events instead")
    digest = hashlib.sha256()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "sequence",
            "event",
            "simulated_seconds",
            "x",
            "y",
            "battery_percent",
            "status",
        ]
    )
    visited = []
    replans = 0
    batteries = []
    initial = None
    for sequence, kind, at, encoded in events:
        snapshot = json.loads(encoded)
        canonical = json.dumps(
            {"sequence": sequence, "kind": kind, "at": at, "state": snapshot},
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        digest.update(canonical.encode())
        digest.update(b"\n")
        if kind == "created":
            initial = snapshot
            visited.append(snapshot["position"])
        replans += int(kind == "replanned")
        batteries.append(snapshot["battery"])
        if kind == "telemetry":
            visited.append(snapshot["position"])
            writer.writerow(
                [
                    sequence,
                    kind,
                    snapshot["elapsed_s"],
                    *snapshot["position"],
                    snapshot["battery"],
                    snapshot["status"],
                ]
            )
    vectors = [
        (b[0] - a[0], b[1] - a[1]) for a, b in zip(visited, visited[1:]) if a != b
    ]
    turns = sum(a != b for a, b in zip(vectors, vectors[1:]))
    obstacles = state["spec"]["obstacles"]
    minimum_clearance = min(
        (math.hypot(p[0] - o[0], p[1] - o[1]) for p in visited for o in obstacles),
        default=None,
    )
    return {
        "format": "kratos.run-report.v1",
        "mission_id": mission_id,
        "simulation_only": True,
        "state": state,
        "spec": state["spec"],
        "actual_path": visited,
        "metrics": {
            "status": state["status"],
            "outcome": state["outcome"],
            "distance_m": state["distance_m"],
            "simulated_seconds": state["elapsed_s"],
            "battery_used_percent": round(
                (initial or state)["battery"] - state["battery"], 4
            ),
            "minimum_battery_percent": min(batteries, default=state["battery"]),
            "turns": turns,
            "unique_cells_visited": len({tuple(p) for p in visited}),
            "replans": replans,
            "minimum_obstacle_center_distance_cells": round(minimum_clearance, 4)
            if minimum_clearance is not None
            else None,
            "initial_planned_distance_cells": len(initial["route"]) - 1
            if initial
            else None,
        },
        "audit": {
            "event_count": len(events),
            "through_sequence": state["sequence"],
            "sha256": digest.hexdigest(),
            "canonicalization": "sorted compact JSON per event followed by newline, UTF-8",
            "warning": "Checksum identifies these stored event records; it is not a signature or proof against a malicious database editor.",
        },
        "telemetry_csv": output.getvalue(),
        "limitations": [
            "Grid simulation only; not measured robot performance",
            "Clearance is to obstacle cell centers on the final map, not a footprint safety certificate",
            "CSV contains movement telemetry only; control events are counted in the audit digest",
        ],
    }
