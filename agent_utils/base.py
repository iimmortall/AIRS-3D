# Modified for AIRS-3D from Code-as-Room. See LICENSE for attribution.
"""Validation result shared by image pipeline stages."""

from dataclasses import dataclass, field
from typing import List


@dataclass
class ValidationResult:
    """Validation result"""
    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def __str__(self):
        if self.is_valid:
            return "Validation passed"
        return f"Validation failed:\n" + "\n".join(f"  - {e}" for e in self.errors)
