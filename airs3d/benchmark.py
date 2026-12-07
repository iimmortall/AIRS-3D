"""Generate text-conditioned room plans and benchmark their actual Blender meshes."""

import argparse
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent_utils.model_config import DEFAULT_GPT_IMAGE_MODEL, DEFAULT_TEXTURE_MODEL
from agent_utils.scene_plan import TARGETS, read_json, write_json
from airs3d.agent import AgentConfig, met_targets, run_agent
from airs3d.planner import RoomPlanner

SCENE_IDS = (24, 74, 77, 81, 82, 85, 87, 89, 341, 358)


def load_scenes(path):
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive, archive.open("annotations.csv") as raw:
            rows = list(csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")))
    else:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
    return {int(row["ID"]): row for row in rows}


def authored_plan_path(directory, scene_id, number):
    revision = "" if number == 1 else f"_attempt_{number:02d}"
    return directory / f"scene_{scene_id:03d}{revision}.json"


def run_case(payload):
    scene_id, annotation, args = payload
    planner = RoomPlanner() if not (args.plans or args.evaluate_existing) else None
    authored_plan = None
    if args.plans:
        authored_plan = lambda number: authored_plan_path(args.plans, scene_id, number)
    config = AgentConfig(
        sceneeval_root=args.sceneeval_root, blender=args.blender,
        attempts=args.attempts, robot_width=args.robot_width,
        texture_model=args.texture_model, resume=args.resume,
        evaluate_existing=args.evaluate_existing,
    )
    return run_agent(annotation["Description"], args.output / f"scene_{scene_id:03d}", config,
                     planner=planner, authored_plan=authored_plan, annotation=annotation)


def run_worker(args, scene_id):
    case = args.output / f"scene_{scene_id:03d}"
    command = [sys.executable, "-m", "airs3d.benchmark", "--output", str(args.output),
               "--annotations", str(args.annotations), "--sceneeval-root", str(args.sceneeval_root),
               "--blender", args.blender, "--robot-width", str(args.robot_width),
               "--attempts", str(args.attempts), "--worker", str(scene_id)]
    if args.plans:
        command += ["--plans", str(args.plans)]
    if args.texture_model:
        command += ["--texture-model", args.texture_model]
    if args.evaluate_existing:
        command.append("--evaluate-existing")
    if args.resume:
        command.append("--resume")
    process = subprocess.run(command, cwd=Path(__file__).resolve().parents[1],
                             env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
                             capture_output=True, text=True)
    if process.returncode:
        return {"scene_id": scene_id, "error": (process.stderr or process.stdout).strip()[-2000:]}
    return read_json(args.output / f"scene_{scene_id:03d}" / "result.json")


def summarize(results):
    keys = [*TARGETS, "CNT_declared", "robot_NAV", "ACC_OP"]
    averages = {}
    for key in keys:
        if key in ("robot_NAV", "ACC_OP"):
            metric = "NAV" if key == "robot_NAV" else key
            values = [row.get("robot", {}).get(metric) for row in results]
        else:
            values = [row.get("scores", {}).get(key) for row in results]
        available = [value for value in values if value is not None]
        averages[key] = {"mean": sum(available) / len(available) if available else None, "scenes": len(available),
                         "minimum": min(available, default=None), "maximum": max(available, default=None)}
    actions = [action for row in results for action in row.get("robot", {}).get("actions", {}).values()]
    return {"scene_count": len(results), "scored_scenes": sum("scores" in row for row in results),
            "passing_scenes": sum(met_targets(row) for row in results),
            "target_values": TARGETS, "average": averages,
            "operation_totals": {"tested": len(actions), "passed": sum(action["passed"] for action in actions)},
            "results": results}


def write_report(directory, report, dataset_name):
    """Publish scored coverage, failed thresholds, and per-scene artifact paths."""
    rows = report["results"]
    columns = ["scene_id", "difficulty", "generation_method", *report["average"],
               "supplemental_assets", "operations_passed", "operations_tested", "failed_targets", "errors", "blend"]
    failures = []
    with (directory / "per_scene.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            scene_id = row["scene_id"]
            targets = [name for name, passed in row.get("targets", {}).items() if passed is False]
            errors = row.get("errors") or row.get("error")
            if "scores" not in row and not errors:
                errors = [a["error"] for a in row.get("attempts", []) if "error" in a]
            if targets or errors or "scores" not in row:
                failures.append({"scene_id": scene_id, "missed_targets": targets, "errors": errors})
            robot = row.get("robot", {})
            actions = robot.get("actions", {}).values()
            writer.writerow({"scene_id": scene_id, "difficulty": row.get("difficulty"),
                             "generation_method": row.get("generation_method", row.get("plan_source")),
                             **row.get("scores", {}), "robot_NAV": robot.get("NAV"), "ACC_OP": robot.get("ACC_OP"),
                             "supplemental_assets": row.get("supplemental_assets"),
                             "operations_passed": sum(action["passed"] for action in actions),
                             "operations_tested": len(actions), "failed_targets": ", ".join(targets),
                             "errors": json.dumps(errors, ensure_ascii=False) if errors else "",
                             "blend": f"scene_{scene_id:03d}/{row['blend']}" if row.get("blend") else ""})
    write_json(directory / "failures.json", failures)

    lines = [f"# {dataset_name} evaluation", "",
             f"Scored {report['scored_scenes']} of {report['scene_count']} scenes. "
             f"{report['passing_scenes']} met all applicable targets.", "",
             "| Metric | Mean | Minimum | Maximum | Scored | Passed target |", "|---|---:|---:|---:|---:|---:|"]
    for key, metrics in report["average"].items():
        def display(value):
            if value is None:
                return "—"
            return f"{value:.2f}" if key == "ASSETS" else f"{value:.2%}"
        applicable = [row["targets"][key] for row in rows if row.get("targets", {}).get(key) is not None]
        passed = f"{sum(applicable)}/{len(applicable)}" if applicable else "—"
        lines.append(f"| {key} | {display(metrics['mean'])} | {display(metrics['minimum'])} | "
                     f"{display(metrics['maximum'])} | {metrics['scenes']} | {passed} |")
    totals = report["operation_totals"]
    lines += ["", f"Operational checks passed {totals['passed']} of {totals['tested']} declared actions.", "",
              "| Difficulty | Scored | Passed |", "|---|---:|---:|"]
    failed_ids = {row["scene_id"] for row in failures}
    for difficulty in ("easy", "medium", "hard"):
        group = [row for row in rows if row.get("difficulty") == difficulty]
        if group:
            lines.append(f"| {difficulty} | {sum('scores' in row for row in group)}/{len(group)} | "
                         f"{sum(row['scene_id'] not in failed_ids for row in group)}/{len(group)} |")
    lines += ["", "See [per_scene.csv](per_scene.csv), [failures.json](failures.json), and [summary.json](summary.json).", "",
              "ACC and SUP use the upstream geometry calculations with declared semantic labels. "
              "CNT_declared uses exact declared categories. ACC_OP checks approach and animated control motion. "
              "Robot navigation uses the configured base width and a nominal height envelope. "
              "The action checks do not model a specific manipulator or grasp dynamics."]
    methods = sorted({row["generation_method"] for row in rows if row.get("generation_method")})
    if methods:
        lines += ["", "Plan provenance: " + ", ".join(methods) + "."]
    baseline_path = directory / "baseline" / "summary.json"
    if baseline_path.is_file():
        baseline = read_json(baseline_path)
        prior, final = baseline["operation_totals"], report["operation_totals"]
        lines += ["", "## Baseline and revisions", "",
                  f"Overall scene passes changed from {baseline['passing_scenes']} to {report['passing_scenes']}. "
                  f"Passed operation checks changed from {prior['passed']}/{prior['tested']} to {final['passed']}/{final['tested']}.", "",
                  "Revisions preserve baseline attempts in each scene directory. "
                  "See [the baseline report](baseline/REPORT.md)."]
    (directory / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None, *, prog=None):
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    parser.add_argument("--annotations", required=True, type=Path, help="Official annotations.csv or release ZIP")
    parser.add_argument("--sceneeval-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--blender", default=os.getenv("BLENDER_PATH", "blender"))
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--scene-ids", type=int, nargs="+")
    selection.add_argument("--sceneeval-100", action="store_true", help="Evaluate the official scene IDs 0 through 99")
    parser.add_argument("--plans", type=Path, help="Read scene_NNN.json plans instead of calling the API")
    parser.add_argument("--texture-model", nargs="?", const=DEFAULT_TEXTURE_MODEL,
                        help=f"Enable {DEFAULT_TEXTURE_MODEL} or select {DEFAULT_GPT_IMAGE_MODEL}")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--robot-width", type=float, default=.50)
    parser.add_argument("--evaluate-existing", action="store_true", help="Rescore meshes from prior attempts in the output directory")
    parser.add_argument("--resume", action="store_true", help="Reuse complete matching cases in the output directory")
    parser.add_argument("--archive-baseline", action="store_true", help="Preserve the existing report before writing a revised report")
    parser.add_argument("--require-quality", action="store_true", help="Fail if a scene misses an applicable threshold")
    parser.add_argument("--worker", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if min(args.jobs, args.attempts) <= 0 or not 0 < args.robot_width <= 2:
        parser.error("jobs and attempts must be positive and robot width must be in (0, 2] metres")
    blender = shutil.which(args.blender)
    if not blender:
        parser.error(f"Blender executable not found: {args.blender}")
    args.blender = str(Path(blender).resolve())
    args.annotations = args.annotations.resolve()
    args.sceneeval_root = args.sceneeval_root.resolve()
    args.output = args.output.resolve()
    if args.plans:
        args.plans = args.plans.resolve()
    if not (args.sceneeval_root / "metrics" / "collision.py").is_file():
        parser.error("--sceneeval-root must point to the official SceneEval checkout")
    if not args.plans and not args.evaluate_existing and not (os.getenv("OPENAI_API_KEY") or os.getenv("SCENEGEN_API_KEY")):
        parser.error("Set OPENAI_API_KEY or supply authored plans using --plans")
    rows = load_scenes(args.annotations)
    if args.worker is not None:
        run_case((args.worker, rows[args.worker], args))
        return 0
    scene_ids = range(100) if args.sceneeval_100 else args.scene_ids or SCENE_IDS
    if len(set(scene_ids)) != len(scene_ids) or any(i not in rows for i in scene_ids):
        parser.error("scene IDs must be unique and present in the annotations")
    args.output.mkdir(parents=True, exist_ok=True)
    archive = args.output / "baseline"
    if args.archive_baseline and (args.output / "summary.json").is_file() and not (archive / "summary.json").exists():
        archive.mkdir(exist_ok=True)
        for artifact in ("REPORT.md", "selection.json", "summary.json", "per_scene.csv", "failures.json"):
            path = args.output / artifact
            if path.is_file():
                shutil.copyfile(path, archive / artifact)
    write_json(args.output / "selection.json", [rows[i] for i in scene_ids])
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        results = []
        for result in executor.map(lambda scene_id: run_worker(args, scene_id), scene_ids):
            results.append(result)
            if len(results) % 10 == 0 or len(results) == len(scene_ids):
                print(f"Finished {len(results)}/{len(scene_ids)} scenes", flush=True)
    report = summarize(results)
    write_json(args.output / "summary.json", report)
    write_report(args.output, report, "SceneEval-100" if args.sceneeval_100 else "SceneEval")
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, indent=2))
    if args.require_quality and report["passing_scenes"] != len(results):
        return 1
    return 0 if report["scored_scenes"] == len(results) and all(not row.get("errors") for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
