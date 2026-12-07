"""Read-only PGM occupancy-map bridge for allowlisted bundled ROS map assets."""

from __future__ import annotations

import json
import math
import re
from collections import deque
from pathlib import Path
from typing import Any

from .missions import GridMission, finite

MAP_ROOTS = {"rbot": "maps", "linorobot2": "linorobot2_navigation/maps"}


def read_pgm(data: bytes) -> tuple[int, int, bytes]:
    """Strict bounded P2/P5 parser. Preserve whitespace-valued first binary pixels."""
    if len(data) > 16_000_000:
        raise ValueError("Map image exceeds 16 MB")
    offset = 0

    def token():
        nonlocal offset
        while offset < len(data):
            if data[offset] in b" \t\r\n":
                offset += 1
            elif data[offset] == 35:
                end = data.find(b"\n", offset)
                offset = len(data) if end == -1 else end + 1
            else:
                break
        begin = offset
        while offset < len(data) and data[offset] not in b" \t\r\n#":
            offset += 1
        if begin == offset:
            raise ValueError("Truncated PGM header or raster")
        return data[begin:offset]

    magic = token()
    try:
        width, height, maximum = int(token()), int(token()), int(token())
    except ValueError as exc:
        raise ValueError("Invalid PGM dimensions or maximum") from exc
    if (
        magic not in {b"P2", b"P5"}
        or not 2 <= width <= 2048
        or not 2 <= height <= 2048
        or width * height > 4_000_000
        or not 1 <= maximum <= 255
    ):
        raise ValueError(
            "Only bounded 8-bit P2/P5 images (2–2048 pixels/side) are supported"
        )
    if magic == b"P5":
        if offset >= len(data) or data[offset] not in b" \t\r\n":
            raise ValueError("Missing P5 raster separator")
        # One separator (CRLF counts as one), never lstrip arbitrary binary pixels.
        offset += 2 if data[offset : offset + 2] == b"\r\n" else 1
        raster = data[offset:]
        if len(raster) != width * height:
            raise ValueError("P5 raster size mismatch")
    else:
        samples = bytearray()
        for _ in range(width * height):
            try:
                sample = int(token())
            except ValueError as exc:
                raise ValueError("Invalid P2 raster") from exc
            if not 0 <= sample <= maximum:
                raise ValueError("PGM sample exceeds maximum")
            samples.append(sample)
        # Only trailing whitespace/comments are permitted.
        try:
            token()
        except ValueError:
            pass
        else:
            raise ValueError("Extra P2 samples")
        raster = bytes(samples)
    if any(p > maximum for p in raster):
        raise ValueError("PGM sample exceeds maximum")
    if maximum != 255:
        raster = bytes(round(p * 255 / maximum) for p in raster)
    return width, height, raster


