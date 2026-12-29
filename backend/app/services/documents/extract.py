from __future__ import annotations

import re
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any


DRAWING_HINTS = re.compile(
    r"\b(scale|section|detail|tolerance|gd&t|gdt|surface finish|spi\s*[a-c]|rev\.|drawing|"
    r"cavity|parting|ejector|runner|gate|dimension)\b|ø|φ|±",
    re.IGNORECASE,
)

CAD_SUFFIXES = (".step", ".stp", ".p21", ".iges", ".igs")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff")
TEXT_SUFFIXES = (".txt", ".md", ".csv", ".eml")
MAX_VISION_PAGES = 4
MAX_TEXT_CHARS = 80_000
STEP_MAGIC = b"ISO-10303-21"


def looks_like_step(data: bytes) -> bool:
    head = data[:120].lstrip(b"\xef\xbb\xbf").lstrip()
    return head.startswith(STEP_MAGIC)


@dataclass
class ExtractedDocument:
    filename: str
    file_kind: str
    text: str
    status: str = "ok"
    mime_type: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    drawing_images: list[tuple[str, bytes]] = field(default_factory=list)
    cad_status: str | None = None
    error: str | None = None

    def ai_payload(self) -> str:
        """Text the model actually receives — never just the filename."""
        header = f"## FILE {self.filename} ({self.file_kind})"
        if self.cad_status:
            header += f"\nCAD analysis: {self.cad_status}"
        if self.error:
            header += f"\nExtraction note: {self.error}"
        body = self.text.strip() if self.text.strip() else "(no extractable text — visual analysis required if images were captured)"
        return f"{header}\n{body}"


def ingest_file(filename: str, data: bytes, mime_type: str | None = None) -> ExtractedDocument:
    name = (filename or "file").lower()
    mime = (mime_type or "").lower()
    try:
        # Extension wins over browser MIME. STEP/STP often arrive as text/plain or empty.
        if name.endswith(CAD_SUFFIXES) or looks_like_step(data):
            return _cad(filename, data, mime_type)
        if name.endswith(".pdf") or mime.endswith("pdf") or mime == "application/pdf":
            return _pdf(filename, data, mime_type)
        if name.endswith((".xlsx", ".xls")) or "spreadsheet" in mime or "excel" in mime:
            return _xlsx(filename, data, mime_type)
        if name.endswith(IMAGE_SUFFIXES) or mime.startswith("image/"):
            return _image(filename, data, mime_type)
        if name.endswith(TEXT_SUFFIXES) or mime.startswith("text/"):
            return _text(filename, data, mime_type)
        decoded = data.decode("utf-8", errors="ignore").strip()
        if decoded and _mostly_printable(decoded):
            return ExtractedDocument(
                filename=filename,
                file_kind="text",
                text=decoded[:MAX_TEXT_CHARS],
                mime_type=mime_type,
                metadata={"encoding": "utf-8"},
            )
        return ExtractedDocument(
            filename=filename,
            file_kind="unsupported",
            text="",
            status="unsupported",
            mime_type=mime_type,
            error=f"Unsupported file type for extraction: {filename}",
            metadata={"byte_size": len(data)},
        )
    except Exception as exc:  # noqa: BLE001
        return ExtractedDocument(
            filename=filename,
            file_kind="unknown",
            text="",
            status="failed",
            mime_type=mime_type,
            error=f"Extraction failed: {exc}",
            metadata={"byte_size": len(data)},
        )


def extract_text_from_bytes(filename: str, data: bytes, mime_type: str | None = None) -> str:
    return ingest_file(filename, data, mime_type).ai_payload()


def read_path(path: str) -> tuple[str, bytes]:
    p = Path(path)
    return p.name, p.read_bytes()


def _mostly_printable(text: str) -> bool:
    if not text:
        return False
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\r\t")
    return printable / max(len(text), 1) > 0.85


