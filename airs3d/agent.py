"""Build, evaluate and revise a room plan using Blender and SceneEval."""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
import subprocess

from agent_utils.scene_plan import TARGETS, read_json, validate_plan, write_json


BLENDER_EXPORTER = Path(__file__).resolve().parents[1] / "agent_utils" / "blender_scene_output.py"


@dataclass(frozen=True)
class AgentConfig:
    sceneeval_root: Path
    blender: str = "blender"
    attempts: int = 3
    robot_width: float = .50
    texture_model: str | None = None
    resume: bool = False
    evaluate_existing: bool = False


def build_scene(blender, directory, plan=None, script=None, textures=None):
    directory.mkdir(parents=True, exist_ok=True)
    command = [
        blender, "--background", "--factory-startup", "--threads", "2", "--python-exit-code", "1",
        "--python", str(BLENDER_EXPORTER), "--", "--output", str(directory),
    ]
    command += ["--plan", str(plan)] if plan else ["--script", str(script)]
    for surface, texture in (textures or {}).items():
        command.extend([f"--{surface}-texture", str(texture)])
    log_path = directory / "blender.log"
    try:
        with log_path.open("w") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=360)
    except subprocess.SubprocessError as error:
        raise OSError(f"Blender export failed ({error}). See {log_path}.") from error
    return directory / "mesh.json"


def room_textures(model, directory, description):
    import os

    from agent_utils.texture_api import generate_texture, save_texture

    directory.mkdir(parents=True, exist_ok=True)
    textures = {}
    for surface in ("floor", "wall"):
        path = directory / f"{surface}.png"
        if not path.is_file():
            prompt = (
                f"Square seamless tileable {surface} albedo for this room: {description}. "
                "Only the flat surface material, neutral lighting, no shadows, furniture or perspective."
            )
            save_texture(path, generate_texture(model, prompt, api_key=os.getenv("SCENEGEN_TEXTURE_API_KEY"),
                                                base_url=os.getenv("SCENEGEN_TEXTURE_BASE_URL")))
        textures[surface] = path
    return textures


def quality_targets(report):
    robot = report["robot"]
    navigation, operation = robot["NAV"], robot["ACC_OP"]
    return {
        **report["targets"],
        "robot_NAV": navigation is not None and navigation >= TARGETS["NAV"],
        "ACC_OP": operation >= TARGETS["ACC"] if operation is not None else None,
    }


def met_targets(result):
    targets = result.get("targets")
    return bool(targets) and not result.get("errors") and all(passed is not False for passed in targets.values())


def inventory(plan):
    categories, actions = Counter(), Counter()
    for item in plan["assets"]:
        if not item.get("supplemental"):
            categories[item["category"]] += 1
            if item.get("action"):
                actions[(item["category"], item["action"])] += 1
    return categories, actions


def geometry_feedback(plan, report, targets, robot_width):
    details = report["details"]
    return {
        "prior_plan": plan,
        "scores": report["scores"],
        "targets_met": targets,
        "thresholds": {**TARGETS, "robot_NAV": TARGETS["NAV"], "ACC_OP": TARGETS["ACC"]},
        "robot_width_m": robot_width,
        "robot_navigation": report["robot"]["NAV"],
        "unreachable_regions": report["robot"].get("unreachable_regions", []),
        "evaluation_errors": report["errors"],
        "restricted_access": {name: value for name, value in details.get("ACC", {}).items()
                              if value.get("max") is not None and 0 <= value["max"] < TARGETS["ACC"]},
        "collisions": {name: value["colliding_with"]
                       for name, value in details.get("COL", {}).get("collision_results", {}).items()
                       if value["in_collision"]},
        "unsupported": [name for name, value in details.get("SUP", {}).items() if not value["supported"]],
        "out_of_bounds": [name for name, value in details.get("OOB", {}).items() if value["out_of_bound"]],
        "blocked_operations": {name: action for name, action in report["robot"]["actions"].items() if not action["passed"]},
    }


def rank_attempt(report, targets):
    scores = report["scores"]
    quality = sum(scores.get(key) or 0 for key in ("ACC", "NAV", "SUP"))
    quality -= sum(scores[key] if scores.get(key) is not None else 1 for key in ("COL", "OOB"))
    return (-len(report["errors"]), -sum(passed is False for passed in targets.values()),
            scores.get("CNT_declared") or 0, quality)


