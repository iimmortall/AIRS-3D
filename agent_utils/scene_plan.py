"""Validated room plans shared by the text workflow and Blender exporter."""

import json
import math
import os
import re
from pathlib import Path


TARGET_ASSETS = 50
SHAPES = {"box", "cylinder", "sphere", "table", "round_table", "shelf", "chair", "sofa", "bed", "bunk_bed", "loft_bed", "cabinet",
          "screen", "appliance", "lamp", "microscope", "plant", "laptop", "tub", "toilet", "easel", "piano"}
ACTIONS = {"press", "turn", "slide", "hinge"}
TARGETS = {"ACC": 0.90, "NAV": 0.98, "COL": 0.05, "SUP": 0.95, "OOB": 0.05, "ASSETS": TARGET_ASSETS}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    destination = Path(path)
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(destination)


def _vector(value, count, label, positive=False):
    if not isinstance(value, list) or len(value) != count:
        raise ValueError(f"{label} must have {count} values")
    if not all(type(number) in (int, float) and math.isfinite(number) and
               (not positive or number > 0) for number in value):
        raise ValueError(f"{label} must have finite {'positive ' if positive else ''}numbers")


def validate_plan(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("assets"), list):
        raise ValueError("A room plan must contain an asset list")
    _vector(plan["size"], 3, "room size", positive=True)
    if not all(1 <= dimension <= 24 for dimension in plan["size"]):
        raise ValueError("Room dimensions must be between 1 m and 24 m")
    _vector(plan.get("spawn", [0, 0]), 2, "robot spawn")
    if plan.get("window_x") is not None:
        _vector([plan["window_x"]], 1, "window centre")
        if abs(plan["window_x"]) + .71 >= plan["size"][0] / 2 or plan["size"][2] <= 2.2:
            raise ValueError("The north window must fit in the wall")
    width, depth, height = plan["size"]
    for wall in plan.get("partitions", []):
        _vector(wall, 2, "partition x and doorway y")
        if abs(wall[0]) >= width / 2 or abs(wall[1]) + .53 >= depth / 2 or height <= 2.1:
            raise ValueError("Interior partition and doorway must fit within the room")
    seen = set()
    if not plan["assets"]:
        raise ValueError("Room plan has no assets")
    for item in plan["assets"]:
        if not isinstance(item, dict):
            raise ValueError("Each asset must be an object")
        name = item["id"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_]{1,42}", name) or name in seen:
            raise ValueError(f"Invalid or duplicate asset id {name!r}")
        if item.get("parent") and item["parent"] not in seen:
            raise ValueError(f"{name}: place the supporting asset first")
        if not isinstance(item.get("category"), str) or not item["category"].strip():
            raise ValueError(f"{name}: missing category")
        if item["shape"] not in SHAPES:
            raise ValueError(f"{name}: invalid geometry {item['shape']!r}")
        _vector(item["size"], 3, f"{name} size", positive=True)
        _vector(item["position"], 3, f"{name} position")
        _vector([item.get("yaw", 0)], 1, f"{name} yaw")
        if any(number > 24 for number in item["size"]) or any(abs(number) > 30 for number in item["position"]):
            raise ValueError(f"{name}: implausible size or position")
        if item.get("mount", "ground") not in {"ground", "wall", "ceiling", "object"}:
            raise ValueError(f"{name}: invalid mount")
        if item.get("action") is not None and item["action"] not in ACTIONS:
            raise ValueError(f"{name}: invalid action")
        if set(item.get("sides", [])).difference({"front", "back", "left", "right"}):
            raise ValueError(f"{name}: invalid functional side")
        seen.add(name)
    return plan


def passes_targets(metrics):
    return {key: False if metrics.get(key) is None else (
        metrics[key] <= target if key in ("COL", "OOB") else metrics[key] >= target
    ) for key, target in TARGETS.items()}
