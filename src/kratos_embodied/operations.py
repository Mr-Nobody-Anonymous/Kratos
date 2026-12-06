"""Shared, allowlisted operations for CLI, MCP, and the dashboard."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .experiments import batch_evaluate, policy_suggest, run_vendor_rounds, train_policy
from .fleet import fleet_demo, plan_fleet, validate_fleet
from .fleet_runtime import FleetRuntime
from .maintenance import backup_create, backups, metrics
from .maps import MapLibrary, export_map
from .missions import MissionStore, intent_template, preview
from .perception import integrate_scan
from .reports import mission_report
from .services import Services
from .workbench import Workbench

OP_SCHEMAS = {
    "operation_catalog": (
        "List all allowlisted operation schemas; does not grant permission to call them.",
        {},
    ),
    "identity": (
        "Current service principal (HTTP) or trusted local-process context (CLI/MCP).",
        {},
    ),
    "integrations": (
        "Report configured bridges and optional dependencies without claiming verified external systems.",
        {},
    ),
    "bridge_telemetry": (
        "Read telemetry from a configured local sidecar; no autopilot motion commands exist.",
        {"engine": "string"},
    ),
    "bridge_probe": (
        "Authenticate and challenge a configured local simulation sidecar.",
        {"engine": "string"},
    ),
    "bridge_propose": (
        "Create a five-minute, digest-bound simulation navigation proposal; no dispatch.",
        {"engine": "string", "spec": "object"},
    ),
    "bridge_approve": (
        "Admin-only over HTTP: mint a one-use approval for an exact simulation proposal.",
        {"id": "string", "digest": "string"},
    ),
    "bridge_dispatch": (
        "Consume an approval and attempt dispatch at most once; lost acknowledgments remain unknown.",
        {"id": "string", "approval": "string"},
    ),
    "bridge_status": (
        "Query an existing sidecar request; never resubmits a command.",
        {"id": "string"},
    ),
    "bridge_abort": (
        "Request sidecar cancellation; a request is not proof of physical stopping.",
        {"id": "string"},
    ),
    "llm_draft": (
        "Ask an operator-configured local language service for a validated review-only grid draft.",
        {"text": "string"},
    ),
    "perceive_scan": (
        "Integrate a fresh bounded 2D grid-frame lidar scan; preserve unknown space explicitly.",
        {"spec": "object", "scan": "object"},
    ),
    "apply_scan": (
        "Apply detected obstacles only to a paused grid mission via the validated replan path.",
        {"id": "string", "scan": "object"},
    ),
    "train_policy": (
        "Train an actual small synthetic single-agent softmax teaching policy; NOT DroneSwarmGPT weights.",
        {"samples": "integer", "epochs": "integer", "seed": "integer"},
    ),
    "model_suggest": (
        "Get a legal, review-only one-step suggestion from a saved teaching-policy JSON checkpoint.",
        {"model_id": "string", "spec": "object"},
    ),
    "batch_evaluate": (
        "Bounded parallel grid-plan evaluation using two local processes or an explicitly configured Ray cluster.",
        {"specs": "array", "backend": "string", "workers": "integer"},
    ),
    "vendor_rounds": (
        "Opt-in hash-pinned WargamesAI GameRunner for bounded CIVIL tabletop turns only.",
        {"rounds": "array"},
    ),
    "fleet_create": (
        "Create a persistent synchronized shared-grid fleet simulation.",
        {"spec": "object"},
    ),
    "fleet_runs": ("List persistent shared-grid fleet runs.", {}),
    "fleet_run": (
        "Read shared-grid fleet state and synchronized robot positions.",
        {"id": "string"},
    ),
    "fleet_control": (
        "Start, pause, acknowledge a fault, resume or abort a shared-grid fleet.",
        {"id": "string", "action": "string"},
    ),
    "fleet_step": (
        "Atomically advance all robots of a running grid fleet; never individual unsynchronized movement.",
        {"id": "string", "count": "integer"},
    ),
    "fleet_fault": (
        "Inject a simulated delay, telemetry loss or collision; pause/fail the whole fleet.",
        {"id": "string", "kind": "string"},
    ),
    "fleet_replan": (
        "Replan a paused fleet from all current positions around reviewed obstacles; preserve goals and remain paused.",
        {"id": "string", "obstacles": "array"},
    ),
    "fleet_events": (
        "Read a page of persisted fleet snapshots.",
        {"id": "string", "after": "integer"},
    ),
    "metrics": ("Read redacted local service/database counters.", {}),
    "backup_create": (
        "Admin-only over HTTP: online backup of mission/fleet SQLite data; no destructive restore.",
        {},
    ),
    "backups": (
        "List bounded mission/fleet SQLite backup metadata, never credentials.",
        {},
    ),
    "maps": ("List supported saved occupancy maps from bundled robot projects.", {}),
    "load_map": (
        "Conservatively downsample an allowlisted bundled PGM/YAML map into a reviewed simulation draft.",
        {"map_id": "string", "max_side": "integer"},
    ),
    "export_map": (
        "Export a grid's raw obstacles as P2 PGM and Nav2-style metadata; no ROS execution.",
        {"spec": "object"},
    ),
    "fleet_demo": ("Get a four-robot warehouse crossing experiment.", {}),
    "fleet_plan": (
        "Plan bounded collision-checked synchronized grid paths for up to eight point robots. Offline schedules only.",
        {"spec": "object"},
    ),
    "fleet_validate": (
        "Independently check fleet paths for moves, obstacles, vertex collisions and head-on swaps.",
        {"spec": "object", "paths": "array"},
    ),
    "report": (
        "Read run analytics, telemetry CSV and a canonical-event checksum without changing mission state.",
        {"id": "string"},
    ),
    "clone": (
        "Queue a fresh simulation from an existing mission's current map/spec; never starts automatically.",
        {"id": "string"},
    ),
    "replan": (
        "Revise obstacles and recompute the remaining route of a paused builtin simulation.",
        {"id": "string", "obstacles": "array"},
    ),
    "dossier": (
        "Inspect assets from all 20 source projects and assemble an auditable planning dossier. Does not execute vendor code.",
        {"text": "string"},
    ),
    "inspect": (
        "Inspect discovered assets from any of the 20 bundled projects; no execution.",
        {"tool": "string"},
    ),
    "doctor": (
        "Check all 20 source trees and dependency presence; does not verify builds.",
        {},
    ),
    "files": (
        "Find source paths in a bundled repository (read-only).",
        {"tool": "string", "query": "string", "limit": "integer"},
    ),
    "source": (
        "Read a bounded source excerpt and discover Python symbols. Never executes code.",
        {"tool": "string", "path": "string", "start": "integer", "lines": "integer"},
    ),
    "recipe": (
        "Get manual setup guidance for a repository; no shell execution.",
        {"tool": "string"},
    ),
    "intent": (
        "Convert text to an explicitly labeled simulation template for review.",
        {"text": "string"},
    ),
    "preview": (
        "Validate a grid simulation and plan collision-free paths.",
        {"spec": "object"},
    ),
    "create": (
        "Queue a validated simulation-only mission without starting it.",
        {"spec": "object"},
    ),
    "missions": ("List recent persisted simulation missions.", {}),
    "mission": ("Get simulation state and telemetry.", {"id": "string"}),
    "control": (
        "Start, pause, resume, or abort a builtin simulation.",
        {"id": "string", "action": "string"},
    ),
    "step": (
        "Advance a running isolated simulation by bounded steps.",
        {"id": "string", "count": "integer"},
    ),
    "events": (
        "Read paginated simulation event snapshots.",
        {"id": "string", "after": "integer", "limit": "integer"},
    ),
    "replay": (
        "Read a historical simulation snapshot without changing state.",
        {"id": "string", "sequence": "integer"},
    ),
    "emergency_stop": (
        "Abort all builtin simulations only. Does not control external hardware.",
        {},
    ),
    "benchmark": (
        "Compare up to 16 grid plans without executing them.",
        {"specs": "array"},
    ),
}
REQUIRED = {
    "fleet_replan": ["id", "obstacles"],
    "bridge_telemetry": ["engine"],
    "bridge_probe": ["engine"],
    "bridge_propose": ["engine", "spec"],
    "bridge_approve": ["id", "digest"],
    "bridge_dispatch": ["id", "approval"],
    "bridge_status": ["id"],
    "bridge_abort": ["id"],
    "llm_draft": ["text"],
    "perceive_scan": ["spec", "scan"],
    "apply_scan": ["id", "scan"],
    "model_suggest": ["model_id", "spec"],
    "batch_evaluate": ["specs"],
    "vendor_rounds": ["rounds"],
    "fleet_create": ["spec"],
    "fleet_run": ["id"],
    "fleet_control": ["id", "action"],
    "fleet_step": ["id"],
    "fleet_fault": ["id", "kind"],
    "fleet_events": ["id"],
    "load_map": ["map_id"],
    "export_map": ["spec"],
    "fleet_plan": ["spec"],
    "fleet_validate": ["spec", "paths"],
    "report": ["id"],
    "clone": ["id"],
    "replan": ["id", "obstacles"],
    "dossier": ["text"],
    "inspect": ["tool"],
    "files": ["tool"],
    "source": ["tool", "path"],
    "recipe": ["tool"],
    "intent": ["text"],
    "preview": ["spec"],
    "create": ["spec"],
    "mission": ["id"],
    "control": ["id", "action"],
    "step": ["id"],
    "events": ["id"],
    "replay": ["id"],
    "benchmark": ["specs"],
}


class Operations:
    def __init__(self, runtime: Any, data_dir: Path | None = None):
        self.runtime = runtime
        self.workbench = Workbench(runtime)
        self.store = MissionStore(
            (
                data_dir
                or Path(os.environ.get("KRATOS_DATA_DIR", str(Path.home() / ".kratos")))
            )
            / "missions.sqlite3"
        )

        self.fleets = FleetRuntime(self.store)
        self.services = Services(self.store.path.parent)

    def tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "kratos_" + name,
                "description": desc,
                "inputSchema": {
                    "type": "object",
                    "properties": {k: {"type": v} for k, v in fields.items()},
                    "required": REQUIRED.get(name, []),
                    "additionalProperties": False,
                },
            }
            for name, (desc, fields) in OP_SCHEMAS.items()
        ]

    def call(self, name: str, args: dict[str, Any] | None = None) -> Any:
        if name not in OP_SCHEMAS:
            raise ValueError("Unknown operation")
        args = {} if args is None else args
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
        fields = OP_SCHEMAS[name][1]
        if set(args) - set(fields):
            raise ValueError("Unknown operation arguments")
        if any(key not in args for key in REQUIRED.get(name, [])):
            raise ValueError("Missing required arguments")
        types = {"string": str, "integer": int, "object": dict, "array": list}
        for key, value in args.items():
            if not isinstance(value, types[fields[key]]) or isinstance(value, bool):
                raise ValueError(f"Invalid type for {key}")
        if name == "operation_catalog":
            return {"tools": self.tools()}
        directory = self.store.path.parent
        if name == "identity":
            return {
                "subject": "trusted-local-process",
                "role": "admin",
                "note": "CLI/MCP use the local OS trust boundary; HTTP identities are enforced by the server",
            }
        if name == "integrations":
            return self.services.status()
        if name == "bridge_telemetry":
            return self.services._call(args["engine"], "telemetry", {})
        if name == "bridge_probe":
            return self.services.probe(args["engine"])
        if name == "bridge_propose":
            return self.services.propose(args["engine"], args["spec"])
        if name == "bridge_approve":
            return self.services.approve(args["id"], args["digest"])
        if name == "bridge_dispatch":
            return self.services.dispatch(args["id"], args["approval"])
        if name == "bridge_status":
            return self.services.command_status(args["id"])
        if name == "bridge_abort":
            return self.services.abort(args["id"])
        if name == "llm_draft":
            return self.services.draft_llm(args["text"])
        if name == "perceive_scan":
            return integrate_scan(args["spec"], args["scan"])
        if name == "apply_scan":
            state = self.store.get(args["id"])
            if state["status"] != "paused":
                raise ValueError("Pause the mission before applying a scan")
            if args["scan"].get("pose", [])[:2] != state["position"]:
                raise ValueError(
                    "Scan pose must match the paused simulated robot position"
                )
            proposal = integrate_scan(state["spec"], args["scan"])
            return self.store.replan(args["id"], proposal["obstacles"])
        if name == "train_policy":
            return train_policy(directory, **args)
        if name == "model_suggest":
            return policy_suggest(directory, **args)
        if name == "batch_evaluate":
            return batch_evaluate(**args)
        if name == "vendor_rounds":
            return run_vendor_rounds(self.runtime, args["rounds"])
        if name == "fleet_create":
            return self.fleets.create(args["spec"])
        if name == "fleet_runs":
            return self.fleets.list()
        if name == "fleet_run":
            return self.fleets.get(args["id"])
        if name == "fleet_control":
            return self.fleets.control(args["id"], args["action"])
        if name == "fleet_step":
            return self.fleets.step(args["id"], args.get("count", 1))
        if name == "fleet_fault":
            return self.fleets.fault(args["id"], args["kind"])
        if name == "fleet_replan":
            return self.fleets.replan(args["id"], args["obstacles"])
        if name == "fleet_events":
            return self.fleets.events(args["id"], args.get("after", 0))
        if name == "metrics":
            return metrics(self.store)
        if name == "backup_create":
            return backup_create(self.store)
        if name == "backups":
            return backups(self.store)
        if name == "maps":
            return MapLibrary(self.runtime).catalog()
        if name == "load_map":
            return MapLibrary(self.runtime).load(**args)
        if name == "export_map":
            return export_map(args["spec"])
        if name == "fleet_demo":
            return fleet_demo()
        if name == "fleet_plan":
            return plan_fleet(args["spec"])
        if name == "fleet_validate":
            return validate_fleet(args["spec"], args["paths"])
        if name == "report":
            return mission_report(self.store, args["id"])
        if name == "clone":
            return self.store.create(self.store.get(args["id"])["spec"])
        if name == "dossier":
            if not args["text"].strip() or len(args["text"]) > 200:
                raise ValueError("text must contain 1–200 characters")
            from .catalog import KRATOS_REPOS

            reports = [self.runtime.invoke(repo.tool_name) for repo in KRATOS_REPOS]
            return {
                "intent": args["text"],
                "execution": "source_analysis_only",
                "inspected_repositories": len(reports),
                "template": intent_template(args["text"]),
                "heuristic_plan": self.runtime.plan_mission(args["text"]),
                "source_reports": reports,
                "limitations": [
                    "Vendor code was read, not imported or executed",
                    "Capability catalogs from different simulators are not interchangeable",
                    "The grid simulator is the only execution backend",
                    "No hardware or trained neural inference is used",
                ],
            }
        if name == "inspect":
            return self.runtime.invoke(args["tool"])
        if name == "replan":
            return self.store.replan(args["id"], args["obstacles"])
        if name == "doctor":
            return self.workbench.doctor()
        if name == "files":
            return self.workbench.files(**args)
        if name == "source":
            return self.workbench.source(**args)
        if name == "recipe":
            return self.workbench.recipe(**args)
        if name == "intent":
            return intent_template(args["text"])
        if name == "preview":
            return preview(args["spec"])
        if name == "create":
            return self.store.create(args["spec"])
        if name == "missions":
            return self.store.list()
        if name == "mission":
            return self.store.get(args["id"])
        if name == "control":
            return self.store.control(args["id"], args["action"])
        if name == "step":
            return self.store.step(args["id"], args.get("count", 1))
        if name == "events":
            return self.store.events(
                args["id"], args.get("after", 0), args.get("limit", 200)
            )
        if name == "replay":
            return self.store.replay(args["id"], args.get("sequence"))
        if name == "emergency_stop":
            result = self.store.emergency_stop()
            result["fleet_aborted"] = self.fleets.stop_all()["aborted"]
            result["scope"] = (
                "builtin_grid_and_builtin_fleet_only; external sidecars require individual acknowledged abort requests"
            )
            return result
        if name == "benchmark":
            return self.store.benchmark(args["specs"])
        raise ValueError("Unsupported operation")
