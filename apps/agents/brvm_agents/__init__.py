"""brvm_agents — agents d'analyse BRVM (Risk Manager : Safety Score)."""

from __future__ import annotations

from .safety import compute_metrics, safety_scores

__all__ = ["compute_metrics", "safety_scores"]
__version__ = "0.1.0"
