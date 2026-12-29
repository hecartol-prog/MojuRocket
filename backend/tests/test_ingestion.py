from io import BytesIO

from app.services.documents.extract import extract_text_from_bytes, ingest_file


def _text_pdf(text: str) -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_pdf_text_is_extracted_with_page_boundaries():
    data = _text_pdf("ABS housing\nP20 steel\n2-cavity hot runner")
    extracted = ingest_file("drawing.pdf", data, "application/pdf")
    payload = extracted.ai_payload()
    assert "P20 steel" in extracted.text
    assert "----- PAGE 1 -----" in extracted.text
    assert "FILE drawing.pdf" in payload
    assert payload.strip() != "FILE drawing.pdf"
    assert extracted.metadata["page_count"] == 1


def test_image_only_pdf_is_flagged_and_rendered():
    import fitz

    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    extracted = ingest_file("scan.pdf", data, "application/pdf")
    assert extracted.metadata["pages"][0]["is_image_only"] is True
    assert extracted.drawing_images
    assert "no selectable text" in extracted.text.lower()


def test_malformed_pdf_does_not_raise():
    extracted = ingest_file("broken.pdf", b"this is not a pdf", "application/pdf")
    assert extracted.status == "failed"
    assert extracted.error


def test_unsupported_and_cad_files_are_honest():
    cad = ingest_file("tool.step", b"ISO-10303-21; HEADER; ENDSEC;", "application/step")
    assert cad.file_kind == "cad"
    assert cad.cad_status == "not_supported"
    assert cad.status == "cad_pending"
    assert "not invented" in cad.text.lower() or "not extracted" in cad.text.lower()
    unknown = ingest_file("blob.bin", b"\x00\x01\x02\x03", "application/octet-stream")
    assert unknown.status in {"unsupported", "failed", "ok"}
    text_mime_step = ingest_file("Contenedor redondo CHICO.step", b"ISO-10303-21; HEADER; ENDSEC;", "text/plain")
    assert text_mime_step.file_kind == "cad"
    assert text_mime_step.status == "cad_pending"
    sniffed = ingest_file("pieza.txt", b"ISO-10303-21; HEADER; ENDSEC;", "text/plain")
    assert sniffed.file_kind == "cad"
    assert sniffed.status == "cad_pending"
    p21 = ingest_file("model.p21", b"ISO-10303-21; HEADER; ENDSEC;", "application/octet-stream")
    assert p21.file_kind == "cad"


def test_excel_preserves_sheet_names():
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "BOM"
    ws.append(["Item", "Steel", "Qty"])
    ws.append(["Cavity plate", "P20", 1])
    buf = BytesIO()
    wb.save(buf)
    extracted = ingest_file("rfq.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert "Sheet BOM" in extracted.text
    assert extracted.metadata["sheets"][0]["name"] == "BOM"
    assert "P20" in extracted.text


def test_extract_text_wrapper_never_returns_filename_only_when_content_exists():
    data = _text_pdf("SPI 103 mold class, ABS, 50,000 per year")
    text = extract_text_from_bytes("rfq.pdf", data, "application/pdf")
    assert "50,000 per year" in text
    assert "SPI 103" in text