def _pdf(filename: str, data: bytes, mime_type: str | None) -> ExtractedDocument:
    try:
        import fitz
    except ImportError:
        return ExtractedDocument(
            filename=filename,
            file_kind="pdf",
            text="",
            status="failed",
            mime_type=mime_type,
            error="PDF received. Install PyMuPDF to extract text.",
        )
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        return ExtractedDocument(
            filename=filename,
            file_kind="pdf",
            text="",
            status="failed",
            mime_type=mime_type,
            error=f"PDF could not be opened: {exc}",
        )

    page_parts: list[str] = []
    page_meta: list[dict[str, Any]] = []
    vision_candidates: list[tuple[int, str, bytes]] = []
    try:
        for index, page in enumerate(doc, start=1):
            text = (page.get_text() or "").strip()
            image_count = len(page.get_images() or [])
            is_image_only = len(text) < 40
            likely_drawing = bool(DRAWING_HINTS.search(text)) or (is_image_only and image_count >= 0)
            page_parts.append(f"----- PAGE {index} -----\n{text if text else '[no selectable text — scanned or drawing page]'}")
            page_meta.append(
                {
                    "page": index,
                    "char_count": len(text),
                    "image_count": image_count,
                    "is_image_only": is_image_only,
                    "likely_drawing": likely_drawing,
                }
            )
            if is_image_only or likely_drawing:
                try:
                    pix = page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6), alpha=False)
                    png = pix.tobytes("png")
                    vision_candidates.append((index, f"{filename} page {index}", png))
                except Exception:  # noqa: BLE001
                    pass
    finally:
        doc.close()

    # Prefer image-only/scanned pages, then other drawing pages. Cap at MAX_VISION_PAGES.
    vision_candidates.sort(key=lambda item: (0 if page_meta[item[0] - 1]["is_image_only"] else 1, item[0]))
    selected = vision_candidates[:MAX_VISION_PAGES]
    drawing_images = [(label, png) for _, label, png in selected]
    selected_pages = [idx for idx, _, _ in selected]

    full_text = "\n\n".join(page_parts).strip()[:MAX_TEXT_CHARS]
    metadata = {
        "page_count": len(page_meta),
        "pages": page_meta,
        "vision_pages": selected_pages,
        "has_scanned_pages": any(p["is_image_only"] for p in page_meta),
        "has_drawing_pages": any(p["likely_drawing"] for p in page_meta),
        "byte_size": len(data),
    }
    status = "ok" if full_text or drawing_images else "failed"
    error = None
    if not full_text and not drawing_images:
        error = "PDF contained neither extractable text nor renderable pages."
    return ExtractedDocument(
        filename=filename,
        file_kind="pdf",
        text=full_text,
        status=status,
        mime_type=mime_type,
        metadata=metadata,
        drawing_images=drawing_images,
        error=error,
    )


def _xlsx(filename: str, data: bytes, mime_type: str | None) -> ExtractedDocument:
    try:
        from openpyxl import load_workbook
    except ImportError:
        return ExtractedDocument(
            filename=filename,
            file_kind="excel",
            text="",
            status="failed",
            mime_type=mime_type,
            error="Excel file received. Install openpyxl to extract text.",
        )
    wb = load_workbook(BytesIO(data), data_only=True)
    lines: list[str] = []
    sheets: list[dict[str, Any]] = []
    for sheet in wb.worksheets:
        lines.append(f"# Sheet {sheet.title}")
        rows_out: list[list[str]] = []
        headers: list[str] = []
        for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
            values = ["" if v is None else str(v) for v in row]
            if not any(v.strip() for v in values):
                continue
            if row_idx == 0:
                headers = values
            rows_out.append(values)
            lines.append(" | ".join(v for v in values if v != ""))
        sheets.append({"name": sheet.title, "headers": headers, "row_count": len(rows_out)})
    return ExtractedDocument(
        filename=filename,
        file_kind="excel",
        text="\n".join(lines)[:MAX_TEXT_CHARS],
        mime_type=mime_type,
        metadata={"sheets": sheets, "sheet_count": len(sheets), "byte_size": len(data)},
    )


def _image(filename: str, data: bytes, mime_type: str | None) -> ExtractedDocument:
    width = height = None
    fmt = None
    png_bytes = data
    try:
        from PIL import Image

        image = Image.open(BytesIO(data))
        fmt = image.format
        width, height = image.size
        if (image.format or "").upper() != "PNG":
            buffer = BytesIO()
            image.convert("RGB").save(buffer, format="PNG")
            png_bytes = buffer.getvalue()
        note = (
            f"Engineering drawing image ({fmt}, {width}x{height}). "
            "No OCR is applied. The original image is sent to the vision model."
        )
    except Exception:  # noqa: BLE001
        note = "Engineering drawing image received. Original image is sent to the vision model."
    return ExtractedDocument(
        filename=filename,
        file_kind="image",
        text=note,
        mime_type=mime_type,
        metadata={"width": width, "height": height, "format": fmt, "byte_size": len(data)},
        drawing_images=[(filename, png_bytes)],
    )


def _text(filename: str, data: bytes, mime_type: str | None) -> ExtractedDocument:
    text = data.decode("utf-8", errors="ignore").replace("\x00", "")[:MAX_TEXT_CHARS]
    return ExtractedDocument(
        filename=filename,
        file_kind="text",
        text=text,
        mime_type=mime_type,
        metadata={"byte_size": len(data)},
    )


def _cad(filename: str, data: bytes, mime_type: str | None) -> ExtractedDocument:
    # Do not invent geometry. Store metadata only.
    preview = data.decode("utf-8", errors="ignore").replace("\x00", "")[:400]
    return ExtractedDocument(
        filename=filename,
        file_kind="cad",
        text=(
            f"CAD file received ({filename}, {len(data)} bytes). "
            "Full CAD intelligence is not supported in V1. Geometry values were not extracted."
        ),
        mime_type=mime_type,
        cad_status="not_supported",
        metadata={"byte_size": len(data), "header_preview": preview, "geometry_extracted": False},
        status="cad_pending",
    )
