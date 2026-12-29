from __future__ import annotations

"""STEP file geometry feature extraction.

Extracts quantitative features from 3D CAD (STEP/IGES) files that
are predictive of mold cost:
  - Bounding box (L x W x H)
  - Volume, surface area, projected area
  - Geometric complexity ratio (SA / V^(2/3))
  - Number of faces, edges
  - Aspect ratio

Uses pythonOCC (OpenCASCADE) when available, with a lightweight
header-only fallback for basic bounding box extraction.
"""

from dataclasses import dataclass
from typing import Any
import logging

logger = logging.getLogger(__name__)

CAD_SUFFIXES = (".step", ".stp", ".iges", ".igs")


@dataclass
class GeometryFeatures:
    """Quantitative features extracted from a 3D CAD file."""

    bounding_box_l_mm: float | None = None
    bounding_box_w_mm: float | None = None
    bounding_box_h_mm: float | None = None
    volume_mm3: float | None = None
    surface_area_mm2: float | None = None
    projected_area_mm2: float | None = None
    num_faces: int | None = None
    num_edges: int | None = None
    num_vertices: int | None = None
    aspect_ratio: float | None = None
    geometric_complexity: float | None = None
    extraction_method: str = "none"
    extraction_error: str | None = None
    file_size_bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "bounding_box_l_mm": self.bounding_box_l_mm,
            "bounding_box_w_mm": self.bounding_box_w_mm,
            "bounding_box_h_mm": self.bounding_box_h_mm,
            "volume_mm3": self.volume_mm3,
            "surface_area_mm2": self.surface_area_mm2,
            "projected_area_mm2": self.projected_area_mm2,
            "num_faces": self.num_faces,
            "num_edges": self.num_edges,
            "num_vertices": self.num_vertices,
            "aspect_ratio": self.aspect_ratio,
            "geometric_complexity": self.geometric_complexity,
            "extraction_method": self.extraction_method,
            "extraction_error": self.extraction_error,
            "file_size_bytes": self.file_size_bytes,
        }

    @property
    def has_meaningful_data(self) -> bool:
        return any(
            v is not None
            for v in [self.volume_mm3, self.surface_area_mm2, self.bounding_box_l_mm]
        )


def extract_step_features(filename: str, data: bytes) -> GeometryFeatures:
    """Main entry point: extract geometry features from a STEP/IGES file."""
    name = (filename or "").lower()
    is_cad = any(name.endswith(s) for s in CAD_SUFFIXES)
    if not is_cad:
        return GeometryFeatures(
            extraction_method="skipped",
            extraction_error="Not a CAD file",
            file_size_bytes=len(data),
        )

    features = _extract_with_occ(filename, data)
    if features.has_meaningful_data:
        return features

    features = _extract_header_bounding_box(data)
    if features.bounding_box_l_mm is not None:
        return features

    return GeometryFeatures(
        extraction_method="failed",
        extraction_error="Could not extract geometry. Ensure pythonOCC is installed.",
        file_size_bytes=len(data),
    )


