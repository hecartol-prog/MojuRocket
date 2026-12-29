from __future__ import annotations

"""ML inference integration into the cost calculation pipeline.

Blends the parametric engine output with ML correction:
  final = parametric * (1 + alpha * ml_correction)

Alpha starts at 0 (no ML) and increases with training data confidence.
"""

import logging
from typing import Any

from app.db.client import table

logger = logging.getLogger(__name__)


class MLInferenceService:
    """Manages ML-augmented cost inference."""

    def __init__(self) -> None:
        self._settings_cache: dict[str, Any] | None = None
        self._ml_active: bool | None = None
        self._alpha: float | None = None

    def _load_settings(self) -> None:
        try:
            result = (
                table("admin_settings")
                .select("key, value")
                .in_("key", ["ml_model_active", "ml_blend_alpha"])
                .execute()
            )
            self._settings_cache = {}
            for row in result.data:
                self._settings_cache[row["key"]] = row["value"]
            self._ml_active = bool(self._settings_cache.get("ml_model_active", False))
            self._alpha = float(self._settings_cache.get("ml_blend_alpha", 0.0))
        except Exception as e:
            logger.warning("Failed to load ML settings: %s", e)
            self._ml_active = False
            self._alpha = 0.0

    @property
    def is_active(self) -> bool:
        if self._ml_active is None:
            self._load_settings()
        return self._ml_active

    @property
    def alpha(self) -> float:
        if self._alpha is None:
            self._load_settings()
        return self._alpha

    def augment_cost_benchmark(
        self,
        benchmark: dict[str, Any],
        spec: dict[str, Any] | None = None,
        geometry_features: dict[str, Any] | None = None,
        calc_factors: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Apply ML correction to a cost benchmark if a model is active.

        Returns the augmented benchmark with ML fields added.
        """
        if not self.is_active or self.alpha <= 0:
            benchmark["ml_augmented"] = False
            return benchmark

        try:
            from app.services.ml.trainer import predict_correction

            # Build feature vector
            features: dict[str, float] = {}
            calc = calc_factors or benchmark.get("calculation_factors", {})
            geom = geometry_features or {}

            features["parametric_target"] = benchmark.get("target_amount", 0)
            features["parametric_confidence"] = benchmark.get("confidence", 50)

            for key in ["bounding_box_l_mm", "bounding_box_w_mm", "bounding_box_h_mm",
                         "volume_mm3", "surface_area_mm2", "projected_area_mm2",
                         "num_faces", "num_edges", "aspect_ratio", "geometric_complexity"]:
                val = geom.get(key)
                features[key] = float(val) if val is not None else 0.0

            sp = spec or benchmark.get("input_parameters", {})
            features["cavity_count"] = float(sp.get("cavity_count") or sp.get("cavities_used_for_calc") or 1)
            features["annual_volume"] = float(sp.get("annual_volume") or 0)
            features["estimated_part_weight_g"] = float(sp.get("estimated_part_weight_g") or 0)
            features["slides"] = float(sp.get("slides") or 0)
            features["lifters"] = float(sp.get("lifters") or 0)
            features["inserts"] = float(sp.get("inserts") or 0)
            features["undercuts"] = 1.0 if sp.get("undercuts") else 0.0
            features["hot_runner"] = 1.0 if sp.get("hot_runner") else 0.0
            features["unscrewing"] = 1.0 if sp.get("unscrewing") else 0.0
            features["threads"] = 1.0 if sp.get("threads") else 0.0

            features["size_base_usd"] = float(calc.get("size_base_usd") or 0)
            features["class_multiplier"] = float(calc.get("class_multiplier") or 1.0)
            features["steel_multiplier"] = float(calc.get("steel_multiplier") or 1.0)
            features["cavity_multiplier"] = float(calc.get("cavity_multiplier") or 1.0)
            features["complexity_multiplier"] = float(calc.get("complexity_multiplier") or 1.0)
            features["material_difficulty_multiplier"] = float(calc.get("material_difficulty_multiplier") or 1.0)
            features["destination_multiplier"] = float(calc.get("destination_multiplier") or 1.0)
            features["missing_ratio"] = float(calc.get("missing_ratio") or 0)

            correction = predict_correction(features)
            alpha = self.alpha

            target = benchmark.get("target_amount", 0)
            corrected_target = round(target * (1 + alpha * correction), -2)
            corrected_low = round(benchmark.get("low_amount", 0) * (1 + alpha * correction), -2)
            corrected_high = round(benchmark.get("high_amount", 0) * (1 + alpha * correction), -2)

            benchmark["ml_augmented"] = True
            benchmark["ml_correction_ratio"] = round(correction, 6)
            benchmark["ml_blend_alpha"] = alpha
            benchmark["ml_corrected_target"] = corrected_target
            benchmark["ml_corrected_low"] = corrected_low
            benchmark["ml_corrected_high"] = corrected_high

            logger.info(
                "ML correction: target %.0f -> %.0f (correction=%.4f, alpha=%.2f)",
                target, corrected_target, correction, alpha,
            )

        except Exception as e:
            logger.warning("ML augmentation failed: %s", e)
            benchmark["ml_augmented"] = False
            benchmark["ml_error"] = str(e)[:200]

        return benchmark


def get_model_stats() -> dict[str, Any]:
    """Get current ML model status and training pair statistics."""
    from app.db.client import table

    # Training pair stats
    try:
        stats_result = table("training_pair_stats").select("*").limit(1).execute()
        pair_stats = stats_result.data[0] if stats_result.data else {}
    except Exception:
        pair_stats = {}

    # Active model info
    try:
        model_result = (
            table("ml_models")
            .select("id, version, algorithm, metrics, feature_importance, trained_at, trained_by, is_active")
            .eq("is_active", True)
            .order("trained_at", desc=True)
            .limit(1)
            .execute()
        )
        active_model = model_result.data[0] if model_result.data else None
    except Exception:
        active_model = None

    # All model versions
    try:
        all_models_result = (
            table("ml_models")
            .select("id, version, algorithm, metrics, is_active, trained_at")
            .order("trained_at", desc=True)
            .limit(20)
            .execute()
        )
        all_models = all_models_result.data
    except Exception:
        all_models = []

    # Settings
    try:
        settings_result = (
            table("admin_settings")
            .select("key, value")
            .in_("key", ["ml_model_active", "ml_blend_alpha", "auto_retrain_threshold"])
            .execute()
        )
        settings = {row["key"]: row["value"] for row in settings_result.data}
    except Exception:
        settings = {}

    return {
        "pair_stats": pair_stats,
        "active_model": active_model,
        "all_models": all_models,
        "settings": settings,
    }
