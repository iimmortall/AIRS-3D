# Modified for AIRS-3D from Code-as-Room. See LICENSE for attribution.
"""Compatibility entry point for AIRS-3D batch image generation."""

from airs3d.image_batch import build_run_dir, collect_images, main, slugify


if __name__ == "__main__":
    raise SystemExit(main())
