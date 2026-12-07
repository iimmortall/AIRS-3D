"""Run SceneEval's geometry metrics on evaluated meshes exported by Blender."""

import contextlib
import importlib
import operator
import os
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType, SimpleNamespace

os.environ.setdefault("MPLBACKEND", "Agg")

import cv2
import numpy as np
import trimesh
import yaml

if __package__:
    from .scene_plan import passes_targets, read_json, write_json
else:
    from scene_plan import passes_targets, read_json, write_json


class ExportedScene:
    def __init__(self, export, output):
        self.output_dir = output
        self.assets = export["assets"]
        self.t_objs = self._meshes(export["assets"])
        self.t_architecture = self._meshes(export["architecture"])
        self.obj_descriptions = {name: item["category"] for name, item in self.assets.items()}
        self.local_boxes = {}
        for name, mesh in self.t_objs.items():
            inverse = np.linalg.inv(self.get_obj_matrix(name))
            coords = trimesh.transform_points(mesh.vertices, inverse)
            self.local_boxes[name] = np.stack([coords.min(axis=0), coords.max(axis=0)])
        if not self.t_objs or not any(name.startswith("floor") for name in self.t_architecture):
            raise ValueError("A SceneEval export needs a floor and at least one asset")

    @staticmethod
    def _meshes(entries):
        return {name: trimesh.Trimesh(vertices=mesh["vertices"], faces=mesh["faces"], process=False)
                for name, mesh in entries.items()}

    def get_obj_ids(self):
        return list(self.assets)

    def get_obj_matrix(self, name):
        return np.asarray(self.assets[name]["matrix"], dtype=float)

    def get_obj_z_rotation(self, name):
        matrix = self.get_obj_matrix(name)
        return np.arctan2(matrix[1, 0], matrix[0, 0])

    def get_default_pose_obj_bbox_extents(self, name):
        return np.diff(self.local_boxes[name], axis=0)[0]

    def get_default_pose_obj_bbox_center(self, name):
        return self.local_boxes[name].mean(axis=0)

    def get_obj_bbox_center(self, name):
        return (self.get_obj_matrix(name) @ np.r_[self.get_default_pose_obj_bbox_center(name), 1])[:3]

    def get_obj_render_path(self, name, view):
        return str(self.output_dir / "renders" / f"{name}_{view}.png")


class DeclaredAffordances:
    """Provide plan-specified semantic labels to the upstream ACC and SUP algorithms."""

    def __init__(self, scene):
        self.scene = scene

    def reset(self):
        pass

    def send(self, _prompt, *, prompt_info, response_format):
        return response_format(assessments=[
            {"obj_id": name, "obj_description": item["category"],
             "functional_sides": item["sides"], "reason": "Declared in generated room plan"}
            for name, item in self.scene.assets.items()
        ])


@contextlib.contextmanager
def upstream_metrics(root):
    """Load metric submodules without initializing the upstream Blender or VLM clients."""
    modules = {name: sys.modules.get(name) for name in ("scenes", "vlm", "metrics")}
    if any(module is not None for module in modules.values()):
        raise RuntimeError("Run the SceneEval adapter in its own process")
    sys.modules["scenes"] = ModuleType("scenes")
    sys.modules["scenes"].Scene = ExportedScene
    sys.modules["vlm"] = ModuleType("vlm")
    sys.modules["vlm"].BaseVLM = DeclaredAffordances
    sys.modules["metrics"] = ModuleType("metrics")
    sys.modules["metrics"].__path__ = [str(root / "metrics")]
    try:
        yield
    finally:
        for name in list(sys.modules):
            if name in modules or name.startswith("metrics."):
                sys.modules.pop(name)


