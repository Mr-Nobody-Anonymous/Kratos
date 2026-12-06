"""Read-only access to all bundled projects; never imports or executes vendor code."""

from __future__ import annotations

import ast
import importlib.metadata
import shutil
from pathlib import Path
from typing import Any

from .catalog import KRATOS_REPOS, by_tool

# Presence checks are deliberately not labeled compatibility or connectivity tests.
REQUIREMENTS = {
    "PX4-Autopilot": (["make", "cmake", "gz"], []),
    "ardupilot": (["python3", "g++"], ["pymavlink"]),
    "ardupilot_gazebo": (["cmake", "gz"], []),
    "AirSim": (["cmake"], ["airsim"]),
    "ros2_control": (["ros2", "colcon"], []),
    "navigation2": (["ros2", "colcon"], []),
    "linorobot2": (["ros2", "gz"], []),
    "rbot": (["ros2", "gz"], []),
    "embodied-drone-agents": ([], ["mavsdk", "pyautogen"]),
    "LLM-Based-mobile-robot-path-planning": (["roslaunch", "ollama"], []),
    "multi-agentic-drone": ([], ["openai", "pygame"]),
    "SMART-LLM": ([], ["ai2thor", "openai"]),
    "DroneSwarmGPT": ([], ["torch", "timm", "transformers"]),
    "MSx": ([], []),
    "panopticon": ([], ["gymnasium"]),
    "snowglobe": ([], ["langchain"]),
    "WargamesAI": ([], ["openai"]),
    "WarAgent": ([], ["openai"]),
    "generative_agents": ([], ["django"]),
    "ray": ([], ["ray"]),
}
CAUTIONS = {
    "DroneSwarmGPT": "Model skeleton; no trained checkpoint or validated control bridge supplied.",
    "MSx": "Documentation only. Hardware execution is not supported.",
    "generative_agents": "Check reverie backend availability before attempting a complete simulation.",
    "ray": "Prefer a supported Ray wheel; source presence is not a working cluster.",
    "LLM-Based-mobile-robot-path-planning": "ROS 1 code: port waypoint logic to Nav2 before ROS 2 integration.",
}
TEXT_EXTENSIONS = {
    ".py",
    ".md",
    ".rst",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".cpp",
    ".hpp",
    ".h",
    ".c",
    ".sdf",
    ".urdf",
    ".launch",
    ".msg",
    ".srv",
    ".sh",
}


