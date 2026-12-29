from __future__ import annotations

from pathlib import Path

from app.services.documents.extract import extract_text_from_bytes, ingest_file, read_path


def extract_text_from_file(path: str, mime_type: str | None = None) -> str:
    name, data = read_path(path)
    return extract_text_from_bytes(name, data, mime_type)


def ingest_path(path: str, mime_type: str | None = None):
    name, data = read_path(path)
    return ingest_file(name, data, mime_type)


__all__ = ["extract_text_from_file", "ingest_path", "Path"]
