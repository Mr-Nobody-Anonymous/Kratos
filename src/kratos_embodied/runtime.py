"""Standalone Kratos runtime, safety gate, Lattice-style COP planner, tool registry, and MCP server."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .c2_engine import GridThreatPlanner, RepoAssetInspector
from .catalog import KRATOS_REPOS, KratosRepo, by_tool

KINETIC_ACTIONS = frozenset({"arm", "takeoff", "land", "fly_to", "set_velocity", "circle_a_point", "follow_me", "hardware_effect", "hover_at_location", "return_to_launch", "rotate_to_yaw"})


@dataclass(frozen=True, slots=True)
class SafetyGate:
    """Deterministic safety and motion clamping for Kratos flight and rover actions."""

    simulation_only: bool = True
    require_hitl_for_kinetic: bool = True
    max_velocity_mps: float = 2.0
    max_altitude_delta_m: float = 3.0
    max_position_step_m: float = 25.0

    def __post_init__(self) -> None:
        if type(self.simulation_only) is not bool or type(self.require_hitl_for_kinetic) is not bool:
            raise ValueError("Safety flags must be booleans")
        for name in ("max_velocity_mps", "max_altitude_delta_m", "max_position_step_m"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")

    @classmethod
    def from_file(cls, path: Path) -> "SafetyGate":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            simulation_only=raw.get("simulation_only", True),
            require_hitl_for_kinetic=raw.get("require_hitl_for_kinetic", True),
            max_velocity_mps=raw.get("max_velocity_mps", 2.0),
            max_altitude_delta_m=raw.get("max_altitude_delta_m", 3.0),
            max_position_step_m=raw.get("max_position_step_m", 25.0),
        )

    def check(self, action: str, params: dict[str, Any] | None = None, approved: bool = False) -> tuple[bool, str, dict[str, float]]:
        if not isinstance(params, (dict, type(None))) or type(approved) is not bool:
            raise ValueError("params must be an object and approved must be a boolean")
        params = params or {}
        if action not in KINETIC_ACTIONS | {"inspect", "status"}:
            return False, "Unknown or unsupported action", {}
        for key in ("velocity_mps", "altitude_delta_m", "step_distance_m"):
            if key in params:
                value = params[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError(f"{key} must be a finite number")
        clamped: dict[str, float] = {}
        if "velocity_mps" in params:
            clamped["velocity_mps"] = max(-self.max_velocity_mps, min(self.max_velocity_mps, float(params["velocity_mps"])))
        if "altitude_delta_m" in params:
            clamped["altitude_delta_m"] = max(-self.max_altitude_delta_m, min(self.max_altitude_delta_m, float(params["altitude_delta_m"])))
        if "step_distance_m" in params:
            clamped["step_distance_m"] = max(0.0, min(self.max_position_step_m, float(params["step_distance_m"])))
        if action in KINETIC_ACTIONS and not self.simulation_only and self.require_hitl_for_kinetic and not approved:
            return False, f"Blocked kinetic action '{action}' without HITL approval.", clamped
        return True, f"Allowed ({'simulation_only' if self.simulation_only else 'approved'})", clamped


class KratosRuntime:
    """Resolves local Kratos repo codebases, exposes all 20 as tools, and executes tactical C2 planning."""

    def __init__(self, root: Path | None = None, gate: SafetyGate | None = None) -> None:
        self.root = Path(root or os.environ.get("KRATOS_ROOT") or Path(__file__).resolve().parents[2]).resolve()
        cfg = self.root / "config" / "kratos.low_ram.json"
        self.gate = gate or (SafetyGate.from_file(cfg) if cfg.is_file() else SafetyGate())
        self.inspector = RepoAssetInspector(self.root)

    def resolve_repo(self, name: str) -> Path | None:
        candidates = []
        if os.environ.get("KRATOS_ROOT"):
            candidates.append(Path(os.environ["KRATOS_ROOT"]) / name)
        candidates.append(self.root / name)
        candidates.append(Path.home() / "Desktop" / "Kratos" / name)
        for path in candidates:
            if path.is_dir() and any(c.name != ".git" for c in path.iterdir()):
                return path
        return None

    def export_mcp_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": r.tool_name,
                "description": f"Read-only source workbench [{r.domain}]: inspect, files, source, recipe, health. No execution adapter. Source: {r.name}",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["inspect", "status", "files", "source", "recipe", "health"], "default": "inspect"},
                        "params": {"type": "object"},
                        "dry_run": {"type": "boolean", "default": True},
                    },
                },
            }
            for r in KRATOS_REPOS
        ]

    def invoke(
        self,
        tool_name: str,
        action: str = "inspect",
        params: dict[str, Any] | None = None,
        dry_run: bool = True,
        approved: bool = False,
    ) -> dict[str, Any]:
        if tool_name not in by_tool():
            raise ValueError(f"Unknown tool: {tool_name}")
        if type(dry_run) is not bool:
            raise ValueError("dry_run must be a boolean")
        if not isinstance(action, str) or not isinstance(params, (dict, type(None))):
            raise ValueError("action must be a string and params must be an object")
        spec: KratosRepo = by_tool()[tool_name]
        if action in {"files", "source", "recipe", "health"}:
            from .workbench import Workbench
            wb = Workbench(self)
            options = dict(params or {})
            if action == "files":
                result = wb.files(tool_name, **options)
            elif action == "source":
                result = wb.source(tool_name, **options)
            elif action == "recipe":
                result = wb.recipe(tool_name)
            else:
                result = next(r for r in wb.doctor()["repositories"] if r["tool"] == tool_name)
            return {"ok": True, "executed": False, "execution_mode": "source_inspection_only", "tool_name": tool_name, "assets": result}
        local = self.resolve_repo(spec.name)
        verified = [m for m in spec.source_modules if local and (local / m).exists()]
        missing = [m for m in spec.source_modules if m not in verified]
        gate_action = action if (dry_run or action in {"inspect", "status"}) else ("takeoff" if spec.hitl_gated else action)
        ok, reason, clamped = self.gate.check(gate_action, params, approved=approved)
        if not dry_run and action not in {"inspect", "status"}:
            ok, reason = False, "External execution adapter not implemented. Use builtin_grid missions for isolated execution."
        assets = self.inspector.inspect(spec.name, local, params=params)
        populated = local is not None or assets.get("source") == "git_head"
        return {
            "tool_name": spec.tool_name,
            "repo_name": spec.name,
            "domain": spec.domain,
            "ok": ok,
            "dry_run": dry_run,
            "executed": False,
            "execution_mode": "source_inspection_only",
            "adapter_available": False,
            "populated": populated,
            "local_path": str(local) if local else None,
            "verified_modules": verified,
            "missing_modules": missing,
            "assets": assets,
            "entrypoint_hint": spec.entrypoint_hint,
            "gate_reason": reason,
            "clamped_params": clamped,
            "caveat": spec.caveat,
        }

    def build_cop(self, scenario: str = "default_scenario") -> dict[str, Any]:
        """Build a Panopticon BLADE Common Operating Picture for theater units and scenarios."""
        panopticon_path = self.resolve_repo("panopticon")
        cop = self.inspector.cop_parser.parse(panopticon_path, scenario=scenario)
        wargames = self.invoke("wargames_ai_umpire", action="inspect", dry_run=True)
        snowglobe = self.invoke("snowglobe_wargame", action="inspect", dry_run=True)
        waragent = self.invoke("waragent_conflict_sim", action="inspect", dry_run=True)
        return {
            "scenario": scenario,
            "panopticon_cop": cop,
            "adjudication_stack": {
                "wargames_ai": wargames["assets"],
                "snowglobe": snowglobe["assets"],
                "waragent": waragent["assets"],
            },
        }

    def plan_mission(
        self,
        mission: str,
        drones: list[dict[str, Any]] | None = None,
        scenario: str = "default_scenario",
    ) -> dict[str, Any]:
        """Fuse Panopticon COP, SMART-LLM coalition allocation, HSS threat routing, and MAVSDK skills."""
        threat_plan = GridThreatPlanner.assess(drones=drones)
        smart_llm_path = self.resolve_repo("SMART-LLM")
        smart_coalition = self.inspector.coalition_planner.allocate_coalition(mission, smart_llm_path)
        mavsdk_skills = self.inspector.mavsdk_catalog.extract(self.resolve_repo("embodied-drone-agents"))
        cop = self.inspector.cop_parser.parse(self.resolve_repo("panopticon"), scenario=scenario)
        takeoff = self.invoke("mavsdk_drone_agent", action="takeoff", params={"altitude_delta_m": 2.5, "velocity_mps": 1.5}, dry_run=True)
        nav2 = self.invoke("nav2_stack", action="inspect", dry_run=True)
        return {
            "mission": mission,
            "simulation_only": self.gate.simulation_only,
            "coalition": threat_plan["platforms"],
            "threat_zones": threat_plan["threat_zones"],
            "smart_llm_team": smart_coalition,
            "mavsdk_skills_available": [s["skill"] for s in mavsdk_skills],
            "cop_summary": {
                "loaded": cop.get("loaded", False),
                "scenario_name": cop.get("scenario_name"),
                "counts": cop.get("counts", {}),
                "blade_actions_sample": cop.get("blade_actions_sample", []),
            },
            "dispatch": {
                "mavsdk": takeoff,
                "nav2": nav2["assets"],
            },
        }
