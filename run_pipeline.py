# Modified for AIRS-3D from Code-as-Room. See LICENSE for attribution.
"""Compatibility entry point for the AIRS-3D image pipeline."""

from airs3d.image_pipeline import (
    PipelineConfig, UnifiedPipeline, clear_memory, clear_stage_memory, list_all_runs,
    main, run_full_pipeline, run_stage1_only, run_stage1_to_4, show_memory_status,
)


if __name__ == "__main__":
    raise SystemExit(main())
