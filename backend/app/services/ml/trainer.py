from __future__ import annotations

"""ML training pipeline for mold cost residual corrector.

The model learns to predict the correction ratio:
  correction = (actual_factory_price - parametric_target) / parametric_target

So: final_prediction = parametric_target * (1 + correction)

Uses XGBoost for tabular regression with geometry features + spec features.
Falls back gracefully when training data is insufficient.
"""

import json
import logging
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MODEL_DIR = Path(os.environ.get("ML_MODEL_DIR", "/app/ml_models"))
MIN_TRAINING_SAMPLES = 10


def get_training_data() -> list[dict[str, Any]]:
    """Fetch all valid training pairs from the database."""
    from app.db.client import table

    result = (
        table("training_pairs")
        .select("*")
        .eq("is_valid", True)
        .not_.is_("actual_mold_price", "null")
        .not_.is_("predicted_target", "null")
        .gt("predicted_target", 0)
        .order("created_at")
        .execute()
    )
    return result.data


def _build_feature_row(pair: dict[str, Any]) -> dict[str, float] | None:
    """Convert a training pair into a flat feature dict for ML."""
    features: dict[str, float] = {}

    # Parametric engine outputs
    spec = pair.get("specification") or {}
    calc = pair.get("calc_factors") or {}
    geom = pair.get("geometry_features") or {}

    features["parametric_target"] = pair.get("predicted_target", 0)
    features["parametric_confidence"] = pair.get("predicted_confidence", 50)

    # Geometry features (from STEP extraction)
    for key in ["bounding_box_l_mm", "bounding_box_w_mm", "bounding_box_h_mm",
                 "volume_mm3", "surface_area_mm2", "projected_area_mm2",
                 "num_faces", "num_edges", "aspect_ratio", "geometric_complexity"]:
        val = geom.get(key)
        features[key] = float(val) if val is not None else 0.0

    # Spec features
    features["cavity_count"] = float(spec.get("cavity_count") or 1)
    features["annual_volume"] = float(spec.get("annual_volume") or 0)
    features["estimated_part_weight_g"] = float(spec.get("estimated_part_weight_g") or 0)
    features["slides"] = float(spec.get("slides") or 0)
    features["lifters"] = float(spec.get("lifters") or 0)
    features["inserts"] = float(spec.get("inserts") or 0)
    features["undercuts"] = 1.0 if spec.get("undercuts") else 0.0
    features["hot_runner"] = 1.0 if spec.get("hot_runner") else 0.0
    features["unscrewing"] = 1.0 if spec.get("unscrewing") else 0.0
    features["threads"] = 1.0 if spec.get("threads") else 0.0

    # Size score (from calc factors)
    features["size_base_usd"] = float(calc.get("size_base_usd") or 0)
    features["class_multiplier"] = float(calc.get("class_multiplier") or 1.0)
    features["steel_multiplier"] = float(calc.get("steel_multiplier") or 1.0)
    features["cavity_multiplier"] = float(calc.get("cavity_multiplier") or 1.0)
    features["complexity_multiplier"] = float(calc.get("complexity_multiplier") or 1.0)
    features["material_difficulty_multiplier"] = float(calc.get("material_difficulty_multiplier") or 1.0)
    features["destination_multiplier"] = float(calc.get("destination_multiplier") or 1.0)
    features["missing_ratio"] = float(calc.get("missing_ratio") or 0)

    # Compute target: error ratio
    pred = pair.get("predicted_target", 0)
    actual = pair.get("actual_mold_price", 0)
    if not pred or not actual:
        return None

    features["_target_error_ratio"] = (actual - pred) / pred

    return features


