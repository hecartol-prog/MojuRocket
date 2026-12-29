from __future__ import annotations

from io import BytesIO
from typing import Any

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.i18n.catalog import translate
from app.i18n.locales import CALCULATION_CURRENCY, normalize_locale
from app.i18n.present import (
    localize_cost,
    localize_display_name,
    localize_phrase,
    localize_phrases,
    localize_quotes,
    localize_recommendation,
)

NAVY = colors.HexColor("#0f172a")
ORANGE = colors.HexColor("#ea580c")
SLATE = colors.HexColor("#334155")

_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\arial.ttf"),
    Path(r"C:\Windows\Fonts\ARIALUNI.TTF"),
    Path(r"C:\Windows\Fonts\seguiui.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    Path("/Library/Fonts/Arial Unicode.ttf"),
    Path("/Library/Fonts/Arial.ttf"),
)

_CJK_FONT_CANDIDATES = (
    Path("/usr/share/fonts/opentype/noto-cjk/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto-cjk/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/opentype/noto-cjk/NotoSansCJKsc-Regular.otf"),
    Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\simsun.ttc"),
    Path("/Library/Fonts/Arial Unicode.ttf"),
    Path(r"C:\Windows\Fonts\ARIALUNI.TTF"),
)


def _register_ui_font(name: str, path: Path) -> bool:
    try:
        if path.suffix.lower() == ".ttc":
            pdfmetrics.registerFont(TTFont(name, str(path), subfontIndex=0))
        else:
            pdfmetrics.registerFont(TTFont(name, str(path)))
        return True
    except Exception:
        return False


def _ui_font(locale: str | None = None) -> str:
    cjk = bool(locale and str(locale).lower().startswith("zh"))
    font_name = "MujuSansCJK" if cjk else "MujuSans"
    candidates = (_CJK_FONT_CANDIDATES + _FONT_CANDIDATES) if cjk else _FONT_CANDIDATES
    if font_name in pdfmetrics.getRegisteredFontNames():
        return font_name
    for path in candidates:
        if path.exists() and _register_ui_font(font_name, path):
            return font_name
    return "Helvetica"


def _money(amount: Any, currency: str | None, locale: str) -> str:
    code = (currency or CALCULATION_CURRENCY).upper()
    if amount is None or amount == "":
        return "—"
    return translate("report.priceCell", locale, currency=code, amount=amount)


