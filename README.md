# Agentic Indoor 3D Scene Generation for Robotics

**AIRS-3D** (Agentic Indoor Robotics Scenes in 3D) builds editable Blender scenes from room descriptions and top-down images. The agent measures what a robot can reach, checks placement against the resulting meshes, and uses the evaluation to revise the layout. Furniture and devices can include hinged doors, sliding drawers, buttons, and rotary controls.

[Project page](docs/index.html) · [Rendered videos](docs/index.html#videos) · [SceneEval-100 scores](docs/data/sceneeval-100.csv) · [Aggregate results](docs/data/sceneeval-100-summary.json) · [Citation](#citation)

[![Blender cutaway showing a furnished lounge, dining area, and kitchen](docs/assets/kitchen-dining-lounge.webp)](docs/index.html#videos)

## Scene gallery

The gallery uses hand-refined layouts based on three SceneEval-100 prompts. Each video starts with a camera sweep and shows a furniture operation up close. In the downloadable Blender files, play frames 1–41 to inspect the controls.

| Scene | Featured operation | Files |
| --- | --- | --- |
| 049 · Kitchen, dining and lounge | Hinged wine cooler door | [Video](docs/assets/videos/kitchen-dining-lounge.mp4) · [Blender](docs/assets/scene-049.blend) · [Plan](docs/demos/plan-049.json) |
| 041 · Bedroom and study | Sliding bedside drawer | [Video](docs/assets/videos/bedroom-study.mp4) · [Blender](docs/assets/scene-041.blend) · [Plan](docs/demos/plan-041.json) |
| 099 · Apartment suite | Sliding bathroom vanity drawer | [Video](docs/assets/videos/apartment-suite.mp4) · [Blender](docs/assets/scene-099.blend) · [Plan](docs/demos/plan-099.json) |

## How the agent works

1. **Plan.** Interpret the brief and optional top-down image. Lay out room zones, assets and support surfaces. Declare the robot spawn, functional sides and operable parts.
2. **Build.** Validate the JSON plan and assemble an editable `.blend` in headless Blender. Export asset meshes and sample the motion of declared controls.
3. **Evaluate.** Score navigation, object accessibility, support, collisions and boundary containment. Check if the robot can approach each control from its spawn and if the control can move without intersecting nearby geometry.
4. **Revise.** Send the measured failures and affected assets back to the planner. Preserve the categories and actions declared for required assets, then build and evaluate the revision. Keep all attempts and select the best eligible one.

The same loop serves single rooms and benchmark batches. The detailed image workflow also produces staged artifacts, including a scene graph, Blender code, materials and lighting. It extends the Code-as-Room workflow. [Code-as-Room paper](https://arxiv.org/abs/2605.18451)

## Installation

Use Python and Blender from the repository root. The Blender demos and geometry evaluation were tested with Python 3.12 and Blender 5.2.2. FFmpeg is only needed to encode gallery videos.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[eval,image]"

git clone https://github.com/3dlg-hcvc/SceneEval.git ../SceneEval
export SCENEEVAL_ROOT="$(cd ../SceneEval && pwd)"
export BLENDER_PATH=/path/to/blender
```

Set `BLENDER_PATH` to your executable, or leave it unset if `blender` is on your `PATH`. The example commands below use the SceneEval checkout you set above. Installation also provides the `airs3d` command.

## Quick start

### Build and score a room plan locally

This command uses a checked-in plan and runs without any API credentials.

```bash
python -m airs3d generate --plan docs/demos/plan-049.json \
  --sceneeval-root "$SCENEEVAL_ROOT" --output runs/local-049
```

The generated room is stored in `attempt_01/room.blend`. Each attempt also saves `plan.json`, `mesh.json`, `metrics.json` and logs. The run-level `result.json` points to the selected Blender file and records the scores and attempted revisions.

### Generate and revise a new room

Set `SCENEGEN_API_KEY` (or `OPENAI_API_KEY`) and, if you use a gateway, set `SCENEGEN_BASE_URL` to its OpenAI-compatible API base URL.

```bash
python -m airs3d generate \
  --prompt "Furnish a compact electronics lab with a workbench, accessible instrument controls, and clear aisles." \
  --sceneeval-root "$SCENEEVAL_ROOT" --output runs/electronics-lab
```

Use `--prompt-file brief.txt` to read a longer brief. Add `--image example/example1.png` to incorporate a top-down reference, or use the image by itself. The default limit is three attempts, including the first plan. Use `--attempts` to change the limit, `--resume` to continue a run with the same inputs, and `--require-quality` to fail the command when the selected scene misses an applicable threshold.

### Run the detailed image workflow

```bash
python -m airs3d image --image example/example1.png --output-dir runs/images
```

The image pipeline writes a final Blender script at `<run>/stage12_render/render_output.py`. Add `--detail-small-objects` to model small objects in more detail and `--sceneeval-root "$SCENEEVAL_ROOT"` to export and score the generated meshes. Use `python -m airs3d image --config example/pipeline_config.example.json` to start with the config template. The original `run_pipeline.py` and `batch_run_pipeline.py` entry points also support existing runs. [Image pipeline config example](example/pipeline_config.example.json)

Use `python -m airs3d image-batch --images-dir example --dry-run` to preview a batch. Remove `--dry-run` to generate the rooms under `runs/images/`, or pass `--output-root` to choose a destination.

### Configure models and textures

| Role | Repository default | Configuration |
| --- | --- | --- |
| Scene planning, image understanding and code generation | `gpt-6.2-sol` | Set `SCENEGEN_MODEL` or use `--model`. The endpoint must serve your configured model ID. |
| Wall and floor textures | `gemini-nano-banana-2.1` | For structured scenes, enable with `--texture-model`. Set `GEMINI_API_KEY` or `SCENEGEN_TEXTURE_API_KEY`. |
| Optional texture provider | `gpt-image-2.6-sunburst` | Use `--texture-model gpt-image-2.6-sunburst` or, for the detailed image workflow, `--stage11-texture-model gpt-image-2.6-sunburst`. |

Both texture providers accept a separate `SCENEGEN_TEXTURE_BASE_URL` and `SCENEGEN_TEXTURE_API_KEY`. Structured scenes use procedural materials by default. The detailed image workflow also handles rugs and wall art and uses existing textures and procedural materials when no image-generation key is set.

## SceneEval-100

The recorded run covers SceneEval-500 scene IDs 0–99. **All 100 selected scenes met the applicable targets** after evaluating authored procedural plans and their revisions. The API planning and repair path is available for new runs. An end-to-end API benchmark has yet to be run.

| Metric | Target | Mean | Worst scene | Passed |
| --- | ---: | ---: | ---: | ---: |
| Object accessibility (ACC) | ≥ 90% | 99.74% | 90.00% | 100/100 |
| Scene navigability (NAV) | ≥ 98% | 99.999% | 99.99% | 100/100 |
| Robot navigation (0.50 m footprint) | ≥ 98% | 99.97% | 99.01% | 100/100 |
| Object collision rate (COL) | ≤ 5% | 0.00% | 0.00% | 100/100 |
| Object support rate (SUP) | ≥ 95% | 100.00% | 100.00% | 100/100 |
| Objects out of bounds (OOB) | ≤ 5% | 0.00% | 0.00% | 100/100 |
| Distinct mesh assets (ASSETS) | ≥ 50 | 50 | 50 | 100/100 |
| Device operation (ACC_OP) | ≥ 90% | 100.00% | 100.00% | 66/66 |

- ACC and SUP apply SceneEval's geometry checks using declared functional sides and support types. COL and OOB are rates over assets, so lower is better.
- The robot check measures reachable free floor area from the declared spawn using a fixed footprint. ACC_OP covers approach and scripted control motion. **150 of 150** declared operations passed across 66 scenes. Manipulator dynamics and grasp execution remain outside this evaluation.
- ASSETS counts distinct mesh groups, including **42.09 supplemental assets per scene on average**. Exact declared-category count agreement (`CNT_declared`) averaged **76.63%**.

[Per-scene CSV](docs/data/sceneeval-100.csv) · [Aggregate JSON](docs/data/sceneeval-100-summary.json)

### Run a benchmark

Download `SceneEval-500_v250610.zip` from the official release. The runner accepts the archive or its `annotations.csv`. [SceneEval-500 release](https://github.com/3dlg-hcvc/SceneEval/releases/tag/SceneEval-500_v250610)

```bash
python -m airs3d benchmark --annotations /path/to/SceneEval-500_v250610.zip \
  --sceneeval-root "$SCENEEVAL_ROOT" --sceneeval-100 --output runs/sceneeval-100
```

Use `--scene-ids 41 49 99` in place of `--sceneeval-100` to run a subset. For authored plans, pass `--plans /path/to/plans` with files named `scene_NNN.json` and optional revisions named `scene_NNN_attempt_02.json`, and so on. To rescore an existing output directory, pass `--evaluate-existing`. The runner writes `REPORT.md`, `per_scene.csv`, `summary.json`, and `failures.json` at the run root. This checkout includes the score files and gallery plans. Reproducing the recorded benchmark meshes requires the original authored plans or archived attempt outputs.

## Rebuild a gallery video

```bash
mkdir -p runs/gallery
blender --background --python docs/demos/build_gallery.py -- \
  --plan docs/demos/plan-049.json --output runs/gallery/scene-049.blend
blender --background runs/gallery/scene-049.blend --python docs/demos/render_video.py -- \
  --case 049 --output runs/gallery/frames-049
ffmpeg -framerate 16 -start_number 1 -i runs/gallery/frames-049/%04d.png \
  -c:v libx264 -pix_fmt yuv420p -movflags +faststart runs/gallery/kitchen-dining-lounge.mp4
```

## Repository layout

| Path | Purpose |
| --- | --- |
| [`airs3d/`](airs3d/) | Agent loop, multimodal planner, image workflows, benchmark workers and CLI |
| [`agent_utils/`](agent_utils/) | Blender builder, geometry evaluator, and detailed image stages |
| [`agent_prompt/`](agent_prompt/) | Prompt templates used by the detailed image pipeline |
| [`docs/`](docs/) | Academic project page, demo source plans, assets, and benchmark scores |

## License

This repository is licensed under Apache 2.0. AIRS-3D adapts the Code-as-Room image pipeline and adds structured room generation, robot-focused geometry checks, and a repair loop. [License and upstream copyright notice](LICENSE)

## Citation

Draft citation for the AIRS-3D project page. The public URL will be added at release.

```bibtex
@misc{airs3d2026,
  title        = {{AIRS-3D}: Agentic Indoor 3D Scene Generation for Robotics},
  author       = {Wang, Yujin and Lian, Zhuming},
  year         = {2026},
  howpublished = {Research project page},
  url          = {<public AIRS-3D project URL>}
}
```

## References

- Yang et al. *Code-as-Room: Generating 3D Rooms from Top-Down View Images via Agentic Code Synthesis*. 2026. [Paper](https://arxiv.org/abs/2605.18451) · [Project page](https://code-as-room.github.io/)
- Tam et al. *SceneEval: Evaluating Semantic Coherence in Text-Conditioned 3D Indoor Scene Synthesis*. WACV 2026. [Paper](https://arxiv.org/abs/2503.14756) · [Evaluation code](https://github.com/3dlg-hcvc/SceneEval)

```bibtex
@article{yang2026codeasroom,
  title = {Code-as-Room: Generating 3D Rooms from Top-Down View Images via Agentic Code Synthesis},
  author = {Yang, Yixuan and Luo, Zhen and Gan, Wanshui and Hao, Jinkun and Lu, Junru and Yan, Jinghao and Lyu, Zhaoyang and Xu, Xudong},
  journal = {arXiv preprint arXiv:2605.18451},
  year = {2026},
  url = {https://arxiv.org/abs/2605.18451}
}

@inproceedings{tam2026sceneeval,
  title = {SceneEval: Evaluating Semantic Coherence in Text-Conditioned 3D Indoor Scene Synthesis},
  author = {Tam, Hou In Ivan and Pun, Hou In Derek and Wang, Austin T. and Chang, Angel X. and Savva, Manolis},
  booktitle = {IEEE/CVF Winter Conference on Applications of Computer Vision},
  year = {2026},
  doi = {10.1109/WACV61042.2026.00710},
  url = {https://arxiv.org/abs/2503.14756}
}
```