class Workbench:
    def __init__(self, runtime: Any):
        self.runtime = runtime

    def _spec(self, tool: str):
        if tool not in by_tool():
            raise ValueError(f"Unknown repository tool: {tool}")
        return by_tool()[tool]

    def doctor(self) -> dict[str, Any]:
        reports = []
        for spec in KRATOS_REPOS:
            local = self.runtime.resolve_repo(spec.name)
            binaries, packages = REQUIREMENTS[spec.name]
            deps = [
                {"kind": "executable", "name": b, "available": bool(shutil.which(b))}
                for b in binaries
            ]
            for package in packages:
                try:
                    version = importlib.metadata.version(package)
                except importlib.metadata.PackageNotFoundError:
                    version = None
                deps.append(
                    {
                        "kind": "python_distribution",
                        "name": package,
                        "available": version is not None,
                        "version": version,
                    }
                )
            missing = [
                m
                for m in spec.source_modules
                if local is None or not (local / m).exists()
            ]
            blockers = []
            if missing:
                blockers.append("Missing catalog source paths: " + ", ".join(missing))
            if any(not d["available"] for d in deps):
                blockers.append("Some declared dependency probes are unavailable")
            if spec.name == "generative_agents" and (
                local is None or not (local / "reverie").is_dir()
            ):
                blockers.append("Missing reverie backend")
            if spec.name in {"MSx", "DroneSwarmGPT"}:
                blockers.append(CAUTIONS[spec.name])
            reports.append(
                {
                    "repo": spec.name,
                    "tool": spec.tool_name,
                    "domain": spec.domain,
                    "source_present": local is not None,
                    "missing_modules": missing,
                    "dependencies": deps,
                    "blockers": blockers,
                    "readiness": "source_missing"
                    if local is None
                    else "source_present",
                    "execution_adapter": "not_implemented",
                    "build_verified": False,
                    "connection_verified": False,
                    "version_compatibility_verified": False,
                    "caution": CAUTIONS.get(spec.name, spec.caveat),
                    "setup_hint": spec.entrypoint_hint,
                }
            )
        return {
            "simulation_backend": "builtin_grid",
            "repository_count": len(reports),
            "repositories": reports,
            "note": "Probes report presence only. No vendor builds, model inference, connections, or compatibility have been verified.",
        }

    def files(self, tool: str, query: str = "", limit: int = 80) -> dict[str, Any]:
        spec = self._spec(tool)
        base = self.runtime.resolve_repo(spec.name)
        if base is None:
            return {"repo": spec.name, "files": [], "truncated": False}
        if not isinstance(query, str) or len(query) > 200:
            raise ValueError("query must be at most 200 characters")
        limit = max(1, min(int(limit), 200))
        matches = []
        # Walk only this repository and never traverse symlink directories.
        import os

        visited = 0
        truncated = False
        for directory, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".")
                and d
                not in {".git", "node_modules", "__pycache__", ".venv", "build", "dist"}
                and not (Path(directory) / d).is_symlink()
            )
            for name in sorted(names):
                visited += 1
                path = Path(directory) / name
                rel = path.relative_to(base).as_posix()
                if (
                    not name.startswith(".")
                    and not path.is_symlink()
                    and query.lower() in rel.lower()
                    and path.suffix.lower() in TEXT_EXTENSIONS
                ):
                    matches.append(rel)
                    if len(matches) >= limit:
                        truncated = True
                        break
                if visited >= 50000:
                    truncated = True
                    break
            if truncated:
                break
        return {
            "repo": spec.name,
            "files": matches,
            "truncated": truncated,
            "searched_entries": visited,
        }

    def source(
        self, tool: str, path: str, start: int = 1, lines: int = 100
    ) -> dict[str, Any]:
        spec = self._spec(tool)
        base = self.runtime.resolve_repo(spec.name)
        if base is None:
            raise ValueError("Repository source is not checked out")
        # Reject traversal and symlinks even if the destination would stay in the tree.
        rel = Path(path)
        if (
            rel.is_absolute()
            or not rel.parts
            or any(p in {"..", ".git"} or p.startswith(".") for p in rel.parts)
        ):
            raise ValueError(
                "Only non-hidden repository-relative source paths are allowed"
            )
        candidate = base
        for part in rel.parts:
            candidate = candidate / part
            if candidate.is_symlink():
                raise ValueError("Symlinks cannot be read")
        target = candidate.resolve()
        if (
            not target.is_relative_to(base.resolve())
            or target.suffix.lower() not in TEXT_EXTENSIONS
        ):
            raise ValueError("Unsupported source path")
        if not target.is_file() or target.stat().st_size > 1_000_000:
            raise ValueError("Source file missing or larger than 1 MB")
        start, lines = int(start), int(lines)
        if start < 1 or not 1 <= lines <= 200:
            raise ValueError("start must be positive; lines must be between 1 and 200")
        text = target.read_text(encoding="utf-8", errors="replace")
        content = text.splitlines()
        symbols = []
        if target.suffix == ".py":
            try:
                tree = ast.parse(text)
                symbols = [
                    {"name": n.name, "line": n.lineno, "kind": type(n).__name__}
                    for n in ast.walk(tree)
                    if isinstance(
                        n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                    )
                ][:100]
            except SyntaxError:
                pass
        return {
            "repo": spec.name,
            "path": rel.as_posix(),
            "start": start,
            "total_lines": len(content),
            "content": "\n".join(content[start - 1 : start - 1 + lines]),
            "symbols": symbols,
            "execution": "read_only",
        }

    def recipe(self, tool: str) -> dict[str, Any]:
        spec = self._spec(tool)
        return {
            "repo": spec.name,
            "upstream": spec.upstream_url,
            "source_modules": list(spec.source_modules),
            "setup_hint": spec.entrypoint_hint,
            "requirements": REQUIREMENTS[spec.name],
            "mode": "manual_setup_only",
            "executed": False,
            "warning": CAUTIONS.get(
                spec.name,
                "Install the project's documented dependencies and validate in simulation. This recipe never runs commands.",
            ),
            "next_steps": [
                "Review the upstream README and license",
                "Pin compatible OS and dependency versions",
                "Build in an isolated simulation environment",
                "Add and test a typed adapter before mission dispatch",
            ],
        }