def score_attempt(config, directory, plan, annotation, textures):
    from agent_utils.sceneeval_adapter import evaluate

    plan_path = directory / "plan.json"
    report_path = directory / "metrics.json"
    if config.resume and not config.evaluate_existing and not config.texture_model:
        if (report_path.is_file() and plan_path.is_file() and read_json(plan_path) == plan
                and (directory / "mesh.json").is_file() and (directory / "room.blend").is_file()):
            report = read_json(report_path)
            if not report["errors"] and report["robot"].get("robot_width_m") == config.robot_width:
                return report
    if config.evaluate_existing:
        mesh = directory / "mesh.json"
    else:
        write_json(plan_path, plan)
        mesh = build_scene(config.blender, directory, plan=plan_path, textures=textures)
    with (directory / "sceneeval.log").open("w") as log, redirect_stdout(log), redirect_stderr(log):
        report = evaluate(mesh, config.sceneeval_root, annotation, config.robot_width)
    write_json(report_path, report)
    return report


def run_agent(description, directory, config, *, planner=None, authored_plan=None, annotation=None):
    """Run one scene, retaining attempts and selecting the best eligible result."""
    if not (planner or authored_plan or config.evaluate_existing):
        raise ValueError("A planner or authored plan is required to build the room.")
    directory.mkdir(parents=True, exist_ok=True)
    source = planner.model if planner else "authored_plan"
    result_path = directory / "result.json"
    if config.evaluate_existing and result_path.is_file():
        source = read_json(result_path).get("plan_source", source)
    (directory / "prompt.txt").write_text(description + "\n", encoding="utf-8")
    result = {"plan_source": source, "texture_model": config.texture_model, "attempts": []}
    if annotation:
        result.update(scene_id=int(annotation["ID"]), difficulty=annotation["Difficulty"])
        write_json(directory / "annotation.json", annotation)

    textures = {}
    if config.texture_model and not config.evaluate_existing:
        textures = room_textures(config.texture_model, directory / "textures", description)

    feedback = None
    baseline = None
    best = None
    for number in range(1, config.attempts + 1):
        attempt_dir = directory / f"attempt_{number:02d}"
        saved_plan = attempt_dir / "plan.json"
        input_plan = authored_plan(number) if authored_plan and not config.evaluate_existing else None
        if config.evaluate_existing and not saved_plan.is_file():
            break
        if input_plan is not None and number > 1 and not input_plan.is_file():
            break
        attempt_dir.mkdir(exist_ok=True)
        attempt = {"attempt": number}
        result["attempts"].append(attempt)
        plan = None
        try:
            if config.evaluate_existing or (config.resume and not authored_plan and saved_plan.is_file()):
                plan = validate_plan(read_json(saved_plan))
            elif input_plan is not None:
                plan = validate_plan(read_json(input_plan))
            else:
                plan = planner(description, feedback)
            categories, actions = inventory(plan)
            if baseline is None:
                baseline = categories, actions
            report = score_attempt(config, attempt_dir, plan, annotation, textures)
        except (ValueError, OSError, subprocess.SubprocessError, KeyError, IndexError) as error:
            attempt["error"] = f"{type(error).__name__}: {error}"
            feedback = {"error": str(error), "prior_plan": plan or (feedback or {}).get("prior_plan")}
            continue
        targets = quality_targets(report)
        robot_actions = report["robot"]["actions"].values()
        attempt.update(scores=report["scores"], targets=targets, errors=report["errors"],
                       operations_tested=len(robot_actions), operations_passed=sum(action["passed"] for action in robot_actions))
        feedback = geometry_feedback(plan, report, targets, config.robot_width)
        if not (baseline[0] <= categories and baseline[1] <= actions):
            regression = {
                "assets": dict(baseline[0] - categories),
                "operations": [{"category": category, "action": action, "missing": missing}
                               for (category, action), missing in (baseline[1] - actions).items()],
            }
            attempt["inventory_regression"] = regression
            feedback["inventory_regression"] = regression
            continue

        rank = rank_attempt(report, targets)
        if best is None or rank > best:
            best = rank
            result.update(selected_attempt=number, scores=report["scores"], targets=targets,
                          robot=report["robot"], errors=report["errors"],
                          generation_method=plan.get("generation_method", source),
                          supplemental_assets=sum(item.get("supplemental", False) for item in plan["assets"]),
                          planning_notes=plan.get("planning_notes", []), blend=f"attempt_{number:02d}/room.blend")
        if planner and not config.evaluate_existing and met_targets(attempt):
            break
    write_json(result_path, result)
    return result
