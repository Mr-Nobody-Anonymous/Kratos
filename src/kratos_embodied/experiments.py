"""Bounded model training, parallel evaluation and an opt-in pinned source runner."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import multiprocessing
import os
import random
import re
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from .missions import GridMission, astar, finite, point, preview

DIRECTIONS = ((1, 0), (0, 1), (-1, 0), (0, -1))


def _features(start, goal, blocked):
    return [
        (goal[0] - start[0]) / 10,
        (goal[1] - start[1]) / 10,
        abs(goal[0] - start[0]) / 10,
        abs(goal[1] - start[1]) / 10,
        *[
            float(
                (start[0] + dx, start[1] + dy) not in blocked
                and 0 <= start[0] + dx < 10
                and 0 <= start[1] + dy < 10
            )
            for dx, dy in DIRECTIONS
        ],
    ]


def _samples(count, seed):
    rng = random.Random(seed)
    result = []
    for _ in range(count * 4):
        start = (rng.randrange(10), rng.randrange(10))
        goal = (rng.randrange(10), rng.randrange(10))
        blocked = {(rng.randrange(10), rng.randrange(10)) for _ in range(15)} - {
            start,
            goal,
        }
        if start == goal:
            continue
        try:
            route = astar(start, goal, 10, 10, blocked)
        except ValueError:
            continue
        move = (route[1][0] - start[0], route[1][1] - start[1])
        result.append((_features(start, goal, blocked), DIRECTIONS.index(move)))
        if len(result) == count:
            return result
    raise ValueError("Could not synthesize bounded training set")


def train_policy(directory: Path, samples=256, epochs=10, seed=1):
    for name, value, lo, hi in [
        ("samples", samples, 64, 2048),
        ("epochs", epochs, 1, 40),
        ("seed", seed, 0, 2**31 - 1),
    ]:
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f"{name} outside allowed integer range")
    train = _samples(samples, seed)
    validation = _samples(128, seed + 1)
    rng = random.Random(seed)
    weights = [[rng.uniform(-0.01, 0.01) for _ in range(8)] for _ in range(4)]
    bias = [0.0] * 4
    for _ in range(epochs):
        rng.shuffle(train)
        for features, label in train:
            logits = [
                sum(w * x for w, x in zip(row, features)) + b
                for row, b in zip(weights, bias)
            ]
            exponent = [math.exp(v - max(logits)) for v in logits]
            total = sum(exponent)
            for action in range(4):
                delta = exponent[action] / total - float(action == label)
                for j in range(8):
                    weights[action][j] -= 0.08 * delta * features[j]
                bias[action] -= 0.08 * delta

    def predict(features):
        return max(
            range(4),
            key=lambda i: sum(w * x for w, x in zip(weights[i], features)) + bias[i],
        )

    accuracy = sum(predict(f) == label for f, label in validation) / len(validation)
    checkpoint = {
        "format": "kratos.toy-grid-softmax.v1",
        "weights": weights,
        "bias": bias,
        "seed": seed,
        "samples": samples,
        "epochs": epochs,
        "validation_examples": len(validation),
        "teacher_accuracy": accuracy,
        "warning": "Synthetic 10x10 single-agent teaching baseline, NOT trained DroneSwarmGPT or a swarm/flight controller",
    }
    identifier = uuid.uuid4().hex
    folder = directory / "models"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (identifier + ".json")).write_text(
        json.dumps(checkpoint, allow_nan=False)
    )
    return {
        "model_id": identifier,
        "metrics": {
            k: checkpoint[k]
            for k in ("samples", "epochs", "validation_examples", "teacher_accuracy")
        },
        "warning": checkpoint["warning"],
        "executed_vehicle_commands": False,
    }


def policy_suggest(directory: Path, model_id: str, spec: dict):
    if not re.fullmatch("[a-f0-9]{32}", model_id):
        raise ValueError("Invalid model id")
    path = directory / "models" / (model_id + ".json")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
        raise ValueError("Model missing, unsafe or too large")
    model = json.loads(path.read_text())
    weights = model.get("weights")
    bias = model.get("bias")
    if (
        model.get("format") != "kratos.toy-grid-softmax.v1"
        or not isinstance(weights, list)
        or len(weights) != 4
        or not isinstance(bias, list)
        or len(bias) != 4
    ):
        raise ValueError("Invalid checkpoint")
    for row in weights:
        if not isinstance(row, list) or len(row) != 8:
            raise ValueError("Invalid weight shape")
        for v in row:
            finite(v, "weight", -100, 100)
    for v in bias:
        finite(v, "bias", -100, 100)
    grid = GridMission.parse(spec)
    if grid.width != 10 or grid.height != 10:
        raise ValueError("Teaching policy only supports 10x10 grids")
    features = _features(grid.start, grid.waypoints[0], grid.blocked)
    scores = [
        sum(w * x for w, x in zip(row, features)) + b for row, b in zip(weights, bias)
    ]
    legal = [
        i
        for i, (dx, dy) in enumerate(DIRECTIONS)
        if 0 <= grid.start[0] + dx < 10
        and 0 <= grid.start[1] + dy < 10
        and (grid.start[0] + dx, grid.start[1] + dy) not in grid.blocked
    ]
    chosen = max(legal, key=lambda i: scores[i]) if legal else None
    return {
        "action": ["east", "north", "west", "south"][chosen]
        if chosen is not None
        else "no_legal_move",
        "requires_review": True,
        "executed": False,
        "warning": "A legal one-step suggestion is not evidence of goal reachability or a safe learned policy",
    }


def evaluate_one(spec):
    try:
        result = preview(spec)
        return {
            "ok": True,
            "name": result["spec"]["name"],
            "distance_m": result["distance_m"],
            "duration_s": result["duration_s"],
        }
    except (TypeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


def batch_evaluate(specs: list, backend="local", workers=2):
    if (
        not isinstance(specs, list)
        or not 1 <= len(specs) <= 16
        or any(not isinstance(s, dict) for s in specs)
    ):
        raise ValueError("Provide 1–16 mission objects")
    if type(workers) is not int or not 1 <= workers <= 2:
        raise ValueError("workers must be 1 or 2")
    if backend == "local":
        with ProcessPoolExecutor(
            max_workers=workers, mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            results = list(pool.map(evaluate_one, specs, timeout=60))
    elif backend == "ray":
        address = os.environ.get("KRATOS_RAY_ADDRESS", "")
        if not re.fullmatch(r"127\.0\.0\.1:[0-9]{2,5}", address):
            raise ValueError(
                "Set an explicit loopback KRATOS_RAY_ADDRESS for a trusted existing cluster"
            )
        try:
            import ray
        except ImportError as exc:
            raise ValueError("Install the distributed optional dependencies") from exc
        if not ray.is_initialized():
            ray.init(address=address, namespace="kratos-simulation")
        remote = ray.remote(num_cpus=1)(evaluate_one)
        results = []
        deadline = time.monotonic() + 60
        for offset in range(0, len(specs), workers):
            refs = [remote.remote(spec) for spec in specs[offset : offset + workers]]
            try:
                results.extend(
                    ray.get(
                        refs,
                        timeout=max(0.01, deadline - time.monotonic()),
                    )
                )
            except Exception as exc:
                for ref in refs:
                    ray.cancel(ref, force=True)
                raise ValueError("Distributed evaluation failed or timed out") from exc
    else:
        raise ValueError("backend must be local or ray")
    return {
        "backend": backend,
        "results": results,
        "scope": "bounded grid-plan evaluation only",
        "vehicle_commands": False,
    }


def run_vendor_rounds(runtime, rounds):
    if os.environ.get("KRATOS_ENABLE_VENDOR_RUNNERS") != "1":
        raise ValueError(
            "Pinned vendor runner is opt-in: KRATOS_ENABLE_VENDOR_RUNNERS=1"
        )
    if not isinstance(rounds, list) or not 1 <= len(rounds) <= 16:
        raise ValueError("Provide 1–16 civil tabletop rounds")
    normalized = []
    for turns in rounds:
        if not isinstance(turns, list) or not 1 <= len(turns) <= 8:
            raise ValueError("Each round needs 1–8 turns")
        valid = []
        for turn in turns:
            if (
                not isinstance(turn, dict)
                or set(turn) - {"ACTIVITY", "CELL"}
                or turn.get("ACTIVITY") not in {"inspect", "close_aisle", "delay"}
            ):
                raise ValueError(
                    "Only civil inspection, aisle closure and delay activities supported"
                )
            cell = list(point(turn.get("CELL", [0, 0]), 64, 64))
            valid.append({"ACTIVITY": turn["ACTIVITY"], "CELL": cell})
        normalized.append(valid)
    root = runtime.resolve_repo("WargamesAI")
    if root is None:
        raise ValueError("WargamesAI source absent")
    path = root / "WargamesAI" / "coordination" / "game_runner.py"
    expected = "8ec363d1eabed8692ff9bca73a299aa3715fbd15834128e7d8a86863dbd8c8b0"
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(
            "Vendor source hash changed; review code before adding a new pin"
        )
    spec = importlib.util.spec_from_file_location("kratos_pinned_game_runner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class Umpire:
        def engage_turn(self, turn):
            return {
                "activity": turn["ACTIVITY"],
                "cell": turn["CELL"],
                "effect": "observation"
                if turn["ACTIVITY"] == "inspect"
                else "review_required",
                "executed_vehicle_commands": False,
            }

    runner = module.GameRunner(SimpleNamespace(_rounds=normalized), Umpire())
    results = [runner.perform_round() for _ in normalized]
    return {
        "engine": "WargamesAI.GameRunner",
        "source_sha256": expected,
        "rounds": results,
        "mode": "civil_tabletop_only",
        "vehicle_commands": False,
    }
