"""Bounded 2D lidar ray integration in the grid frame. No object-recognition claims."""

from __future__ import annotations

import math
import time

from .missions import GridMission, finite, point


def integrate_scan(spec: dict, scan: dict) -> dict:
    grid = GridMission.parse(spec)
    allowed = {
        "timestamp",
        "frame",
        "pose",
        "angle_min",
        "angle_increment",
        "range_max",
        "ranges",
    }
    if (
        not isinstance(scan, dict)
        or set(scan) != allowed
        or scan["frame"] != "grid_enu_m"
    ):
        raise ValueError("Expected a complete grid_enu_m scan")
    stamp = finite(scan["timestamp"], "timestamp", 0, 1e12)
    if not -0.25 <= time.time() - stamp <= 2:
        raise ValueError("Scan stale or from the future")
    pose = scan["pose"]
    if not isinstance(pose, list) or len(pose) != 3:
        raise ValueError("pose must contain integer x,y and yaw radians")
    origin = point(pose[:2], grid.width, grid.height)
    if origin in grid.blocked:
        raise ValueError("Sensor origin is blocked")
    yaw = finite(pose[2], "yaw", -math.pi, math.pi)
    first = finite(scan["angle_min"], "angle_min", -2 * math.pi, 2 * math.pi)
    increment = finite(
        scan["angle_increment"], "angle_increment", -2 * math.pi, 2 * math.pi
    )
    maximum = finite(scan["range_max"], "range_max", 0.1, 64)
    ranges = scan["ranges"]
    if not isinstance(ranges, list) or not 1 <= len(ranges) <= 720:
        raise ValueError("Provide 1–720 ranges (null means no hit within range_max)")
    observed = {origin}
    hits = set()
    for i, value in enumerate(ranges):
        distance = maximum if value is None else finite(value, "range", 0, maximum)
        angle = first + i * increment + yaw
        cells = []
        for j in range(max(1, math.ceil(distance * 4)) + 1):
            travel = min(distance, j / 4)
            p = (
                math.floor(origin[0] + 0.5 + travel * math.cos(angle)),
                math.floor(origin[1] + 0.5 + travel * math.sin(angle)),
            )
            if not 0 <= p[0] < grid.width or not 0 <= p[1] < grid.height:
                break
            if not cells or p != cells[-1]:
                cells.append(p)
            if p in grid.blocked:
                break
        observed.update(cells)
        if value is not None and distance < maximum and cells:
            endpoint = (
                math.floor(origin[0] + 0.5 + distance * math.cos(angle)),
                math.floor(origin[1] + 0.5 + distance * math.sin(angle)),
            )
            if endpoint in cells:
                hits.add(endpoint)
    if origin in hits:
        raise ValueError("Obstacle at sensor origin; review localization/scan")
    # Previously blocked cells are never automatically cleared by a free ray.
    blocked = grid.blocked | hits
    unknown = (
        {(x, y) for x in range(grid.width) for y in range(grid.height)}
        - observed
        - blocked
    )
    return {
        "frame": "grid_enu_m",
        "timestamp": stamp,
        "obstacles": [list(p) for p in sorted(set(grid.obstacles) | hits)],
        "hits": [list(p) for p in sorted(hits)],
        "observed_free": [list(p) for p in sorted(observed - blocked)],
        "unknown": [list(p) for p in sorted(unknown)],
        "requires_review": True,
        "executed": False,
        "limitations": [
            "2D point rays, no probabilistic SLAM or object classification",
            "Unknown cells remain explicitly unknown, not evidence of free space",
            "Existing obstacles are not cleared automatically",
        ],
    }