def build_customer_report_pdf(project: dict[str, Any], locale: str | None = None) -> bytes:
    code = normalize_locale(locale)
    t = lambda key, **kwargs: translate(f"report.{key}", code, **kwargs)

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title=t("title"))
    font_name = _ui_font(code)
    styles = getSampleStyleSheet()
    title = ParagraphStyle("TitleCustom", parent=styles["Title"], textColor=NAVY, fontSize=18, fontName=font_name, leading=22)
    h = ParagraphStyle("H", parent=styles["Heading2"], textColor=NAVY, fontSize=12, spaceBefore=10, fontName=font_name, leading=16)
    body = ParagraphStyle("B", parent=styles["BodyText"], textColor=SLATE, leading=14, fontName=font_name)
    note = ParagraphStyle("N", parent=styles["BodyText"], textColor=ORANGE, fontSize=9, fontName=font_name, leading=12)
    cell = ParagraphStyle("C", parent=styles["BodyText"], textColor=SLATE, fontSize=8, fontName=font_name, leading=10)
    header_cell = ParagraphStyle("HC", parent=styles["BodyText"], textColor=colors.white, fontSize=8, fontName=font_name, leading=10)

    spec = project.get("specification") or {}
    rec_row = localize_recommendation(project.get("recommendation") or {}, code) or {}
    rec = rec_row.get("payload") or {}
    quotes = localize_quotes(project.get("quotes") or [], code)
    cost = localize_cost(project.get("cost") or {}, code) or {}
    costs = [localize_cost(row, code) or row for row in (project.get("costs") or [])]
    scenarios = project.get("quotation_scenarios") or []
    calc_currency = (cost.get("currency") or (costs[0].get("currency") if costs else None) or CALCULATION_CURRENCY).upper()

    story = [
        Paragraph(t("title"), title),
        Paragraph(t("separator"), note),
        Spacer(1, 6),
        Paragraph(t("section1"), h),
        Paragraph(localize_phrase(rec.get("recommended_reason"), code) or rec.get("recommended_reason") or t("pendingRecommendation"), body),
        Paragraph(t("section2"), h),
        Paragraph(
            t(
                "summaryLine",
                part=spec.get("part_name") or "—",
                material=spec.get("plastic_material") or "—",
                cavities=spec.get("cavity_count") or "—",
            ),
            body,
        ),
        Paragraph(t("section3"), h),
    ]

    if len(costs) > 1 or scenarios:
        story.append(Paragraph(t("baseRequirements"), body))
        story.append(
            Paragraph(
                t(
                    "summaryLine",
                    part=spec.get("part_name") or "—",
                    material=spec.get("plastic_material") or "—",
                    cavities=spec.get("cavity_count") or "—",
                ),
                body,
            )
        )
        story.append(Paragraph(t("requestedConfigurations"), h))
        config_rows = [[
            Paragraph(t("colConfiguration"), header_cell),
            Paragraph(t("colLow"), header_cell),
            Paragraph(t("colTarget"), header_cell),
            Paragraph(t("colHigh"), header_cell),
            Paragraph(t("colConfidence"), header_cell),
        ]]
        for row in costs:
            config_rows.append(
                [
                    Paragraph(str(row.get("scenario_name") or row.get("scenario_code") or "—"), cell),
                    Paragraph(_money(row.get("low_amount"), calc_currency, code), cell),
                    Paragraph(_money(row.get("target_amount"), calc_currency, code), cell),
                    Paragraph(_money(row.get("high_amount"), calc_currency, code), cell),
                    Paragraph(str(row.get("confidence") or "—"), cell),
                ]
            )
        config_table = Table(config_rows, colWidths=[50 * mm, 28 * mm, 28 * mm, 28 * mm, 28 * mm])
        config_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), font_name),
                    ("FONTNAME", (0, 1), (-1, -1), font_name),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(config_table)
        story.append(Paragraph(t("configDisclaimer"), note))
    else:
        story.append(
            Paragraph(
                t(
                    "costLine",
                    currency=calc_currency,
                    low=cost.get("low_amount", "—"),
                    high=cost.get("high_amount", "—"),
                    target=cost.get("target_amount", "—"),
                    confidence=cost.get("confidence", "—"),
                ),
                body,
            )
        )

    driver_source = cost if cost else (costs[0] if costs else {})
    story.extend(
        [
            Paragraph(t("section4"), h),
            Paragraph(", ".join(driver_source.get("cost_drivers") or ["—"]), body),
            Paragraph(t("sectionAssumptions"), h),
            Paragraph(", ".join(driver_source.get("assumptions") or ["—"]), body),
            Paragraph(t("sectionMissing"), h),
            Paragraph(", ".join(driver_source.get("missing_information") or ["—"]), body),
            Paragraph(t("sectionDisclaimer"), h),
            Paragraph(driver_source.get("disclaimer") or t("separator"), note),
            Paragraph(t("section5"), h),
        ]
    )

    rows = [[
        Paragraph(t("colFactory"), header_cell),
        Paragraph(t("colPrice"), header_cell),
        Paragraph(t("colLead"), header_cell),
        Paragraph(t("colFlags"), header_cell),
    ]]
    for q in quotes:
        flags = ", ".join(
            (a.get("message") if isinstance(a, dict) else str(a)) for a in (q.get("anomalies") or [])[:2]
        )
        quote_currency = (q.get("original_currency") or q.get("currency") or calc_currency).upper()
        lead = q.get("lead_time_days")
        rows.append(
            [
                Paragraph(str(localize_display_name(q.get("supplier_name"), code) or t("factoryFallback")), cell),
                Paragraph(_money(q.get("mold_price"), quote_currency, code), cell),
                Paragraph(t("leadCell", days=lead) if lead is not None else "—", cell),
                Paragraph(flags or "—", cell),
            ]
        )
    table = Table(rows, colWidths=[50 * mm, 32 * mm, 28 * mm, 70 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), font_name),
                ("FONTNAME", (0, 1), (-1, -1), font_name),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    risks = rec.get("risks") or []
    if not risks:
        flags = rec.get("risk_flags") or []
        risks = [
            (flag.get("reason") if isinstance(flag, dict) else str(flag))
            for flag in flags
            if flag
        ]
    story.extend(
        [
            table,
            Paragraph(t("section6"), h),
            Paragraph(t("quotesGroundTruth"), body),
            Paragraph(t("section7"), h),
            Paragraph(t("techDiff"), body),
            Paragraph(t("section8"), h),
            Paragraph(" ".join(str(item) for item in risks) or t("noRisks"), body),
            Paragraph(t("section9"), h),
            Paragraph(localize_display_name(rec.get("recommended_name"), code) or t("pending"), body),
            Paragraph(t("section10"), h),
            Paragraph(" ".join(localize_phrases(rec.get("negotiation_opportunities") or [], code) or ["—"]), body),
            Paragraph(t("section11"), h),
            Paragraph(localize_phrase(rec.get("next_action"), code) or rec.get("next_action") or t("defaultNext"), body),
        ]
    )
    doc.build(story)
    return buffer.getvalue()
