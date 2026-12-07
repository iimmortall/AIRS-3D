# Modified for AIRS-3D from Code-as-Room. See LICENSE for attribution.
"""Run the detailed image pipeline over a directory of reference images."""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from itertools import count
from pathlib import Path
from typing import Any

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def collect_images(images_dir: Path) -> list[Path]:
    if not images_dir.is_dir():
        raise FileNotFoundError(f"Images directory not found: {images_dir}")
    files = []
    for p in sorted(images_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
            files.append(p)
    return files


# ---------------------------------------------------------------------------
# Naming helpers (kept tiny on purpose; no exotic chars survive)
# ---------------------------------------------------------------------------
def slugify(s: str | None, *, fallback: str = "") -> str:
    """Filesystem-safe slug.

    Strips brackets / Chinese brackets, replaces whitespace and path
    separators with '_', drops anything outside [A-Za-z0-9_.-].
    Returns ``fallback`` if the result is empty.
    """
    if not s:
        return fallback
    s = re.sub(r"[\[\]\(\)\{\}【】（）]", "", s)
    s = re.sub(r"[\s/\\]+", "_", s)
    s = re.sub(r"[^A-Za-z0-9_.\-]", "", s)
    s = s.strip("_-.")
    return s or fallback


def build_run_dir(
    output_root: Path,
    model_slug: str,
    label_slug: str,
    image_path: Path,
    timestamp: str | None = None,
) -> Path:
    """Compose the per-image run directory under (model)/(label)/run_<ts>_<stem>."""
    ts = timestamp or time.strftime("%Y%m%d_%H%M%S")
    stem = image_path.stem[:50].rstrip("_-")
    parts: list[Path] = [output_root]
    if model_slug:
        parts.append(Path(model_slug))
    if label_slug:
        parts.append(Path(label_slug))
    parts.append(Path(f"run_{ts}_{stem}"))
    out = parts[0]
    for p in parts[1:]:
        out = out / p
    return out


def available_run_dir(path: Path, planned: set[Path], *, reserve: bool = False) -> Path:
    for index in count(1):
        candidate = path if index == 1 else path.with_name(f"{path.name}_{index}")
        if candidate in planned:
            continue
        if reserve:
            try:
                candidate.mkdir(parents=True)
            except FileExistsError:
                continue
        elif candidate.exists():
            continue
        return candidate


def _classify_pipeline_outcome(
    result: dict, end_stage: int
) -> tuple[str, str]:
    """Report a usable final script with a low Stage 3 score as partial."""
    if result.get("success"):
        return "ok", ""

    stages = result.get("stages") or {}
    failed = sorted(
        k for k, v in stages.items()
        if isinstance(v, dict) and v.get("success") is False
    )

    final_stage = stages.get(f"stage{end_stage}")
    end_ok = isinstance(final_stage, dict) and final_stage.get("success") is True

    stage3_score = (stages.get("stage3") or {}).get("score")
    if (
        failed == ["stage3"]
        and end_ok
        and stage3_score is not None
    ):
        return "partial", (
            f"Stage 3 score {stage3_score:.2f} below threshold; "
            "Stages 4..end completed."
        )

    if failed:
        return "failed", "failed stages: " + ",".join(failed)
    return "failed", "pipeline reported failure"


def _run_one_image(payload: dict) -> dict:
    """Run a single image in an isolated process with its own log."""
    image_path: str = payload["image_path"]
    run_dir: str = payload["run_dir"]
    pipeline_kwargs: dict = payload["pipeline_kwargs"]

    log_path = Path(run_dir) / "run.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    status = "failed"
    err_msg = ""
    try:
        # Line-buffered (buffering=1) so a `tail -f` on the log file
        # streams output in real time even though we're inside a worker.
        with open(log_path, "w", encoding="utf-8", buffering=1) as logf:
            old_out, old_err = sys.stdout, sys.stderr
            sys.stdout = logf
            sys.stderr = logf
            try:
                from airs3d.image_pipeline import run_full_pipeline
                result = run_full_pipeline(
                    image_path=image_path,
                    output_dir=run_dir,
                    **pipeline_kwargs,
                )
                end_stage = pipeline_kwargs.get("end_stage", 11)
                status, note = _classify_pipeline_outcome(result, end_stage)
                err_msg = note
            finally:
                sys.stdout = old_out
                sys.stderr = old_err
    except Exception as e:  # noqa: BLE001
        # Capture the traceback into the log too — by now stdout is
        # restored, so we open the log in append mode and dump it.
        import traceback
        try:
            with open(log_path, "a", encoding="utf-8") as logf:
                logf.write("\n=== Worker exception ===\n")
                traceback.print_exc(file=logf)
        except Exception:  # noqa: BLE001
            pass
        status = "failed"
        err_msg = f"{type(e).__name__}: {e}"

    return {
        "image_name": Path(image_path).name,
        "status": status,
        "success": status == "ok",
        "elapsed": time.perf_counter() - t0,
        "error": err_msg,
        "run_dir": run_dir,
        "log_path": str(log_path),
    }


def main(argv=None, *, prog=None) -> int:
    default_images = PROJECT_ROOT / "generated_images"

    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=default_images,
        help="Directory containing input images",
    )
    parser.add_argument("--start", type=int, default=1, choices=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
    parser.add_argument("--end", type=int, default=12, choices=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
    parser.add_argument("--max-iter", type=int, default=5)
    parser.add_argument("--no-iterate", action="store_true", help="Stage3 single pass")
    parser.add_argument("--enable-rotation", action="store_true", help="Enable rotation correction after Stage3")
    parser.add_argument("--no-rotation", action="store_true", help="Disable rotation correction after Stage3")
    parser.add_argument("--rotation-iter", type=int, default=3, help="Rotation correction iterations")
    parser.add_argument("--parallel", type=int, default=8, help="Stage 6 geometry parallel workers")
    parser.add_argument("--no-compress", action="store_true")
    parser.add_argument("--image-target-kb", type=int, default=1024)
    parser.add_argument("--model", type=str, default=None, help="Global LLM model name (overrides default)")
    parser.add_argument("--base-url", type=str, default=None, help="Global API base URL (overrides default)")
    parser.add_argument("--api-key", type=str, default=None, help="Global API key (overrides default)")
    parser.add_argument("--blender", help="Blender executable (default: BLENDER_PATH or blender on PATH)")
    parser.add_argument("--stage11-texture-model", help="Image model override for Stage 11")
    parser.add_argument("--sceneeval-root", help="Official SceneEval checkout for evaluating generated scenes")
    parser.add_argument("--require-quality", action="store_true", help="Require SceneEval geometry targets to pass")
    # Output-organisation knobs (v3, 2026-05-02)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=None,
        help="Root for batch outputs (default: runs/images in the working directory)",
    )
    parser.add_argument(
        "--label",
        type=str,
        default="",
        help="Image-class label, becomes a sub-directory (e.g. 'bedroom', 'kitchen_v2')",
    )
    parser.add_argument(
        "--model-tag",
        type=str,
        default=None,
        help="Override the auto-derived model directory name (defaults to slug of --model, "
             "or 'default' when --model is omitted)",
    )
    parser.add_argument(
        "--max-concurrent",
        "-j",
        type=int,
        default=1,
        help=(
            "Run this many pipelines in parallel via ProcessPoolExecutor. "
            "Default 1 = sequential (legacy behaviour). Each worker writes its "
            "full pipeline log to <run_dir>/run.log; the parent terminal only "
            "shows one summary line per finished image. NOTE: each worker can "
            "spawn a Blender subprocess (Stage 3) and call LLM APIs — keep this "
            "small enough to respect (a) your machine's RAM/CPU and (b) the API "
            "rate limit. 2-4 is a safe starting point on a 16GB box."
        ),
    )
    parser.add_argument("--quiet", "-q", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--stop-on-error", action="store_true")
    args = parser.parse_args(argv)
    images_dir = args.images_dir
    if not images_dir.is_absolute():
        images_dir = (Path.cwd() / images_dir).resolve()

    if args.start > args.end:
        print(f"--start ({args.start}) must be <= --end ({args.end})", file=sys.stderr)
        return 2
    if args.require_quality and not args.sceneeval_root:
        parser.error("--require-quality needs --sceneeval-root")

    try:
        images = collect_images(images_dir)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 1

    if not images:
        print(f"No images found in {images_dir}", file=sys.stderr)
        return 1

    # Resolve naming: --model-tag wins; else slugify --model; else "default".
    if args.model_tag:
        model_slug = slugify(args.model_tag, fallback="default")
    elif args.model:
        model_slug = slugify(args.model, fallback="default")
    else:
        model_slug = "default"
    label_slug = slugify(args.label, fallback="")

    output_root = args.output_root
    if output_root is None:
        output_root = (Path.cwd() / "runs" / "images").resolve()
    if not output_root.is_absolute():
        output_root = (Path.cwd() / output_root).resolve()

    print(f"Found {len(images)} image(s) in {images_dir}")
    print(f"Output root : {output_root}")
    print(f"Model dir   : {model_slug}")
    print(f"Label dir   : {label_slug or '(none)'}")
    print()
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    plan = []
    planned_dirs = set()
    for image_path in images:
        path = build_run_dir(output_root, model_slug, label_slug, image_path, timestamp)
        run_dir = available_run_dir(path, planned_dirs)
        planned_dirs.add(run_dir)
        plan.append((image_path, run_dir))
        print(f"  - {image_path.name}\n      -> {run_dir.relative_to(output_root)}")

    if args.dry_run:
        return 0

    # Build the kwargs dict we'll forward to run_full_pipeline ONCE here so
    # both the sequential and the parallel path send identical settings.
    pipeline_kwargs: dict[str, Any] = dict(
        start_stage=args.start,
        end_stage=args.end,
        max_iterations=args.max_iter,
        stage3_iterate=not args.no_iterate,
        stage3_rotation=args.enable_rotation and not args.no_rotation,
        stage3_rotation_iterations=args.rotation_iter,
        stage8_parallel=args.parallel,
        compress_image=not args.no_compress,
        image_target_kb=args.image_target_kb,
        verbose=not args.quiet,
        sceneeval_root=args.sceneeval_root,
        require_quality=args.require_quality,
    )
    if args.model:
        pipeline_kwargs["model"] = args.model
    if args.base_url:
        pipeline_kwargs["base_url"] = args.base_url
    if args.api_key:
        pipeline_kwargs["api_key"] = args.api_key
    if args.blender:
        pipeline_kwargs["blender_path"] = args.blender
    if args.stage11_texture_model:
        pipeline_kwargs["stage11_texture_model"] = args.stage11_texture_model

    bucket = (
        output_root / model_slug / label_slug
        if label_slug else output_root / model_slug
    )

    ok = 0
    partial = 0
    partial_runs: list[tuple[str, str]] = []  # not failures, but worth noting
    failed: list[tuple[str, str]] = []

    # ------------------------------------------------------------------
    # Sequential path: keeps full pipeline output streaming to terminal.
    # This stays the default (--max-concurrent=1) so existing callers see
    # zero behaviour change.
    # ------------------------------------------------------------------
    if args.max_concurrent <= 1:
        from airs3d.image_pipeline import run_full_pipeline  # noqa: WPS433

        for i, (image_path, planned_dir) in enumerate(plan, start=1):
            planned_dirs.remove(planned_dir)
            run_dir = available_run_dir(planned_dir, planned_dirs, reserve=True)

            print("\n" + "=" * 72)
            print(f"[{i}/{len(images)}] Running pipeline: {image_path}")
            print(f"           -> {run_dir}")
            print("=" * 72)

            t0 = time.perf_counter()
            try:
                result = run_full_pipeline(
                    image_path=str(image_path),
                    output_dir=str(run_dir),
                    **pipeline_kwargs,
                )
                elapsed = time.perf_counter() - t0
                status, note = _classify_pipeline_outcome(
                    result, args.end
                )
                if status == "ok":
                    ok += 1
                    print(f"OK in {elapsed:.1f}s  ({run_dir})")
                elif status == "partial":
                    partial += 1
                    partial_runs.append((image_path.name, note))
                    print(
                        f"PARTIAL in {elapsed:.1f}s  ({run_dir})\n"
                        f"          note: {note}"
                    )
                else:
                    failed.append((image_path.name, note or "pipeline reported failure"))
                    print(f"FAILED in {elapsed:.1f}s  ({run_dir})")
                    if args.stop_on_error:
                        return 1
            except Exception as e:  # noqa: BLE001
                elapsed = time.perf_counter() - t0
                failed.append((image_path.name, str(e)))
                print(f"ERROR after {elapsed:.1f}s: {e}  ({run_dir})")
                if args.stop_on_error:
                    return 1

    # ------------------------------------------------------------------
    # Parallel path: ProcessPoolExecutor, one worker process per image.
    # Each worker redirects its (very chatty) pipeline output to
    # <run_dir>/run.log; we only print a one-line summary per image as it
    # finishes. Use ProcessPoolExecutor (not ThreadPool) because:
    #   - pipelines spawn Blender subprocesses (Stage 3) that are easier
    #     to manage and clean up via process isolation
    #   - several internal stages already use ThreadPoolExecutor; nesting
    #     threads inside the same interpreter would amplify GIL contention
    #   - process boundaries protect against state bleed in singleton-ish
    #     modules (Memory caches, llm_client retry counters, etc.)
    # ------------------------------------------------------------------
    else:
        # Pre-compute every image's run_dir + payload UP FRONT so that
        # output directories are created before workers start (avoids two
        # workers racing to mkdir the same parent layer).
        payloads: list[dict] = []
        for image_path, planned_dir in plan:
            planned_dirs.remove(planned_dir)
            run_dir = available_run_dir(planned_dir, planned_dirs, reserve=True)
            payloads.append({
                "image_path": str(image_path),
                "run_dir": str(run_dir),
                "pipeline_kwargs": pipeline_kwargs,
            })

        n_workers = min(args.max_concurrent, len(payloads))
        print()
        print("=" * 72)
        print(f"Parallel batch: {len(payloads)} image(s), {n_workers} worker(s)")
        print(f"Per-image logs : <run_dir>/run.log   (use `tail -f` to watch)")
        print("=" * 72)

        done = 0
        t_batch = time.perf_counter()
        with ProcessPoolExecutor(max_workers=n_workers) as ex:
            future_to_name: dict = {}
            for p in payloads:
                fut = ex.submit(_run_one_image, p)
                future_to_name[fut] = p["image_path"]

            try:
                for fut in as_completed(future_to_name):
                    done += 1
                    try:
                        r = fut.result()
                    except Exception as e:  # noqa: BLE001
                        # The worker itself returns errors as a dict; an
                        # exception here means pickling/IPC blew up.
                        name = Path(future_to_name[fut]).name
                        failed.append((name, f"worker IPC error: {e}"))
                        print(f"[{done}/{len(payloads)}] IPC-FAIL  {name}: {e}")
                        if args.stop_on_error:
                            for f in future_to_name:
                                f.cancel()
                            break
                        continue

                    status = r.get("status") or ("ok" if r.get("success") else "failed")
                    tag = {
                        "ok": "OK     ",
                        "partial": "PARTIAL",
                        "failed": "FAILED ",
                    }.get(status, "FAILED ")
                    msg = (
                        f"[{done}/{len(payloads)}] {tag}  "
                        f"{r['elapsed']:6.1f}s  {r['image_name']}"
                    )
                    if status == "ok":
                        ok += 1
                        print(msg)
                    elif status == "partial":
                        partial += 1
                        partial_runs.append((r["image_name"], r["error"]))
                        print(f"{msg}\n          note:  {r['error']}")
                        print(f"          log:   {r['log_path']}")
                    else:
                        failed.append((r["image_name"], r["error"]))
                        print(f"{msg}\n          error: {r['error']}")
                        print(f"          log:   {r['log_path']}")
                        if args.stop_on_error:
                            for f in future_to_name:
                                f.cancel()
                            break
            except KeyboardInterrupt:
                print("\n^C received — cancelling pending workers...", file=sys.stderr)
                for f in future_to_name:
                    f.cancel()
                raise

        batch_elapsed = time.perf_counter() - t_batch
        print(f"\n(parallel batch wall-time: {batch_elapsed:.1f}s)")

    # ------------------------------------------------------------------
    # Final summary (shared by both paths)
    # ------------------------------------------------------------------
    # `ok` counts strict full-pipeline successes. `partial` counts runs
    # where only Stage 3 fell short of its score threshold but the rest
    # of the pipeline still produced a renderable script — the user
    # explicitly asked NOT to flag those as batch failures.
    usable = ok + partial
    print("\n" + "=" * 72)
    if partial:
        print(
            f"Batch finished: {usable}/{len(images)} usable  "
            f"({ok} clean + {partial} partial), "
            f"{len(failed)} failed"
        )
    else:
        print(f"Batch finished: {ok}/{len(images)} succeeded")
    print(f"Output bucket : {bucket}")
    if partial_runs:
        print("Partial (Stage 3 below threshold but pipeline completed):")
        for name, reason in partial_runs:
            print(f"  - {name}: {reason}")
    if failed:
        print("Failed:")
        for name, reason in failed:
            print(f"  - {name}: {reason}")
    print("=" * 72)

    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
