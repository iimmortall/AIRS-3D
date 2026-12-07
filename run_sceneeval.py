"""Compatibility entry point for the AIRS-3D SceneEval runner."""

from airs3d.agent import build_scene
from airs3d.benchmark import main


if __name__ == "__main__":
    raise SystemExit(main())
