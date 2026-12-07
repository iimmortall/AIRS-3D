"""AIRS-3D command-line entry point."""

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from agent_utils.model_config import DEFAULT_GPT_IMAGE_MODEL, DEFAULT_TEXTURE_MODEL
from agent_utils.scene_plan import read_json, write_json
from airs3d.agent import AgentConfig, met_targets, run_agent
from airs3d.planner import RoomPlanner


def generation_options(parser):
    prompt = parser.add_mutually_exclusive_group()
    prompt.add_argument("--prompt", help="Text description of the room")
    prompt.add_argument("--prompt-file", type=Path, help="Read a scene description from a UTF-8 file")
    parser.add_argument("--image", type=Path, help="Top-down image for the multimodal planner")
    parser.add_argument("--plan", type=Path, help="Build and score a local room plan without the planning API")
    parser.add_argument("--output", required=True, type=Path, help="Directory for the plan, Blender scene and evaluation")
    parser.add_argument("--sceneeval-root", required=True, type=Path, help="Path to a SceneEval checkout")
    parser.add_argument("--blender", default=os.getenv("BLENDER_PATH", "blender"))
    parser.add_argument("--model", help="Planning model, defaulting to SCENEGEN_MODEL or the repository default")
    parser.add_argument("--texture-model", nargs="?", const=DEFAULT_TEXTURE_MODEL,
                        help=f"Generate floor and wall textures, optionally using {DEFAULT_GPT_IMAGE_MODEL}")
    parser.add_argument("--attempts", type=int, default=3, help="Maximum planning attempts, including the initial plan")
    parser.add_argument("--robot-width", type=float, default=.50, help="Robot footprint width in metres")
    parser.add_argument("--resume", action="store_true", help="Reuse attempts for the same brief and model")
    parser.add_argument("--require-quality", action="store_true", help="Exit with an error if the selected scene misses a target")


def run_generation(args, parser):
    if not (args.prompt or args.prompt_file or args.image or args.plan):
        parser.error("provide a room brief with --prompt, --prompt-file, --image or --plan")
    if args.plan and args.image:
        parser.error("--plan and --image are different inputs and cannot be used together")
    if args.attempts < 1 or not 0 < args.robot_width <= 2:
        parser.error("attempts must be positive and robot width must be in (0, 2] metres")
    if not shutil.which(args.blender):
        parser.error(f"Blender executable not found: {args.blender}")
    if not (args.sceneeval_root / "metrics" / "collision.py").is_file():
        parser.error("--sceneeval-root must point to a SceneEval checkout")
    try:
        description = args.prompt_file.read_text(encoding="utf-8").strip() if args.prompt_file else (args.prompt or "").strip()
        if not description and not (args.image or args.plan):
            parser.error("the scene description is empty")
        if not description:
            description = (f"Build the supplied room plan {args.plan.stem}." if args.plan
                           else "Plan the room shown in the supplied top-down image.")
        planner = None if args.plan else RoomPlanner(model=args.model, image=args.image)
        input_file = args.plan or args.image
        identity = {
            "brief": description,
            "mode": "plan" if args.plan else "image" if args.image else "text",
            "input_sha256": hashlib.sha256(input_file.read_bytes()).hexdigest() if input_file else None,
            "model": planner.model if planner else None,
            "texture_model": args.texture_model,
            "robot_width_m": args.robot_width,
            "sceneeval_root": str(args.sceneeval_root.resolve()),
        }
        args.output.mkdir(parents=True, exist_ok=True)
        manifest = args.output / "run.json"
        if any(args.output.iterdir()):
            if not args.resume or not manifest.is_file() or read_json(manifest) != identity:
                parser.error("choose an empty output directory, or use --resume with the original inputs and settings")
        else:
            write_json(manifest, identity)

        config = AgentConfig(
            sceneeval_root=args.sceneeval_root, blender=args.blender,
            attempts=1 if args.plan else args.attempts,
            robot_width=args.robot_width, texture_model=args.texture_model, resume=args.resume,
        )
        result = run_agent(description, args.output, config, planner=planner,
                           authored_plan=(lambda _: args.plan) if args.plan else None)
    except (OSError, ValueError) as error:
        parser.exit(1, f"AIRS-3D: {error}\n")

    print(json.dumps({"output": str(args.output.resolve()), **result}, indent=2, ensure_ascii=False))
    if "scores" not in result or result["errors"]:
        return 1
    return int(args.require_quality and not met_targets(result))


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] == "benchmark":
        from airs3d.benchmark import main as benchmark

        return benchmark(arguments[1:], prog="python -m airs3d benchmark")
    if arguments and arguments[0] == "image":
        from airs3d.image_pipeline import main as image_pipeline

        return image_pipeline(arguments[1:], prog="python -m airs3d image")
    if arguments and arguments[0] == "image-batch":
        from airs3d.image_batch import main as image_batch

        return image_batch(arguments[1:], prog="python -m airs3d image-batch")

    parser = argparse.ArgumentParser(prog="python -m airs3d", description="Build and evaluate indoor Blender scenes for robotics.")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="Generate, evaluate and revise a single room")
    generation_options(generate)
    commands.add_parser("benchmark", help="Run the agent over SceneEval annotations")
    commands.add_parser("image", help="Run the detailed top-down image-to-Blender pipeline")
    commands.add_parser("image-batch", help="Run the detailed image pipeline over a directory")
    args = parser.parse_args(arguments)
    return run_generation(args, generate)


if __name__ == "__main__":
    raise SystemExit(main())