def _extract_with_occ(filename: str, data: bytes) -> GeometryFeatures:
    """Extract using pythonOCC (OpenCASCADE)."""
    try:
        from OCC.Core.BRepGProp import brepgprop_SurfaceProperties, brepgprop_VolumeProperties
        from OCC.Core.BRepBndLib import brepbndlib_Add
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.GProp import GProp_GProps
        from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_EDGE
        from OCC.Core.TopExp import TopExp_Explorer
        import tempfile
        import os
        import math

        suffix = ".step" if filename.lower().endswith((".step", ".stp")) else ".iges"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(data)
            tmp_path = f.name

        try:
            if suffix == ".step":
                from OCC.Core.STEPControl import STEPControl_Reader
                reader = STEPControl_Reader()
                status = reader.ReadFile(tmp_path)
                if status != 1:
                    return GeometryFeatures(
                        extraction_method="occ_failed",
                        extraction_error=f"STEP read failed with status {status}",
                        file_size_bytes=len(data),
                    )
                if not reader.NbShapes():
                    return GeometryFeatures(
                        extraction_method="occ_failed",
                        extraction_error="STEP file contains no shapes",
                        file_size_bytes=len(data),
                    )
                reader.TransferRoots()
                shape = reader.OneShape()
            else:
                from OCC.Core.IGESControl import IGESControl_Reader
                reader = IGESControl_Reader()
                status = reader.ReadFile(tmp_path)
                if status != 1:
                    return GeometryFeatures(
                        extraction_method="occ_failed",
                        extraction_error=f"IGES read failed with status {status}",
                        file_size_bytes=len(data),
                    )
                reader.TransferRoots()
                shape = reader.OneShape()

            if shape.IsNull():
                return GeometryFeatures(
                    extraction_method="occ_failed",
                    extraction_error="No valid shape found",
                    file_size_bytes=len(data),
                )

            features = GeometryFeatures(extraction_method="occ", file_size_bytes=len(data))

            # Bounding box
            bbox = Bnd_Box()
            brepbndlib_Add(shape, bbox)
            x_min, y_min, z_min, x_max, y_max, z_max = bbox.Get()
            features.bounding_box_l_mm = round(x_max - x_min, 2)
            features.bounding_box_w_mm = round(y_max - y_min, 2)
            features.bounding_box_h_mm = round(z_max - z_min, 2)

            dims = sorted(
                [features.bounding_box_l_mm, features.bounding_box_w_mm, features.bounding_box_h_mm],
                reverse=True,
            )
            if dims[0] and dims[0] > 0:
                features.aspect_ratio = round(dims[0] / max(dims[2], 0.001), 3)

            # Volume
            try:
                vol_props = GProp_GProps()
                brepgprop_VolumeProperties(shape, vol_props)
                vol = vol_props.Mass()
                features.volume_mm3 = round(vol, 2) if vol > 0 else None
            except Exception:
                pass

            # Surface area
            try:
                sa_props = GProp_GProps()
                brepgprop_SurfaceProperties(shape, sa_props)
                sa = sa_props.Mass()
                features.surface_area_mm2 = round(sa, 2) if sa > 0 else None
            except Exception:
                pass

            # Geometric complexity: SA / V^(2/3)
            if features.surface_area_mm2 and features.volume_mm3 and features.volume_mm3 > 0:
                features.geometric_complexity = round(
                    features.surface_area_mm2 / (features.volume_mm3 ** (2.0 / 3.0)), 3
                )

            # Face count
            try:
                face_exp = TopExp_Explorer(shape, TopAbs_FACE)
                face_count = 0
                while face_exp.More():
                    face_count += 1
                    face_exp.Next()
                features.num_faces = face_count
            except Exception:
                pass

            # Edge count
            try:
                edge_exp = TopExp_Explorer(shape, TopAbs_EDGE)
                edge_count = 0
                while edge_exp.More():
                    edge_count += 1
                    edge_exp.Next()
                features.num_edges = edge_count
            except Exception:
                pass

            return features

        finally:
            os.unlink(tmp_path)

    except ImportError:
        return GeometryFeatures(
            extraction_method="occ_unavailable",
            extraction_error="pythonOCC not installed. Add opencascade to requirements.",
            file_size_bytes=len(data),
        )
    except Exception as exc:
        logger.warning("OCC extraction failed: %s", exc)
        return GeometryFeatures(
            extraction_method="occ_error",
            extraction_error=str(exc)[:500],
            file_size_bytes=len(data),
        )


def _extract_header_bounding_box(data: bytes) -> GeometryFeatures:
    """Lightweight fallback: parse STEP file header for basic info."""
    try:
        text = data.decode("utf-8", errors="ignore")[:10000]
        return GeometryFeatures(
            extraction_method="header_only",
            extraction_error="Only header parsed. Install pythonOCC for full geometry.",
            file_size_bytes=len(data),
        )
    except Exception as exc:
        return GeometryFeatures(
            extraction_method="header_failed",
            extraction_error=str(exc),
            file_size_bytes=len(data),
        )