def train_residual_corrector(
    trained_by: str | None = None,
    test_split: float = 0.2,
) -> dict[str, Any]:
    """Train the XGBoost residual corrector model.

    Returns a dict with training metrics and model info.
    """
    from app.db.client import table, insert_audit

    pairs = get_training_data()
    if len(pairs) < MIN_TRAINING_SAMPLES:
        return {
            "status": "insufficient_data",
            "message": f"Need at least {MIN_TRAINING_SAMPLES} valid training pairs, have {len(pairs)}.",
            "current_count": len(pairs),
        }

    # Build feature matrix
    rows = []
    targets = []
    for pair in pairs:
        row = _build_feature_row(pair)
        if row is not None:
            rows.append(row)
            targets.append(row.pop("_target_error_ratio"))

    if len(rows) < MIN_TRAINING_SAMPLES:
        return {
            "status": "insufficient_data",
            "message": f"Only {len(rows)} rows had valid features.",
            "current_count": len(rows),
        }

    try:
        import numpy as np
        from sklearn.model_selection import train_test_split
        import joblib

        feature_names = [k for k in rows[0].keys()]
        X = np.array([[r.get(k, 0.0) for k in feature_names] for r in rows])
        y = np.array(targets)

        # Clip extreme targets to avoid outlier distortion
        q01, q99 = np.percentile(y, [1, 99])
        mask = (y >= q01) & (y <= q99)
        X, y = X[mask], y[mask]

        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=test_split, random_state=42
        )

        # Try XGBoost first, fall back to sklearn GradientBoosting
        try:
            import xgboost as xgb
            model = xgb.XGBRegressor(
                n_estimators=100,
                max_depth=6,
                learning_rate=0.1,
                subsample=0.8,
                colsample_bytree=0.8,
                min_child_weight=3,
                reg_alpha=0.1,
                reg_lambda=1.0,
                random_state=42,
            )
            algorithm = "xgboost"
        except ImportError:
            from sklearn.ensemble import GradientBoostingRegressor
            model = GradientBoostingRegressor(
                n_estimators=100,
                max_depth=6,
                learning_rate=0.1,
                subsample=0.8,
                random_state=42,
            )
            algorithm = "sklearn_gradient_boosting"

        model.fit(X_train, y_train)
        y_pred = model.predict(X_test)

        # Metrics
        errors = y_test - y_pred
        mae = float(np.mean(np.abs(errors)))
        rmse = float(np.sqrt(np.mean(errors ** 2)))
        mape = float(np.mean(np.abs(errors / np.maximum(np.abs(y_test), 0.001)))) * 100

        ss_res = np.sum(errors ** 2)
        ss_tot = np.sum((y_test - np.mean(y_test)) ** 2)
        r2 = float(1 - ss_res / ss_tot) if ss_tot > 0 else 0.0

        # Feature importance
        if hasattr(model, "feature_importances_"):
            importance = dict(zip(feature_names, model.feature_importances_.tolist()))
        else:
            importance = {}

        # Save model
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        version = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        model_path = MODEL_DIR / f"residual_corrector_{version}.joblib"
        joblib.dump({
            "model": model,
            "feature_names": feature_names,
            "algorithm": algorithm,
            "version": version,
            "trained_at": datetime.now(timezone.utc).isoformat(),
        }, model_path)

        # Deactivate previous models
        table("ml_models").update({"is_active": False}).eq("is_active", True).execute()

        # Register in DB
        metrics = {
            "mae": round(mae, 6),
            "mape": round(mape, 2),
            "rmse": round(rmse, 6),
            "r2": round(r2, 4),
            "train_size": len(X_train),
            "test_size": len(X_test),
        }

        db_entry = {
            "version": version,
            "algorithm": algorithm,
            "model_path": str(model_path),
            "metrics": metrics,
            "feature_importance": importance,
            "training_config": {"test_split": test_split, "min_samples": MIN_TRAINING_SAMPLES},
            "is_active": True,
            "trained_by": trained_by,
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "deployed_at": datetime.now(timezone.utc).isoformat(),
        }
        table("ml_models").insert(db_entry).execute()

        # Update admin settings
        table("admin_settings").upsert(
            {"key": "ml_model_active", "value": True},
            on_conflict="key"
        ).execute()

        if trained_by:
            insert_audit(
                actor_id=trained_by,
                company_id=None,
                action="ml_model_trained",
                entity_type="ml_model",
                entity_id=None,
                metadata={"version": version, "algorithm": algorithm, **metrics},
            )

        logger.info("ML model v%s trained: MAPE=%.1f%%, R²=%.3f, %d samples", version, mape, r2, len(rows))

        return {
            "status": "trained",
            "version": version,
            "algorithm": algorithm,
            "metrics": metrics,
            "feature_importance": dict(sorted(importance.items(), key=lambda x: -x[1])[:15]),
            "train_size": len(X_train),
            "test_size": len(X_test),
            "model_path": str(model_path),
        }

    except ImportError as e:
        return {
            "status": "missing_dependency",
            "message": f"Missing ML library: {e}. Install scikit-learn and optionally xgboost.",
        }
    except Exception as e:
        logger.exception("ML training failed")
        return {
            "status": "error",
            "message": str(e)[:500],
        }


def load_active_model() -> tuple[Any, list[str]] | None:
    """Load the currently active ML model from disk.

    Returns (model_artifact, feature_names) or None if no active model.
    """
    from app.db.client import table

    result = (
        table("ml_models")
        .select("model_path, version, algorithm")
        .eq("is_active", True)
        .order("trained_at", desc=True)
        .limit(1)
        .execute()
    )
    if not result.data:
        return None

    row = result.data[0]
    path = row.get("model_path")
    if not path or not os.path.exists(path):
        logger.warning("Active model file not found: %s", path)
        return None

    try:
        import joblib
        artifact = joblib.load(path)
        return artifact["model"], artifact["feature_names"]
    except Exception as e:
        logger.error("Failed to load model: %s", e)
        return None


def predict_correction(features: dict[str, float]) -> float:
    """Predict the correction ratio for a single sample.

    Returns 0.0 if no model is loaded or prediction fails.
    """
    loaded = load_active_model()
    if loaded is None:
        return 0.0

    model, feature_names = loaded
    try:
        import numpy as np
        x = np.array([[features.get(k, 0.0) for k in feature_names]])
        return float(model.predict(x)[0])
    except Exception as e:
        logger.warning("ML prediction failed: %s", e)
        return 0.0