def json_safe(value):
    if isinstance(value, Mapping):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [json_safe(item) for item in value]
    if isinstance(value, np.generic):
        return json_safe(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def evaluate_upstream(scene, root):
    settings = yaml.safe_load((root / "configs" / "metrics.yaml").read_text())["metrics"]
    output = scene.output_dir
    write_json(output / "obj_support_type_result.json", {name: item["mount"] for name, item in scene.assets.items()})
    definitions = {
        "ACC": ("accessibility", "AccessibilityMetric"),
        "NAV": ("navigability", "NavigabilityMetric"),
        "COL": ("collision", "CollisionMetric"),
        "SUP": ("support", "SupportMetric"),
        "OOB": ("out_of_bound", "OutOfBoundMetric"),
    }
    results, errors = {}, {}
    with upstream_metrics(root):
        for label, (module_name, class_name) in definitions.items():
            np.random.seed(0)
            module = importlib.import_module(f"metrics.{module_name}")
            options = settings[class_name].copy()
            if label == "SUP":
                options["use_existing_support_type_assessment"] = True
                options["max_total_num_samples"] = int(float(options["max_total_num_samples"]))
            try:
                metric = getattr(module, class_name)(scene=scene, output_dir=output,
                                                    vlm=DeclaredAffordances(scene),
                                                    cfg=getattr(module, class_name + "Config")(**options))
                results[label] = json_safe(metric.run().data)
            except Exception as exc:
                errors[label] = f"{type(exc).__name__}: {exc}"
    return results, errors


def measure_robot(scene, export, robot_width):
    """Rasterize the robot's height envelope and approach the actuated parts from spawn."""
    if export.get("spawn") is None:
        return {"NAV": None, "ACC_OP": None, "actions": {}}
    step = .025
    floors = [mesh for name, mesh in scene.t_architecture.items() if name.startswith("floor")]
    floor = trimesh.util.concatenate(floors)
    origin = floor.bounds[0, :2] - .10
    extent = np.ceil((floor.bounds[1, :2] - origin + .10) / step).astype(int) + 1
    free = np.zeros(tuple(extent[::-1]), dtype=np.uint8)

    def cells(points):
        return np.rint((np.asarray(points)[..., :2] - origin) / step).astype(np.int32)

    for triangle in floor.triangles:
        cv2.fillConvexPoly(free, cells(triangle), 1)
    obstacle_meshes = [mesh for name, mesh in scene.t_architecture.items() if not name.startswith("floor")]
    obstacle_meshes.extend(scene.t_objs.values())
    ground = floor.bounds[1, 2]
    for mesh in obstacle_meshes:
        triangles = mesh.triangles
        z = triangles[:, :, 2]
        for triangle in triangles[(z.max(axis=1) > ground + .04) & (z.min(axis=1) < ground + .85)]:
            cv2.fillConvexPoly(free, cells(triangle), 0)
    radius = int(np.ceil(robot_width / (2 * step)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
    free = cv2.erode(free, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    component_count, labels, stats, centroids = cv2.connectedComponentsWithStats(free, connectivity=4)
    x, y = cells(export["spawn"])
    component = labels[y, x] if 0 <= x < extent[0] and 0 <= y < extent[1] else 0
    reached = labels == component if component else np.zeros_like(labels, dtype=bool)
    nav = float(stats[component, cv2.CC_STAT_AREA] / free.sum()) if component and free.any() else 0.0
    unreachable = sorted(
        (label for label in range(1, component_count) if label != component),
        key=lambda label: stats[label, cv2.CC_STAT_AREA], reverse=True,
    )
    regions = [
        {"center_xy": (origin + centroids[label] * step).round(2).tolist(),
         "area_m2": round(float(stats[label, cv2.CC_STAT_AREA]) * step**2, 3)}
        for label in unreachable[:5]
    ]
    actions = {}
    for name, item in scene.assets.items():
        if not item.get("action"):
            continue
        point = np.asarray(item["action_point"])
        matrix = scene.get_obj_matrix(name)
        front, tangent = -matrix[:2, 1], matrix[:2, 0]
        candidates = [point[:2] + front * distance + tangent * side
                      for distance in np.linspace(robot_width / 2, .78, 8)
                      for side in np.linspace(-.18, .18, 5)]
        reachable = bool(ground + .12 <= point[2] <= ground + 1.55 and any(
            reached[j, i] for i, j in cells(candidates) if 0 <= i < extent[0] and 0 <= j < extent[1]))
        actions[name] = {"action": item["action"], "motion_pass": item["action_motion_pass"],
                         "blockers": item["action_blockers"], "approach_pass": reachable,
                         "passed": bool(reachable and item["action_motion_pass"])}
    return {"NAV": nav, "ACC_OP": sum(a["passed"] for a in actions.values()) / len(actions) if actions else None,
            "robot_width_m": robot_width, "footprint_height_m": .85, "actions": actions,
            "unreachable_regions": regions}


def count_requirements(scene, annotation):
    counts = Counter(item["category"].casefold() for item in scene.assets.values())
    comparisons = {"eq": operator.eq, "lt": operator.lt, "gt": operator.gt, "le": operator.le, "ge": operator.ge}
    results = {}
    for item in (annotation or {}).get("ObjCount", "").split(";"):
        if item.strip():
            op, expected, category = [part.strip() for part in item.split(",", 2)]
            actual = counts[category.casefold()]
            results[item.strip()] = {"actual": actual, "passed": comparisons[op](actual, int(expected))}
    return results


def reduce_metrics(raw, count):
    scores = {"ACC": None, "NAV": None, "COL": None, "SUP": None, "OOB": None, "ASSETS": count}
    if "ACC" in raw:
        values = [item["max"] for item in raw["ACC"].values() if item["max"] is not None and item["max"] >= 0]
        scores["ACC"] = sum(values) / len(values) if values else None
    if "NAV" in raw:
        scores["NAV"] = raw["NAV"]["navigability"]
    if "COL" in raw:
        scores["COL"] = raw["COL"]["num_obj_in_collision"] / count
    if "SUP" in raw:
        scores["SUP"] = sum(item["supported"] for item in raw["SUP"].values()) / count
    if "OOB" in raw:
        scores["OOB"] = sum(item["out_of_bound"] for item in raw["OOB"].values()) / count
    return scores


def evaluate(mesh_path, root, annotation, robot_width):
    export = read_json(mesh_path)
    output = mesh_path.parent
    scene = ExportedScene(export, output)
    raw, errors = evaluate_upstream(scene, root)
    scores = reduce_metrics(raw, len(scene.assets))
    requirements = count_requirements(scene, annotation)
    scores["CNT_declared"] = sum(item["passed"] for item in requirements.values()) / len(requirements) if requirements else None
    return {"scores": scores, "targets": passes_targets(scores), "details": raw,
            "annotation_matching": "exact_declared_category", "functional_and_support_labels": "declared",
            "count_requirements": requirements, "robot": measure_robot(scene, export, robot_width), "errors": errors}