def read_metadata(text: str) -> dict[str, Any]:
    """Deliberately small scalar/list subset, not an unsafe general-purpose YAML loader."""
    if len(text) > 8192:
        raise ValueError("Map metadata exceeds 8 KB")
    result = {}
    allowed = {
        "image",
        "mode",
        "resolution",
        "origin",
        "negate",
        "occupied_thresh",
        "free_thresh",
    }
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise ValueError("Malformed map metadata line")
        key, value = (p.strip() for p in line.split(":", 1))
        if key not in allowed or key in result:
            raise ValueError("Unsupported or duplicate map metadata field")
        if key in {"image", "mode"}:
            result[key] = value.strip("\"'")
        elif key == "origin":
            result[key] = json.loads(value)
        elif key == "negate" and value.lower() in {"true", "false"}:
            result[key] = value.lower() == "true"
        else:
            try:
                result[key] = float(value)
            except ValueError as exc:
                raise ValueError("Unsupported map metadata value") from exc
    if result.get("mode", "trinary") != "trinary":
        raise ValueError("Only trinary occupancy maps are supported")
    resolution = finite(result.get("resolution"), "resolution", 0.0001, 100)
    occupied = finite(result.get("occupied_thresh", 0.65), "occupied_thresh", 0, 1)
    free = finite(result.get("free_thresh", 0.196), "free_thresh", 0, 1)
    if free >= occupied:
        raise ValueError("free_thresh must be below occupied_thresh")
    negate = result.get("negate", 0)
    if negate not in (0, 1):
        raise ValueError("negate must be 0 or 1")
    origin = result.get("origin", [0, 0, 0])
    if not isinstance(origin, list) or len(origin) != 3:
        raise ValueError("origin must contain x, y and yaw")
    for value in origin:
        finite(value, "origin", -1e9, 1e9)
    if origin[2] != 0:
        raise ValueError("Rotated map origins are not supported by this grid bridge")
    image = result.get("image", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.pgm", image) or image.startswith("."):
        raise ValueError("Only a local non-hidden PGM filename is allowed")
    return {
        **result,
        "image": image,
        "resolution": resolution,
        "origin": origin,
        "occupied_thresh": occupied,
        "free_thresh": free,
        "negate": bool(negate),
        "mode": "trinary",
    }


def _safe_file(base: Path, relative: str) -> Path:
    parts = Path(relative)
    if (
        parts.is_absolute()
        or not parts.parts
        or any(p.startswith(".") for p in parts.parts)
    ):
        raise ValueError("Map path must be non-hidden and repository-relative")
    current = base
    for part in parts.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Map symlinks are not allowed")
    if not current.resolve().is_relative_to(base.resolve()) or not current.is_file():
        raise ValueError("Map asset is missing or outside its repository")
    return current


class MapLibrary:
    def __init__(self, runtime: Any):
        self.runtime = runtime

    def catalog(self) -> dict[str, Any]:
        maps = []
        for repo, directory in MAP_ROOTS.items():
            base = self.runtime.resolve_repo(repo)
            if base is None:
                continue
            folder = base / directory
            if folder.is_symlink() or not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.yaml"))[:40]:
                rel = path.relative_to(base).as_posix()
                try:
                    path = _safe_file(base, rel)
                    if path.stat().st_size > 8192:
                        raise ValueError("Metadata too large")
                    metadata = read_metadata(path.read_text())
                    image = _safe_file(
                        base,
                        (path.parent / metadata["image"]).relative_to(base).as_posix(),
                    )
                    maps.append(
                        {
                            "id": repo + ":" + rel,
                            "repo": repo,
                            "name": path.stem,
                            "metadata_path": rel,
                            "image_path": image.relative_to(base).as_posix(),
                            "resolution_m_per_pixel": metadata["resolution"],
                            "supported": True,
                        }
                    )
                except (ValueError, OSError) as exc:
                    maps.append(
                        {
                            "id": repo + ":" + rel,
                            "repo": repo,
                            "name": path.stem,
                            "supported": False,
                            "reason": str(exc),
                        }
                    )
        return {"maps": maps, "read_only": True, "source_repositories": list(MAP_ROOTS)}

    def load(self, map_id: str, max_side: int = 48) -> dict[str, Any]:
        if (
            isinstance(max_side, bool)
            or not isinstance(max_side, int)
            or not 8 <= max_side <= 64
        ):
            raise ValueError("max_side must be an integer between 8 and 64")
        entry = next(
            (m for m in self.catalog()["maps"] if m["id"] == map_id and m["supported"]),
            None,
        )
        if entry is None:
            raise ValueError("Unknown or unsupported bundled map id; use maps first")
        base = self.runtime.resolve_repo(entry["repo"])
        meta_path = _safe_file(base, entry["metadata_path"])
        metadata = read_metadata(meta_path.read_text())
        image = _safe_file(base, entry["image_path"])
        if image.stat().st_size > 16_000_000:
            raise ValueError("Map image exceeds 16 MB")
        width, height, pixels = read_pgm(image.read_bytes())
        factor = max(1, math.ceil(max(width, height) / max_side))
        gw, gh = math.ceil(width / factor), math.ceil(height / factor)
        if gw < 2 or gh < 2:
            raise ValueError("Map aspect ratio is too narrow for the grid simulator")
        blocked, unknown = set(), 0
        for py in range(height):
            for px in range(width):
                light = pixels[py * width + px] / 255
                occupancy = light if metadata["negate"] else 1 - light
                occupied = occupancy >= metadata["occupied_thresh"]
                uncertain = not occupied and occupancy > metadata["free_thresh"]
                if occupied or uncertain:
                    blocked.add((px // factor, gh - 1 - py // factor))
                    unknown += int(uncertain)
        # Select a reachable pair in the largest free component. Never clear occupied cells.
        free_cells = {(x, y) for x in range(gw) for y in range(gh)} - blocked
        components = []
        while free_cells:
            seed = min(free_cells)
            component = {seed}
            free_cells.remove(seed)
            queue = deque([seed])
            while queue:
                x, y = queue.popleft()
                for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if p in free_cells:
                        free_cells.remove(p)
                        component.add(p)
                        queue.append(p)
            components.append(component)
        if not components or len(max(components, key=len)) < 2:
            raise ValueError(
                "No connected free region survives conservative pooling; try a larger max_side"
            )
        component = max(components, key=len)
        start = min(component)
        queue = deque([start])
        seen = {start}
        goal = start
        distances = {start: 0}
        while queue:
            cell = queue.popleft()
            x, y = cell
            if distances[cell] <= 2047:
                goal = cell
            for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if p in component and p not in seen:
                    seen.add(p)
                    distances[p] = distances[cell] + 1
                    queue.append(p)
        spec = GridMission.parse(
            {
                "name": entry["repo"] + " / " + entry["name"],
                "width": gw,
                "height": gh,
                "start": list(start),
                "waypoints": [list(goal), list(start)],
                "obstacles": [list(p) for p in sorted(blocked)],
            }
        ).document()
        return {
            "spec": spec,
            "provenance": entry,
            "source_pixels": [width, height],
            "pooling_factor": factor,
            "source_metadata": metadata,
            "approximate_source_m_per_grid_cell": factor * metadata["resolution"],
            "unknown_pixels_blocked": unknown,
            "largest_free_component_cells": len(component),
            "notice": "Conservative any-occupied-or-unknown pooling. The simulation is rescaled to one meter/cell; this is NOT an executable real-world coordinate conversion.",
        }


def export_map(raw: dict[str, Any]) -> dict[str, Any]:
    grid = GridMission.parse(raw)
    blocked = set(grid.obstacles)
    rows = [
        " ".join("0" if (x, y) in blocked else "254" for x in range(grid.width))
        for y in reversed(range(grid.height))
    ]
    pgm = (
        f"P2\n# Kratos grid, top row first\n{grid.width} {grid.height}\n255\n"
        + "\n".join(rows)
        + "\n"
    )
    yaml = "image: kratos-map.pgm\nmode: trinary\nresolution: 1.0\norigin: [0.0, 0.0, 0.0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n"
    return {
        "files": {"kratos-map.pgm": pgm, "kratos-map.yaml": yaml},
        "resolution_m_per_cell": 1,
        "notice": "Exports raw obstacles, not inflated clearance zones. No robot poses or ROS processes are dispatched.",
    }
