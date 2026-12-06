"""Online SQLite backups and bounded operational status; no destructive restore endpoint."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid


def backup_create(store):
    folder = store.path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    if len(list(folder.glob("*.sqlite3"))) >= 128:
        raise ValueError("Backup limit reached; archive reviewed backups offline")
    target = folder / (uuid.uuid4().hex + ".sqlite3")
    with store.lock, store.connect() as source:
        destination = sqlite3.connect(target)
        try:
            source.backup(destination)
        finally:
            destination.close()
    with sqlite3.connect(target) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    return {
        "file": target.name,
        "integrity": integrity,
        "bytes": target.stat().st_size,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "scope": "mission and fleet SQLite data only; NOT service proposals, models, auth tokens or external simulators",
        "restore": "Stop all controllers before an operator-reviewed offline restore. No destructive restore API is provided.",
    }


def backups(store):
    folder = store.path.parent / "backups"
    return (
        [
            {"file": p.name, "bytes": p.stat().st_size}
            for p in sorted(folder.glob("*.sqlite3"))[:100]
            if not p.is_symlink()
        ]
        if folder.exists()
        else []
    )


def metrics(store):
    with store.connect() as db:
        missions = dict(
            db.execute(
                "SELECT json_extract(state,'$.status'),count(*) FROM missions GROUP BY 1"
            ).fetchall()
        )
        fleets = dict(
            db.execute(
                "SELECT json_extract(state,'$.status'),count(*) FROM fleet_runs GROUP BY 1"
            ).fetchall()
        )
        events = db.execute("SELECT count(*) FROM events").fetchone()[0]
    return {
        "missions_by_status": missions,
        "fleets_by_status": fleets,
        "mission_events": events,
        "simulation_only": True,
        "hardware_supported": False,
        "database_bytes": store.path.stat().st_size,
        "warning": "Local service health metrics, not flight safety or external integration verification",
    }
