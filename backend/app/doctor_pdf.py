"""
MedSaar AI — Structured Longitudinal Clinical Doctor PDF Generator
------------------------------------------------------------------
Generates a print-ready A4 physician review PDF directly from de-identified
longitudinal trend analytics (with patient PII decrypted strictly in-memory).

Key Clinical Sections:
  - Running header & "Page X of Y" footer with IST timestamp & Document ID
  - Mandatory non-diagnostic AI validation disclaimer banner
  - Patient metadata, historical coverage & 4 KPI tiles
  - Section 1: Recurring Out-of-Range Biomarker Trends (>= 2 OOR readings
               across ALL historical dates — consecutive OR intermittent)
               with native ReportLab vector line charts & shaded ref bands
  - Section 2: Deterministic Specialist Consultation Routing (non-diagnostic)
  - Section 3: Single Out-of-Range Watchlist (exactly 1 OOR reading)
  - Section 4: Full Longitudinal Biomarker Matrix (ALL historical dates,
               auto-chunked into readable 5-date blocks, grouped by panel)
  - Section 5: Source Reports Traceability Appendix

Zero external OS dependencies — requires only `reportlab>=4.2.0`.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import (
    Circle,
    Drawing,
    Line,
    PolyLine,
    Rect,
    String,
)
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ---------------------------------------------------------------------------
# Constants & Clinical Palette
# ---------------------------------------------------------------------------
IST = timezone(timedelta(hours=5, minutes=30))

MANDATORY_BANNER = (
    "AI-GENERATED CLINICAL TREND SUMMARY — NOT A MEDICAL DIAGNOSIS OR PRESCRIPTION. "
    "All extracted biomarker values, reference bands, and longitudinal trends must be "
    "validated against original laboratory reports by a verified, registered medical practitioner."
)

# Page geometry (A4 = 595.27 x 841.89 pt)
PAGE_W, PAGE_H = A4
MARGIN_L = 34
MARGIN_R = 34
MARGIN_T = 54
MARGIN_B = 42
CONTENT_W = PAGE_W - MARGIN_L - MARGIN_R  # ~527.27 pt

# Palette
C_NAVY = colors.HexColor("#0F172A")
C_SLATE = colors.HexColor("#334155")
C_MUTED = colors.HexColor("#64748B")
C_BORDER = colors.HexColor("#CBD5E1")
C_LIGHT_BG = colors.HexColor("#F8FAFC")
C_PANEL_BG = colors.HexColor("#E2E8F0")

C_RED = colors.HexColor("#B91C1C")
C_RED_DOT = colors.HexColor("#DC2626")
C_RED_BG = colors.HexColor("#FEF2F2")
C_RED_BORDER = colors.HexColor("#FCA5A5")

C_AMBER = colors.HexColor("#B45309")
C_AMBER_DOT = colors.HexColor("#D97706")
C_AMBER_BG = colors.HexColor("#FFFBEB")
C_AMBER_BORDER = colors.HexColor("#FCD34D")

C_WARN_BG = colors.HexColor("#FEF3C7")
C_WARN_TEXT = colors.HexColor("#7C2D12")
C_WARN_BORDER = colors.HexColor("#D97706")

C_GREEN = colors.HexColor("#15803D")
C_GREEN_DOT = colors.HexColor("#16A34A")
C_GREEN_BAND = colors.HexColor("#DCFCE7")
C_GREEN_LINE = colors.HexColor("#4ADE80")
C_GREEN_BG = colors.HexColor("#F0FDF4")

C_BLUE_ACCENT = colors.HexColor("#1D4ED8")

PANEL_DISPLAY_ORDER = [
    "GLYCEMIC PANEL",
    "LIPID PROFILE",
    "HEMATOLOGY / CBC",
    "LIVER FUNCTION (LFT)",
    "KIDNEY FUNCTION (KFT)",
    "THYROID PROFILE",
    "VITAMINS & MINERALS",
    "INFLAMMATION & OTHER PARAMETERS",
]


# ---------------------------------------------------------------------------
# Formatting & Safety Helpers
# ---------------------------------------------------------------------------
def _esc(val: Any) -> str:
    """Escape XML special chars so ReportLab Paragraph never fails on '&', '<', '>'."""
    if val is None:
        return ""
    return escape(str(val))


def _fmt_num(val: Optional[float]) -> str:
    if val is None:
        return "--"
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    if abs(f - round(f)) < 1e-6:
        return f"{int(round(f))}"
    if abs(f) >= 100:
        return f"{f:.1f}"
    return f"{f:.2f}".rstrip("0").rstrip(".")


def _fmt_date_short(date_str: str) -> str:
    """Format 'YYYY-MM-DD' -> '18 Dec 26' cleanly."""
    if not date_str:
        return "--"
    raw = str(date_str).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.strftime("%d %b %y")
        except ValueError:
            continue
    return raw


def _fmt_ref_range(ref_low: Optional[float], ref_high: Optional[float], unit: str = "") -> str:
    u = f" {unit}".rstrip() if unit else ""
    if ref_low is not None and ref_high is not None:
        return f"{_fmt_num(ref_low)} - {_fmt_num(ref_high)}{u}"
    if ref_high is not None:
        return f"<= {_fmt_num(ref_high)}{u}"
    if ref_low is not None:
        return f">= {_fmt_num(ref_low)}{u}"
    return f"N/A{u}".strip()


def _format_ref_deviation(
    value: Optional[float],
    ref_low: Optional[float],
    ref_high: Optional[float],
    unit: str = "",
) -> str:
    if value is None:
        return ""
    u = f" {unit}".rstrip() if unit else ""
    if ref_high is not None and value > ref_high:
        diff = value - ref_high
        return f"+{_fmt_num(diff)}{u} above high"
    if ref_low is not None and value < ref_low:
        diff = ref_low - value
        return f"-{_fmt_num(diff)}{u} below low"
    return "Within ref band"


def _is_oor_flag(flag: Optional[str]) -> bool:
    return str(flag or "NORMAL").upper() in {"HIGH", "LOW", "CRITICAL", "CRITICAL_HIGH", "CRITICAL_LOW", "ABNORMAL"}


def _flag_short(flag: Optional[str]) -> str:
    f = str(flag or "NORMAL").upper()
    if f in {"HIGH", "CRITICAL_HIGH"}:
        return "H"
    if f in {"LOW", "CRITICAL_LOW"}:
        return "L"
    if f == "CRITICAL":
        return "C"
    if f == "ABNORMAL":
        return "A"
    return ""


def _trend_arrow(direction: Optional[str]) -> str:
    d = str(direction or "").upper()
    if d in {"INCREASING", "RISING", "UP"}:
        return "RISING ▲"
    if d in {"DECREASING", "FALLING", "DOWN"}:
        return "FALLING ▼"
    if d == "STABLE":
        return "STABLE ▬"
    return "1 POINT"


def _trend_short(direction: Optional[str]) -> str:
    d = str(direction or "").upper()
    if d in {"INCREASING", "RISING", "UP"}:
        return "RISING"
    if d in {"DECREASING", "FALLING", "DOWN"}:
        return "FALLING"
    if d == "STABLE":
        return "STABLE"
    return "1 PT"


def _infer_panel(parameter_name: str, provided_panel: Optional[str] = None) -> str:
    if provided_panel:
        up = provided_panel.upper().strip()
        if up in PANEL_DISPLAY_ORDER:
            return up
    p = parameter_name.lower()
    if any(k in p for k in ("hba1c", "glucose", "sugar", "insulin", "c-peptide")):
        return "GLYCEMIC PANEL"
    if any(k in p for k in ("cholesterol", "ldl", "hdl", "vldl", "triglyceride", "lipid", "apolipoprotein")):
        return "LIPID PROFILE"
    if any(
        k in p
        for k in (
            "hemoglobin",
            "haemoglobin",
            "rbc",
            "wbc",
            "leucocyte",
            "leukocyte",
            "platelet",
            "mcv",
            "mch",
            "mchc",
            "rdw",
            "pcv",
            "hematocrit",
            "neutrophil",
            "lymphocyte",
            "monocyte",
            "eosinophil",
            "basophil",
            "esr",
        )
    ):
        return "HEMATOLOGY / CBC"
    if any(
        k in p
        for k in (
            "sgpt",
            "alt",
            "sgot",
            "ast",
            "bilirubin",
            "alkaline phosphatase",
            "alp",
            "ggt",
            "albumin",
            "globulin",
            "total protein",
            "a/g ratio",
        )
    ):
        return "LIVER FUNCTION (LFT)"
    if any(
        k in p
        for k in (
            "creatinine",
            "urea",
            "bun",
            "egfr",
            "uric acid",
            "sodium",
            "potassium",
            "chloride",
            "microalbumin",
        )
    ):
        return "KIDNEY FUNCTION (KFT)"
    if any(k in p for k in ("tsh", "t3", "t4", "thyroid", "anti-tpo")):
        return "THYROID PROFILE"
    if any(
        k in p
        for k in ("vitamin", "b12", "folate", "ferritin", "iron", "tibc", "calcium", "magnesium", "phosphorus", "zinc")
    ):
        return "VITAMINS & MINERALS"
    return "INFLAMMATION & OTHER PARAMETERS"


# ---------------------------------------------------------------------------
# Custom Numbered Canvas (Running Header + Exact "Page X of Y" Footer)
# ---------------------------------------------------------------------------
class _DoctorReportCanvas(pdf_canvas.Canvas):
    def __init__(self, *args, **kwargs):
        self._doc_meta = kwargs.pop("doc_meta", {})
        super().__init__(*args, **kwargs)
        self._saved_page_states: List[dict] = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int):
        page_num = self._pageNumber
        doc_id = self._doc_meta.get("doc_id", "DOC-MEDSAAR")
        gen_ts = self._doc_meta.get("generated_ist", "")
        profile_id = self._doc_meta.get("profile_id", "")

        self.saveState()

        # Top header bar
        top_y = PAGE_H - 28
        self.setFillColor(C_NAVY)
        self.setFont("Helvetica-Bold", 9.5)
        if page_num == 1:
            self.drawString(MARGIN_L, top_y, "MEDSAAR AI — LONGITUDINAL CLINICAL SUMMARY (PHYSICIAN REVIEW)")
        else:
            self.drawString(
                MARGIN_L,
                top_y,
                f"MEDSAAR AI — LONGITUDINAL CLINICAL SUMMARY ({profile_id})",
            )

        self.setFillColor(C_MUTED)
        self.setFont("Helvetica", 8)
        self.drawRightString(PAGE_W - MARGIN_R, top_y, f"Page {page_num} of {total_pages}")

        # Sub-header line on page 1
        if page_num == 1:
            self.setFont("Helvetica", 7.5)
            self.drawString(MARGIN_L, top_y - 11, f"Document ID: {doc_id}")
            self.drawRightString(PAGE_W - MARGIN_R, top_y - 11, f"Generated: {gen_ts}")
            rule_y = top_y - 16
        else:
            rule_y = top_y - 7

        self.setStrokeColor(C_NAVY)
        self.setLineWidth(0.9)
        self.line(MARGIN_L, rule_y, PAGE_W - MARGIN_R, rule_y)

        # Footer rule & disclaimer
        foot_y = 26
        self.setStrokeColor(C_BORDER)
        self.setLineWidth(0.5)
        self.line(MARGIN_L, foot_y + 10, PAGE_W - MARGIN_R, foot_y + 10)

        self.setFillColor(C_MUTED)
        self.setFont("Helvetica", 7)
        self.drawString(
            MARGIN_L,
            foot_y,
            "Confidential • Patient PII decrypted in-memory only • Validate all values against original laboratory reports",
        )
        self.drawRightString(
            PAGE_W - MARGIN_R,
            foot_y,
            f"{doc_id} | Page {page_num} of {total_pages}",
        )

        self.restoreState()


# ---------------------------------------------------------------------------
# Native ReportLab Vector Trend Chart Builder (Plots ALL Historical Dates)
# ---------------------------------------------------------------------------
def build_biomarker_trend_chart(
    param: Dict[str, Any],
    width: float = 510.0,
    height: float = 148.0,
) -> Drawing:
    """
    Renders a crisp vector longitudinal chart for a single biomarker across ALL
    historical dates, with a shaded green normal reference band, dashed ref
    limits, color-coded markers, and non-overlapping annotations.
    """
    d = Drawing(width, height)

    history = [
        h for h in param.get("history", []) if h.get("value") is not None
    ]
    ref_low = param.get("ref_low")
    ref_high = param.get("ref_high")
    unit = param.get("unit", "")

    # Chart inner plot frame
    pad_l = 44.0
    pad_r = 56.0
    pad_t = 22.0
    pad_b = 28.0
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    x0 = pad_l
    y0 = pad_b
    x1 = x0 + plot_w
    y1 = y0 + plot_h

    # Background panel
    d.add(Rect(0, 0, width, height, fillColor=colors.white, strokeColor=None))
    d.add(Rect(x0, y0, plot_w, plot_h, fillColor=C_LIGHT_BG, strokeColor=C_BORDER, strokeWidth=0.6))

    # Mini legend top-right
    leg_y = height - 11.5
    legend_items = [
        (x1 - 195, C_GREEN_BAND, C_GREEN_LINE, "Normal Band", True),
        (x1 - 122, C_RED_DOT, C_RED_DOT, "High", False),
        (x1 - 78, C_AMBER_DOT, C_AMBER_DOT, "Low", False),
        (x1 - 36, C_GREEN_DOT, C_GREEN_DOT, "Normal", False),
    ]
    for lx, fill_c, stroke_c, lbl, is_box in legend_items:
        if is_box:
            d.add(Rect(lx, leg_y - 1.5, 9, 6, fillColor=fill_c, strokeColor=stroke_c, strokeWidth=0.6))
            d.add(String(lx + 12, leg_y - 1, lbl, fontName="Helvetica", fontSize=6.5, fillColor=C_SLATE))
        else:
            d.add(Circle(lx + 3, leg_y + 1.5, 2.8, fillColor=fill_c, strokeColor=colors.white, strokeWidth=0.5))
            d.add(String(lx + 8, leg_y - 1, lbl, fontName="Helvetica", fontSize=6.5, fillColor=C_SLATE))

    if not history:
        d.add(
            String(
                x0 + plot_w / 2,
                y0 + plot_h / 2,
                "No numeric readings available",
                textAnchor="middle",
                fontName="Helvetica-Oblique",
                fontSize=8.5,
                fillColor=C_MUTED,
            )
        )
        return d

    values = [float(h["value"]) for h in history]
    y_candidates = list(values)
    if ref_low is not None:
        y_candidates.append(float(ref_low))
    if ref_high is not None:
        y_candidates.append(float(ref_high))

    raw_min = min(y_candidates)
    raw_max = max(y_candidates)
    span = raw_max - raw_min
    if span <= 1e-6:
        span = max(abs(raw_max) * 0.25, 1.0)
    y_min = raw_min - span * 0.18
    y_max = raw_max + span * 0.22
    if raw_min >= 0 and y_min < 0:
        y_min = 0.0

    def map_y(val: float) -> float:
        ratio = (val - y_min) / max(y_max - y_min, 1e-6)
        return y0 + max(0.0, min(1.0, ratio)) * plot_h

    # 1. Shaded Normal Reference Band
    band_low_val = float(ref_low) if ref_low is not None else y_min
    band_high_val = float(ref_high) if ref_high is not None else y_max
    if ref_low is not None or ref_high is not None:
        by_low = map_y(max(y_min, band_low_val))
        by_high = map_y(min(y_max, band_high_val))
        if by_high > by_low:
            d.add(
                Rect(
                    x0 + 0.5,
                    by_low,
                    plot_w - 1.0,
                    by_high - by_low,
                    fillColor=C_GREEN_BAND,
                    strokeColor=None,
                )
            )

    # 2. Horizontal Gridlines & Y-Axis Ticks (4 evenly spaced ticks)
    for step in range(5):
        tick_val = y_min + (y_max - y_min) * (step / 4.0)
        ty = map_y(tick_val)
        d.add(Line(x0, ty, x1, ty, strokeColor=colors.HexColor("#E2E8F0"), strokeWidth=0.45))
        d.add(
            String(
                x0 - 5,
                ty - 2.5,
                _fmt_num(tick_val),
                textAnchor="end",
                fontName="Helvetica",
                fontSize=6.8,
                fillColor=C_MUTED,
            )
        )

    # Unit label top-left
    if unit:
        d.add(
            String(
                x0,
                height - 11.5,
                f"Unit: {unit}",
                fontName="Helvetica-Bold",
                fontSize=6.8,
                fillColor=C_SLATE,
            )
        )

    # 3. Dashed Reference Boundary Lines + Right-side Ref Labels
    if ref_high is not None:
        ry_hi = map_y(float(ref_high))
        d.add(
            Line(
                x0,
                ry_hi,
                x1,
                ry_hi,
                strokeColor=C_GREEN,
                strokeWidth=0.8,
                strokeDashArray=[3, 2],
            )
        )
        d.add(
            String(
                x1 + 4,
                ry_hi - 2.2,
                f"High {_fmt_num(ref_high)}",
                fontName="Helvetica-Bold",
                fontSize=6.3,
                fillColor=C_GREEN,
            )
        )

    if ref_low is not None:
        ry_lo = map_y(float(ref_low))
        d.add(
            Line(
                x0,
                ry_lo,
                x1,
                ry_lo,
                strokeColor=C_GREEN,
                strokeWidth=0.8,
                strokeDashArray=[3, 2],
            )
        )
        # Avoid overlapping High & Low labels if band is ultra-thin
        lo_label_y = ry_lo - 2.2
        if ref_high is not None and abs(map_y(float(ref_high)) - ry_lo) < 9:
            lo_label_y = ry_lo - 8.5
        d.add(
            String(
                x1 + 4,
                lo_label_y,
                f"Low {_fmt_num(ref_low)}",
                fontName="Helvetica-Bold",
                fontSize=6.3,
                fillColor=C_GREEN,
            )
        )

    # 4. Compute X Coordinates for ALL Historical Points
    n = len(history)
    inner_margin_x = 18.0
    usable_x = max(plot_w - 2 * inner_margin_x, 10.0)
    coords: List[Tuple[float, float, Dict[str, Any]]] = []
    for idx, h in enumerate(history):
        if n == 1:
            px = x0 + plot_w / 2.0
        else:
            px = x0 + inner_margin_x + (idx / (n - 1)) * usable_x
        py = map_y(float(h["value"]))
        coords.append((px, py, h))

    # 5. Connecting Trend PolyLine
    if len(coords) >= 2:
        flat_pts: List[float] = []
        for px, py, _ in coords:
            flat_pts.extend([px, py])
        d.add(PolyLine(flat_pts, strokeColor=C_NAVY, strokeWidth=1.45))

    # Determine which indices get X-axis date ticks & numeric value callouts
    max_date_ticks = 8
    if n <= max_date_ticks:
        date_tick_indices = set(range(n))
    else:
        step_d = max(1, (n - 1) // (max_date_ticks - 1))
        date_tick_indices = set(range(0, n, step_d))
        date_tick_indices.add(n - 1)

    if n <= 12:
        label_indices = set(range(n))
    else:
        # Always annotate first, latest, min, max, and sampled OOR points
        min_i = min(range(n), key=lambda i: float(history[i]["value"]))
        max_i = max(range(n), key=lambda i: float(history[i]["value"]))
        label_indices = {0, n - 1, min_i, max_i}
        stride = max(2, n // 8)
        for i in range(0, n, stride):
            label_indices.add(i)

    # 6. Draw Markers, Value Labels, and X-Axis Date Labels
    for idx, (px, py, h) in enumerate(coords):
        flag = str(h.get("flag", "NORMAL")).upper()
        if flag in {"HIGH", "CRITICAL", "CRITICAL_HIGH"}:
            dot_col = C_RED_DOT
            lbl_col = C_RED
        elif flag in {"LOW", "CRITICAL_LOW"}:
            dot_col = C_AMBER_DOT
            lbl_col = C_AMBER
        else:
            dot_col = C_GREEN_DOT
            lbl_col = C_SLATE

        # Vertical hairline guide to x-axis for ticked dates
        if idx in date_tick_indices:
            d.add(Line(px, y0, px, y0 - 3, strokeColor=C_SLATE, strokeWidth=0.6))
            d.add(
                String(
                    px,
                    y0 - 11.5,
                    _fmt_date_short(h.get("date", "")),
                    textAnchor="middle",
                    fontName="Helvetica",
                    fontSize=6.4,
                    fillColor=C_SLATE,
                )
            )

        # Data marker with white halo
        d.add(Circle(px, py, 3.8, fillColor=dot_col, strokeColor=colors.white, strokeWidth=1.0))

        # Numeric value annotation
        if idx in label_indices:
            place_below = (py > y1 - 14) or (idx % 2 == 1 and n > 6 and py > y0 + 22)
            ly = py - 10.5 if place_below else py + 6.5
            short_f = _flag_short(flag)
            val_txt = f"{_fmt_num(h['value'])}" + (f" ({short_f})" if short_f else "")
            d.add(
                String(
                    px,
                    ly,
                    val_txt,
                    textAnchor="middle",
                    fontName="Helvetica-Bold",
                    fontSize=6.6,
                    fillColor=lbl_col,
                )
            )

    # Re-draw crisp plot border on top
    d.add(Rect(x0, y0, plot_w, plot_h, fillColor=None, strokeColor=C_BORDER, strokeWidth=0.6))
    return d


# ---------------------------------------------------------------------------
# Normalization Adapter (Supports Enriched v15 Analytics + Legacy Shape)
# ---------------------------------------------------------------------------
def _enrich_analytics_if_needed(analytics: Dict[str, Any]) -> Dict[str, Any]:
    """
    Guarantees every expected v15 field exists even if a caller passes a
    minimal analytics dictionary.
    """
    params = analytics.get("parameters", [])
    enriched_params: List[Dict[str, Any]] = []
    all_dates_set = set(analytics.get("all_dates", []))

    for p in params:
        hist = sorted(
            p.get("history", []),
            key=lambda h: str(h.get("date", "")),
        )
        for h in hist:
            if h.get("date"):
                all_dates_set.add(str(h["date"])[:10])

        total_oor = p.get("total_out_of_range_count")
        if total_oor is None:
            total_oor = sum(1 for h in hist if _is_oor_flag(h.get("flag")))

        consec_oor = p.get("consecutive_out_of_range_count")
        if consec_oor is None:
            c = 0
            for h in hist:
                if _is_oor_flag(h.get("flag")):
                    c += 1
                else:
                    c = 0
            consec_oor = c

        max_consec_oor = p.get("max_consecutive_out_of_range_count")
        if max_consec_oor is None:
            c = 0
            mc = 0
            for h in hist:
                if _is_oor_flag(h.get("flag")):
                    c += 1
                    mc = max(mc, c)
                else:
                    c = 0
            max_consec_oor = mc

        first_val = hist[0]["value"] if hist else p.get("latest_value")
        latest_val = hist[-1]["value"] if hist else p.get("latest_value")
        net_delta = p.get("net_delta")
        if net_delta is None and first_val is not None and latest_val is not None and len(hist) >= 2:
            net_delta = round(float(latest_val) - float(first_val), 3)

        pattern_type = p.get("pattern_type")
        if not pattern_type:
            if consec_oor >= 2:
                pattern_type = "PERSISTENT_CONSECUTIVE"
            elif total_oor >= 2:
                pattern_type = "RECURRING_INTERMITTENT"
            elif total_oor == 1:
                pattern_type = "SINGLE_OOR"
            else:
                pattern_type = "NORMAL"

        ep = dict(p)
        ep["history"] = hist
        ep["total_readings"] = len(hist)
        ep["total_out_of_range_count"] = int(total_oor)
        ep["consecutive_out_of_range_count"] = int(consec_oor)
        ep["max_consecutive_out_of_range_count"] = int(max_consec_oor)
        ep["is_recurring_out_of_range"] = int(total_oor) >= 2
        ep["pattern_type"] = pattern_type
        ep["net_delta"] = net_delta
        ep["clinical_panel"] = _infer_panel(ep.get("parameter", ""), ep.get("clinical_panel"))
        ep["suggested_specialist"] = ep.get("suggested_specialist") or "General Physician"
        enriched_params.append(ep)

    all_dates = sorted(all_dates_set)
    recurring = [p for p in enriched_params if p["total_out_of_range_count"] >= 2]
    # Sort recurring: persistent consecutive latest OOR first, then OOR count desc, then name
    recurring.sort(
        key=lambda x: (
            0 if x["consecutive_out_of_range_count"] >= 2 else 1,
            0 if _is_oor_flag(x.get("latest_flag")) else 1,
            -x["total_out_of_range_count"],
            x.get("parameter", "").lower(),
        )
    )
    watchlist = [p for p in enriched_params if p["total_out_of_range_count"] == 1]
    watchlist.sort(key=lambda x: x.get("parameter", "").lower())
    normal_only = [p for p in enriched_params if p["total_out_of_range_count"] == 0]

    out = dict(analytics)
    out["parameters"] = enriched_params
    out["recurring_parameters"] = recurring
    out["watchlist_parameters"] = watchlist
    out["all_dates"] = all_dates
    out["summary_counts"] = {
        "total_biomarkers": len(enriched_params),
        "recurring_oor": len(recurring),
        "single_oor": len(watchlist),
        "normal_all": len(normal_only),
    }
    return out


# ---------------------------------------------------------------------------
# Main Public PDF Generator
# ---------------------------------------------------------------------------
def build_doctor_report_pdf(profile_meta: Dict[str, Any], analytics: Dict[str, Any]) -> bytes:
    """
    Build the structured A4 Longitudinal Clinical Summary PDF for physician review.

    Args:
        profile_meta: {
            "profile_id": "PRF-44D33E47",
            "full_name": "Rajesh Kumar Sharma",
            "age": 48,
            "gender": "Male",
            "abha_address": "rajesh.sharma@abdm" (optional)
        }
        analytics: Output of analyze_longitudinal_trends() across ALL historical dates.

    Returns:
        Raw PDF bytes ready for HTTP application/pdf streaming.
    """
    data = _enrich_analytics_if_needed(analytics)
    now_ist = datetime.now(IST)
    profile_id = str(profile_meta.get("profile_id") or "PRF-UNKNOWN")
    seed = f"{profile_id}-{now_ist.isoformat()}".encode("utf-8")
    doc_id = f"DOC-{now_ist.strftime('%Y%m%d')}-{hashlib.sha256(seed).hexdigest()[:4].upper()}"
    gen_ist_str = now_ist.strftime("%d %b %Y, %H:%M IST")

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=MARGIN_L,
        rightMargin=MARGIN_R,
        topMargin=MARGIN_T,
        bottomMargin=MARGIN_B,
        title=f"MedSaar Clinical Summary - {profile_id}",
        author="MedSaar AI",
    )

    base = getSampleStyleSheet()
    s_normal = ParagraphStyle("MSNormal", parent=base["Normal"], fontName="Helvetica", fontSize=8.3, leading=11, textColor=C_SLATE)
    s_small = ParagraphStyle("MSSmall", parent=base["Normal"], fontName="Helvetica", fontSize=7.4, leading=10, textColor=C_SLATE)
    s_muted = ParagraphStyle("MSMuted", parent=base["Normal"], fontName="Helvetica", fontSize=7.2, leading=9.5, textColor=C_MUTED)
    s_warn = ParagraphStyle("MSWarn", parent=base["Normal"], fontName="Helvetica", fontSize=7.8, leading=10.5, textColor=C_WARN_TEXT)
    s_sec = ParagraphStyle(
        "MSSec",
        parent=base["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=C_NAVY,
        spaceBefore=10,
        spaceAfter=5,
    )
    s_card_title = ParagraphStyle("MSCardTitle", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.2, leading=11.5, textColor=C_NAVY)
    s_tbl_hdr = ParagraphStyle("MSTblHdr", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=7.6, leading=9.5, textColor=colors.white)
    s_tbl_cell = ParagraphStyle("MSTblCell", parent=base["Normal"], fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=C_SLATE)
    s_tbl_bold = ParagraphStyle("MSTblBold", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=7.5, leading=9.5, textColor=C_NAVY)

    elements: List[Any] = []

    # -----------------------------------------------------------------------
    # 0. Mandatory Non-Diagnostic Disclaimer Banner
    # -----------------------------------------------------------------------
    banner_tbl = Table(
        [[Paragraph(f"<b>IMPORTANT CLINICAL NOTICE:</b> {_esc(MANDATORY_BANNER)}", s_warn)]],
        colWidths=[CONTENT_W],
    )
    banner_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), C_WARN_BG),
                ("BOX", (0, 0), (-1, -1), 0.9, C_WARN_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.extend([banner_tbl, Spacer(1, 8)])

    # -----------------------------------------------------------------------
    # Patient Metadata + Historical Coverage Block
    # -----------------------------------------------------------------------
    all_dates = data.get("all_dates", [])
    source_reports = data.get("source_reports", [])
    unique_sources = sorted(
        {str(r.get("source_name") or r.get("source_type") or "Lab").strip() for r in source_reports if r}
    )
    panels_present = sorted({p["clinical_panel"] for p in data["parameters"]})

    period_str = (
        f"{_fmt_date_short(all_dates[0])} – {_fmt_date_short(all_dates[-1])} ({len(all_dates)} dates)"
        if len(all_dates) >= 2
        else (_fmt_date_short(all_dates[0]) if len(all_dates) == 1 else "No active reports")
    )
    sources_str = ", ".join(unique_sources[:4]) + (f" +{len(unique_sources) - 4} more" if len(unique_sources) > 4 else "")
    if not sources_str:
        sources_str = "Uploaded / Linked Reports"

    left_meta = (
        f"<b>PATIENT DETAILS</b><br/>"
        f"<b>Name:</b> {_esc(profile_meta.get('full_name') or 'N/A')}<br/>"
        f"<b>Age / Gender:</b> {_esc(profile_meta.get('age') or '-')} / {_esc(profile_meta.get('gender') or '-')}<br/>"
        f"<b>Profile ID:</b> {_esc(profile_id)}<br/>"
        f"<b>ABHA Address:</b> {_esc(profile_meta.get('abha_address') or 'Not Linked')}"
    )
    right_meta = (
        f"<b>LONGITUDINAL COVERAGE (ALL HISTORICAL DATES)</b><br/>"
        f"<b>Period Covered:</b> {_esc(period_str)}<br/>"
        f"<b>Active Reports:</b> {len(source_reports)} deduplicated report(s)<br/>"
        f"<b>Sources:</b> {_esc(sources_str)}<br/>"
        f"<b>Clinical Panels:</b> {len(panels_present)} categories"
    )

    meta_tbl = Table(
        [[Paragraph(left_meta, s_normal), Paragraph(right_meta, s_normal)]],
        colWidths=[CONTENT_W * 0.48, CONTENT_W * 0.52],
    )
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), C_LIGHT_BG),
                ("BOX", (0, 0), (-1, -1), 0.7, C_BORDER),
                ("LINEAFTER", (0, 0), (0, -1), 0.6, C_BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.extend([meta_tbl, Spacer(1, 7)])

    # 4 KPI Tiles
    counts = data["summary_counts"]
    kpi_w = CONTENT_W / 4.0

    def _kpi_cell(val: int, title: str, subtitle: str, accent_hex: str) -> Paragraph:
        return Paragraph(
            f"<para align='center'>"
            f"<font size='13' color='{accent_hex}'><b>{val}</b></font><br/>"
            f"<font size='7.4' color='#0F172A'><b>{_esc(title)}</b></font><br/>"
            f"<font size='6.5' color='#64748B'>{_esc(subtitle)}</font>"
            f"</para>",
            s_normal,
        )

    kpi_tbl = Table(
        [
            [
                _kpi_cell(counts["total_biomarkers"], "Total Biomarkers", "Canonicalized tests", "#0F172A"),
                _kpi_cell(
                    counts["recurring_oor"],
                    "Recurring Out-of-Range",
                    ">= 2 outside-range values",
                    "#B91C1C" if counts["recurring_oor"] > 0 else "#15803D",
                ),
                _kpi_cell(
                    counts["single_oor"],
                    "Single OOR Watchlist",
                    "Exactly 1 OOR reading",
                    "#B45309" if counts["single_oor"] > 0 else "#15803D",
                ),
                _kpi_cell(counts["normal_all"], "Consistently Normal", "All readings in range", "#15803D"),
            ]
        ],
        colWidths=[kpi_w, kpi_w, kpi_w, kpi_w],
    )
    kpi_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), C_LIGHT_BG),
                ("BACKGROUND", (1, 0), (1, 0), C_RED_BG if counts["recurring_oor"] > 0 else C_GREEN_BG),
                ("BACKGROUND", (2, 0), (2, 0), C_AMBER_BG if counts["single_oor"] > 0 else C_GREEN_BG),
                ("BACKGROUND", (3, 0), (3, 0), C_GREEN_BG),
                ("GRID", (0, 0), (-1, -1), 0.6, C_BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.extend([kpi_tbl, Spacer(1, 6)])

    # -----------------------------------------------------------------------
    # SECTION 1: Recurring Out-of-Range Biomarker Trends (>= 2 OOR Readings)
    # -----------------------------------------------------------------------
    elements.append(
        Paragraph(
            "1. RECURRING OUT-OF-RANGE BIOMARKER TRENDS (>= 2 OUTSIDE-RANGE VALUES)",
            s_sec,
        )
    )

    recurring_params = data["recurring_parameters"]
    if not recurring_params:
        ok_tbl = Table(
            [
                [
                    Paragraph(
                        "<b>All Clear on Recurring Markers:</b> No biomarkers recorded 2 or more out-of-range "
                        "values across the patient's active historical reports.",
                        ParagraphStyle("OK", parent=s_normal, textColor=C_GREEN),
                    )
                ]
            ],
            colWidths=[CONTENT_W],
        )
        ok_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), C_GREEN_BG),
                    ("BOX", (0, 0), (-1, -1), 0.7, C_GREEN_LINE),
                    ("PADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        elements.extend([ok_tbl, Spacer(1, 6)])
    else:
        for p in recurring_params:
            card_flowables = _build_recurring_trend_card(p, s_card_title, s_small, s_muted)
            elements.append(KeepTogether(card_flowables))
            elements.append(Spacer(1, 8))

    # -----------------------------------------------------------------------
    # SECTION 2: Deterministic Specialist Consultation Routing
    # -----------------------------------------------------------------------
    if recurring_params:
        elements.append(
            Paragraph(
                "2. SPECIALIST CONSULTATION ROUTING (DETERMINISTIC — NON-DIAGNOSTIC)",
                s_sec,
            )
        )
        spec_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for p in recurring_params:
            spec_groups[p.get("suggested_specialist") or "General Physician"].append(p)

        spec_rows: List[List[Any]] = [
            [
                Paragraph("Suggested Specialist", s_tbl_hdr),
                Paragraph("Qualifying Biomarkers (>= 2 OOR)", s_tbl_hdr),
                Paragraph("Observed Longitudinal Pattern", s_tbl_hdr),
            ]
        ]
        for spec_name in sorted(spec_groups.keys()):
            items = spec_groups[spec_name]
            bio_names = ", ".join(
                f"{it['parameter']} ({it['total_out_of_range_count']}/{it['total_readings']} OOR)"
                for it in items
            )
            patterns = []
            for it in items:
                if it["consecutive_out_of_range_count"] >= 2:
                    patterns.append(f"Persistent {it.get('latest_flag', 'OOR')} ({it['consecutive_out_of_range_count']} consec.)")
                else:
                    patterns.append(f"Recurring Intermittent ({it['total_out_of_range_count']} OOR)")
            spec_rows.append(
                [
                    Paragraph(f"<b>{_esc(spec_name)}</b>", s_tbl_bold),
                    Paragraph(_esc(bio_names), s_tbl_cell),
                    Paragraph(_esc("; ".join(dict.fromkeys(patterns))), s_tbl_cell),
                ]
            )

        spec_tbl = Table(spec_rows, colWidths=[150, 222, CONTENT_W - 372], repeatRows=1)
        spec_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), C_NAVY),
                    ("BACKGROUND", (0, 1), (-1, -1), C_RED_BG),
                    ("GRID", (0, 0), (-1, -1), 0.5, C_RED_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(KeepTogether([spec_tbl, Spacer(1, 3), Paragraph("<i>Note: Specialty mapping is strictly deterministic from recurring abnormal lab bands and does not represent a medical diagnosis.</i>", s_muted)]))
        elements.append(Spacer(1, 6))

    # -----------------------------------------------------------------------
    # SECTION 3: Single Out-of-Range Watchlist (Exactly 1 OOR Value)
    # -----------------------------------------------------------------------
    watchlist = data["watchlist_parameters"]
    sec3_num = "3" if recurring_params else "2"
    if watchlist:
        elements.append(
            Paragraph(
                f"{sec3_num}. RECENT / SINGLE OUT-OF-RANGE WATCHLIST (EXACTLY 1 OUTSIDE-RANGE VALUE)",
                s_sec,
            )
        )
        w_rows: List[List[Any]] = [
            [
                Paragraph("Biomarker", s_tbl_hdr),
                Paragraph("OOR Reading", s_tbl_hdr),
                Paragraph("Latest Value", s_tbl_hdr),
                Paragraph("Ref Range", s_tbl_hdr),
                Paragraph("OOR Date", s_tbl_hdr),
                Paragraph("Source", s_tbl_hdr),
            ]
        ]
        for p in watchlist:
            oor_entry = next((h for h in reversed(p["history"]) if _is_oor_flag(h.get("flag"))), p["history"][-1])
            latest_entry = p["history"][-1]
            unit = p.get("unit", "")
            oor_flag = str(oor_entry.get("flag", "OOR")).upper()
            flag_hex = "#B91C1C" if oor_flag in {"HIGH", "CRITICAL", "CRITICAL_HIGH"} else "#B45309"

            w_rows.append(
                [
                    Paragraph(f"<b>{_esc(p['parameter'])}</b>", s_tbl_bold),
                    Paragraph(
                        f"<font color='{flag_hex}'><b>{_fmt_num(oor_entry.get('value'))} {_esc(unit)} ({_esc(oor_flag)})</b></font>",
                        s_tbl_cell,
                    ),
                    Paragraph(
                        f"{_fmt_num(latest_entry.get('value'))} {_esc(unit)} ({_esc(latest_entry.get('flag', 'N'))})",
                        s_tbl_cell,
                    ),
                    Paragraph(_esc(_fmt_ref_range(p.get("ref_low"), p.get("ref_high"), unit)), s_tbl_cell),
                    Paragraph(_esc(_fmt_date_short(oor_entry.get("date", ""))), s_tbl_cell),
                    Paragraph(_esc(oor_entry.get("source_name") or oor_entry.get("source_type") or "--"), s_tbl_cell),
                ]
            )

        w_tbl = Table(w_rows, colWidths=[122, 95, 86, 86, 60, CONTENT_W - 449], repeatRows=1)
        w_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), C_SLATE),
                    ("BACKGROUND", (0, 1), (-1, -1), C_AMBER_BG),
                    ("GRID", (0, 0), (-1, -1), 0.45, C_AMBER_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.extend([w_tbl, Spacer(1, 8)])

    # -----------------------------------------------------------------------
    # SECTION 4: Full Longitudinal Biomarker Matrix (ALL Historical Dates)
    # -----------------------------------------------------------------------
    sec4_num = str(int(sec3_num) + (1 if watchlist else 0))
    elements.append(
        Paragraph(
            f"{sec4_num}. FULL LONGITUDINAL BIOMARKER MATRIX (ALL HISTORICAL DATES — GROUPED BY PANEL)",
            s_sec,
        )
    )
    matrix_blocks = _build_full_longitudinal_matrix(
        data["parameters"],
        all_dates,
        s_tbl_hdr,
        s_tbl_cell,
        s_tbl_bold,
        s_muted,
    )
    elements.extend(matrix_blocks)
    elements.append(Spacer(1, 8))

    # -----------------------------------------------------------------------
    # SECTION 5: Source Reports Traceability Appendix
    # -----------------------------------------------------------------------
    sec5_num = str(int(sec4_num) + 1)
    elements.append(
        Paragraph(
            f"{sec5_num}. SOURCE REPORTS INCLUDED IN THIS SUMMARY (TRACEABILITY APPENDIX)",
            s_sec,
        )
    )
    if source_reports:
        src_rows: List[List[Any]] = [
            [
                Paragraph("Report Date", s_tbl_hdr),
                Paragraph("Lab / Source Name", s_tbl_hdr),
                Paragraph("Ingestion Channel", s_tbl_hdr),
                Paragraph("Biomarkers Included", s_tbl_hdr),
            ]
        ]
        for sr in sorted(source_reports, key=lambda r: str(r.get("report_date", "")), reverse=True):
            src_rows.append(
                [
                    Paragraph(_esc(_fmt_date_short(sr.get("report_date", ""))), s_tbl_bold),
                    Paragraph(_esc(sr.get("source_name") or "Uploaded Report"), s_tbl_cell),
                    Paragraph(_esc(sr.get("source_type") or "SCAN_UPLOAD"), s_tbl_cell),
                    Paragraph(f"{sr.get('parameter_count', '--')} parameter(s)", s_tbl_cell),
                ]
            )
        src_tbl = Table(src_rows, colWidths=[82, 215, 130, CONTENT_W - 427], repeatRows=1)
        src_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), C_NAVY),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_LIGHT_BG]),
                    ("GRID", (0, 0), (-1, -1), 0.45, C_BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ]
            )
        )
        elements.append(src_tbl)
    else:
        elements.append(Paragraph("No active source report records found for this profile.", s_muted))

    doc_meta = {
        "doc_id": doc_id,
        "generated_ist": gen_ist_str,
        "profile_id": profile_id,
    }
    doc.build(
        elements,
        canvasmaker=lambda *args, **kwargs: _DoctorReportCanvas(*args, doc_meta=doc_meta, **kwargs),
    )
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Internal Card & Matrix Builders
# ---------------------------------------------------------------------------
def _build_recurring_trend_card(
    p: Dict[str, Any],
    s_card_title: ParagraphStyle,
    s_small: ParagraphStyle,
    s_muted: ParagraphStyle,
) -> List[Any]:
    name = p.get("parameter", "Unknown Parameter")
    loinc = p.get("loinc_code")
    loinc_tag = f"  <font size='7.4' color='#64748B'>(LOINC: {_esc(loinc)})</font>" if loinc and loinc != "UNMAPPED" else ""
    unit = p.get("unit", "")
    latest_flag = str(p.get("latest_flag", "NORMAL")).upper()
    total_oor = p["total_out_of_range_count"]
    total_n = p["total_readings"]
    consec_oor = p["consecutive_out_of_range_count"]

    if consec_oor >= 2:
        badge_txt = f"PERSISTENT {latest_flag} • {total_oor}/{total_n} OOR • {consec_oor} Consecutive"
    else:
        badge_txt = f"RECURRING OOR • {total_oor}/{total_n} OOR • Intermittent"

    is_high_theme = latest_flag in {"HIGH", "CRITICAL", "CRITICAL_HIGH"} or (
        latest_flag == "NORMAL"
        and any(str(h.get("flag", "")).upper() in {"HIGH", "CRITICAL"} for h in p["history"])
    )
    hdr_bg = C_RED_BG if is_high_theme else C_AMBER_BG
    border_col = C_RED_BORDER if is_high_theme else C_AMBER_BORDER
    badge_hex = "#B91C1C" if is_high_theme else "#B45309"

    trend_txt = _trend_arrow(p.get("trend_direction"))
    ref_str = _fmt_ref_range(p.get("ref_low"), p.get("ref_high"), unit)
    latest_val = p.get("latest_value")
    dev_str = _format_ref_deviation(latest_val, p.get("ref_low"), p.get("ref_high"), unit)
    net_delta = p.get("net_delta")
    delta_str = (
        f"{'+' if net_delta > 0 else ''}{_fmt_num(net_delta)} {unit}".strip()
        if net_delta is not None
        else "--"
    )
    specialist = p.get("suggested_specialist") or "General Physician"

    # Build chronological full history log across ALL dates
    hist_parts = []
    for h in p["history"]:
        f_short = _flag_short(h.get("flag"))
        src = h.get("source_name") or h.get("source_type") or ""
        src_part = f", {src[:18]}" if src else ""
        val_part = f"{_fmt_num(h.get('value'))}{(' ' + unit) if unit else ''}"
        if f_short:
            f_col = "#B91C1C" if f_short in {"H", "C"} else "#B45309"
            hist_parts.append(
                f"{_esc(_fmt_date_short(h.get('date', '')))} "
                f"(<font color='{f_col}'><b>{_esc(val_part)} [{f_short}]</b></font>{_esc(src_part)})"
            )
        else:
            hist_parts.append(f"{_esc(_fmt_date_short(h.get('date', '')))} ({_esc(val_part)} [N]{_esc(src_part)})")

    history_line = "<b>All Recorded Dates:</b> " + " &nbsp;|&nbsp; ".join(hist_parts)

    raw_labels = [
        lbl for lbl in (p.get("raw_labels") or []) if lbl and lbl.strip().lower() != name.strip().lower()
    ]
    canon_note = ""
    if raw_labels:
        canon_note = f"<br/><font color='#64748B'><i>*Canonicalized across lab headers: {_esc(', '.join(sorted(set(raw_labels))))}</i></font>"

    # Header bar inside card
    hdr_tbl = Table(
        [
            [
                Paragraph(f"{_esc(name)}{loinc_tag}", s_card_title),
                Paragraph(
                    f"<para align='right'><font color='{badge_hex}'><b>{_esc(badge_txt)}</b></font> &nbsp;|&nbsp; "
                    f"<b>{_esc(trend_txt)}</b></para>",
                    s_small,
                ),
            ]
        ],
        colWidths=[CONTENT_W * 0.44, CONTENT_W * 0.56 - 2],
    )
    hdr_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), hdr_bg),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )

    # Metrics strip inside card
    metrics_tbl = Table(
        [
            [
                Paragraph(f"<b>Ref Range:</b> {_esc(ref_str)}", s_small),
                Paragraph(
                    f"<b>Latest:</b> <font color='{badge_hex}'><b>{_fmt_num(latest_val)} {_esc(unit)}</b></font> "
                    f"({_esc(dev_str)})",
                    s_small,
                ),
                Paragraph(f"<b>Net Change:</b> {_esc(delta_str)}", s_small),
            ],
            [
                Paragraph(
                    f"<b>Suggested Consultation:</b> <font color='#1D4ED8'><b>{_esc(specialist)}</b></font>",
                    s_small,
                ),
                Paragraph(f"<b>Panel:</b> {_esc(p.get('clinical_panel', ''))}", s_muted),
                Paragraph(f"<b>History Span:</b> {total_n} readings", s_muted),
            ],
        ],
        colWidths=[CONTENT_W * 0.34, CONTENT_W * 0.43, CONTENT_W * 0.23 - 2],
    )
    metrics_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("LINEBELOW", (0, 1), (-1, 1), 0.4, C_BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    chart = build_biomarker_trend_chart(p, width=CONTENT_W - 14, height=142.0)

    # Outer bordered wrapper table
    card_tbl = Table(
        [
            [hdr_tbl],
            [metrics_tbl],
            [chart],
            [Paragraph(history_line + canon_note, s_small)],
        ],
        colWidths=[CONTENT_W],
    )
    card_tbl.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.85, border_col),
                ("LEFTPADDING", (0, 0), (-1, 1), 0),
                ("RIGHTPADDING", (0, 0), (-1, 1), 0),
                ("TOPPADDING", (0, 0), (-1, 1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, 1), 0),
                ("LEFTPADDING", (0, 2), (0, 2), 6),
                ("RIGHTPADDING", (0, 2), (0, 2), 6),
                ("TOPPADDING", (0, 2), (0, 2), 4),
                ("BOTTOMPADDING", (0, 2), (0, 2), 2),
                ("BACKGROUND", (0, 3), (0, 3), C_LIGHT_BG),
                ("LINEABOVE", (0, 3), (0, 3), 0.4, C_BORDER),
                ("LEFTPADDING", (0, 3), (0, 3), 7),
                ("RIGHTPADDING", (0, 3), (0, 3), 7),
                ("TOPPADDING", (0, 3), (0, 3), 4.5),
                ("BOTTOMPADDING", (0, 3), (0, 3), 5),
            ]
        )
    )
    return [card_tbl]


def _build_full_longitudinal_matrix(
    parameters: List[Dict[str, Any]],
    all_dates: List[str],
    s_tbl_hdr: ParagraphStyle,
    s_tbl_cell: ParagraphStyle,
    s_tbl_bold: ParagraphStyle,
    s_muted: ParagraphStyle,
) -> List[Any]:
    """
    Renders ALL biomarkers grouped by clinical panel across 100% of historical
    dates. If there are more than 5 unique report dates, automatically chunks
    date columns into consecutive 5-date blocks so every historical value stays
    legible on A4 portrait width without truncation.
    """
    if not parameters or not all_dates:
        return [Paragraph("No active biomarker observations available.", s_muted)]

    # Group parameters by clinical panel in clinical display order
    panel_map: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in parameters:
        panel_map[p["clinical_panel"]].append(p)
    for plist in panel_map.values():
        plist.sort(key=lambda x: x.get("parameter", "").lower())

    ordered_panels = [pnl for pnl in PANEL_DISPLAY_ORDER if pnl in panel_map]
    for pnl in sorted(panel_map.keys()):
        if pnl not in ordered_panels:
            ordered_panels.append(pnl)

    chunk_size = 5
    date_chunks = [all_dates[i : i + chunk_size] for i in range(0, len(all_dates), chunk_size)]
    flowables: List[Any] = []

    for c_idx, chunk_dates in enumerate(date_chunks):
        is_last_chunk = c_idx == len(date_chunks) - 1
        if len(date_chunks) > 1:
            start_n = c_idx * chunk_size + 1
            end_n = start_n + len(chunk_dates) - 1
            flowables.append(
                Paragraph(
                    f"<b>Timeline Segment {c_idx + 1} of {len(date_chunks)}:</b> "
                    f"Dates {start_n}–{end_n} of {len(all_dates)} "
                    f"({_fmt_date_short(chunk_dates[0])} to {_fmt_date_short(chunk_dates[-1])})",
                    s_muted,
                )
            )
            flowables.append(Spacer(1, 3))

        # Column widths
        param_w = 130.0
        ref_w = 72.0
        trend_w = 48.0 if is_last_chunk else 0.0
        rem_w = CONTENT_W - param_w - ref_w - trend_w
        date_w = rem_w / len(chunk_dates)

        col_widths = [param_w, ref_w] + [date_w] * len(chunk_dates) + ([trend_w] if is_last_chunk else [])
        total_cols = len(col_widths)

        hdr_row = [
            Paragraph("Parameter (Unit)", s_tbl_hdr),
            Paragraph("Ref Range", s_tbl_hdr),
        ] + [
            Paragraph(f"<para align='center'>{_esc(_fmt_date_short(d))}</para>", s_tbl_hdr)
            for d in chunk_dates
        ]
        if is_last_chunk:
            hdr_row.append(Paragraph("<para align='center'>Trend</para>", s_tbl_hdr))

        rows: List[List[Any]] = [hdr_row]
        style_cmds: List[Any] = [
            ("BACKGROUND", (0, 0), (-1, 0), C_NAVY),
            ("GRID", (0, 0), (-1, -1), 0.4, C_BORDER),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]

        row_idx = 1
        for pnl in ordered_panels:
            # Panel sub-header spanning all columns
            panel_row = [Paragraph(f"<b>[{_esc(pnl)}]</b>", s_tbl_bold)] + [""] * (total_cols - 1)
            rows.append(panel_row)
            style_cmds.extend(
                [
                    ("SPAN", (0, row_idx), (-1, row_idx)),
                    ("BACKGROUND", (0, row_idx), (-1, row_idx), C_PANEL_BG),
                    ("TOPPADDING", (0, row_idx), (-1, row_idx), 3),
                    ("BOTTOMPADDING", (0, row_idx), (-1, row_idx), 3),
                ]
            )
            row_idx += 1

            for p in panel_map[pnl]:
                unit = p.get("unit", "")
                p_label = f"{p['parameter']}" + (f" ({unit})" if unit else "")
                ref_str = _fmt_ref_range(p.get("ref_low"), p.get("ref_high"))

                # Map date -> reading (if multiple readings on same date, keep latest)
                by_date: Dict[str, Dict[str, Any]] = {}
                for h in p["history"]:
                    d_key = str(h.get("date", ""))[:10]
                    if d_key:
                        by_date[d_key] = h

                r_cells: List[Any] = [
                    Paragraph(_esc(p_label), s_tbl_cell),
                    Paragraph(_esc(ref_str), s_tbl_cell),
                ]

                for d_col_offset, d_key in enumerate(chunk_dates):
                    col_i = 2 + d_col_offset
                    rec = by_date.get(d_key)
                    if not rec:
                        r_cells.append(Paragraph("<para align='center'><font color='#94A3B8'>--</font></para>", s_tbl_cell))
                    else:
                        f_short = _flag_short(rec.get("flag"))
                        val_s = _fmt_num(rec.get("value"))
                        if f_short in {"H", "C"}:
                            r_cells.append(
                                Paragraph(
                                    f"<para align='center'><font color='#B91C1C'><b>{val_s} ({f_short})</b></font></para>",
                                    s_tbl_cell,
                                )
                            )
                            style_cmds.append(("BACKGROUND", (col_i, row_idx), (col_i, row_idx), C_RED_BG))
                        elif f_short in {"L", "A"}:
                            r_cells.append(
                                Paragraph(
                                    f"<para align='center'><font color='#B45309'><b>{val_s} ({f_short})</b></font></para>",
                                    s_tbl_cell,
                                )
                            )
                            style_cmds.append(("BACKGROUND", (col_i, row_idx), (col_i, row_idx), C_AMBER_BG))
                        else:
                            r_cells.append(Paragraph(f"<para align='center'>{val_s}</para>", s_tbl_cell))

                if is_last_chunk:
                    t_short = _trend_short(p.get("trend_direction"))
                    t_col = "#B91C1C" if p["total_out_of_range_count"] >= 2 else "#334155"
                    r_cells.append(
                        Paragraph(
                            f"<para align='center'><font color='{t_col}'><b>{t_short}</b></font></para>",
                            s_tbl_cell,
                        )
                    )

                rows.append(r_cells)
                row_idx += 1

        tbl = Table(rows, colWidths=col_widths, repeatRows=1)
        tbl.setStyle(TableStyle(style_cmds))
        flowables.append(tbl)
        if not is_last_chunk:
            flowables.append(Spacer(1, 8))

    return flowables


# ---------------------------------------------------------------------------
# Quick Offline Visual Self-Test (python3 -m app.services.doctor_pdf)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    sample_profile = {
        "profile_id": "PRF-44D33E47",
        "full_name": "Rajesh Kumar Sharma",
        "age": 48,
        "gender": "Male",
        "abha_address": "rajesh.sharma@abdm",
    }
    sample_analytics = {
        "all_dates": ["2025-03-15", "2025-07-18", "2025-11-10", "2026-03-15", "2026-07-18", "2026-12-18"],
        "source_reports": [
            {"report_date": "2026-12-18", "source_name": "Dr. Lal PathLabs", "source_type": "SCAN_UPLOAD", "parameter_count": 4},
            {"report_date": "2026-07-18", "source_name": "Tata 1mg", "source_type": "SCAN_UPLOAD", "parameter_count": 3},
            {"report_date": "2026-03-15", "source_name": "ABDM Sandbox Lab", "source_type": "ABDM_FHIR", "parameter_count": 3},
            {"report_date": "2025-11-10", "source_name": "SRL Diagnostics", "source_type": "SCAN_UPLOAD", "parameter_count": 2},
            {"report_date": "2025-07-18", "source_name": "Tata 1mg", "source_type": "SCAN_UPLOAD", "parameter_count": 2},
            {"report_date": "2025-03-15", "source_name": "Local Pathology", "source_type": "SCAN_UPLOAD", "parameter_count": 2},
        ],
        "parameters": [
            {
                "parameter": "HbA1c",
                "loinc_code": "4548-4",
                "unit": "%",
                "ref_low": 4.0,
                "ref_high": 5.6,
                "latest_value": 7.1,
                "latest_flag": "HIGH",
                "trend_direction": "INCREASING",
                "suggested_specialist": "Endocrinologist or Diabetologist",
                "clinical_panel": "GLYCEMIC PANEL",
                "history": [
                    {"date": "2025-03-15", "value": 5.9, "flag": "HIGH", "source_name": "Local Pathology"},
                    {"date": "2025-07-18", "value": 6.1, "flag": "HIGH", "source_name": "Tata 1mg"},
                    {"date": "2025-11-10", "value": 6.3, "flag": "HIGH", "source_name": "SRL Diagnostics"},
                    {"date": "2026-03-15", "value": 6.4, "flag": "HIGH", "source_name": "ABDM Sandbox Lab"},
                    {"date": "2026-07-18", "value": 6.8, "flag": "HIGH", "source_name": "Tata 1mg"},
                    {"date": "2026-12-18", "value": 7.1, "flag": "HIGH", "source_name": "Dr. Lal PathLabs"},
                ],
            },
            {
                "parameter": "Vitamin B12",
                "loinc_code": "2132-9",
                "unit": "pg/mL",
                "ref_low": 211.0,
                "ref_high": 911.0,
                "latest_value": 178.0,
                "latest_flag": "LOW",
                "trend_direction": "DECREASING",
                "suggested_specialist": "General Physician",
                "clinical_panel": "VITAMINS & MINERALS",
                "raw_labels": ["Vitamin B-12", "Vitamin B12"],
                "history": [
                    {"date": "2026-03-15", "value": 185.0, "flag": "LOW", "source_name": "ABDM Sandbox Lab"},
                    {"date": "2026-07-18", "value": 220.0, "flag": "NORMAL", "source_name": "Tata 1mg"},
                    {"date": "2026-12-18", "value": 178.0, "flag": "LOW", "source_name": "Dr. Lal PathLabs"},
                ],
            },
            {
                "parameter": "Vitamin D (25-OH)",
                "loinc_code": "1989-3",
                "unit": "ng/mL",
                "ref_low": 20.0,
                "ref_high": 50.0,
                "latest_value": 16.9,
                "latest_flag": "LOW",
                "trend_direction": "INSUFFICIENT_DATA",
                "suggested_specialist": "General Physician or Orthopedist",
                "clinical_panel": "VITAMINS & MINERALS",
                "history": [
                    {"date": "2026-12-18", "value": 16.9, "flag": "LOW", "source_name": "Dr. Lal PathLabs"},
                ],
            },
            {
                "parameter": "Total Leucocyte Count (WBC)",
                "loinc_code": "6690-2",
                "unit": "/cumm",
                "ref_low": 4000.0,
                "ref_high": 11000.0,
                "latest_value": 6950.0,
                "latest_flag": "NORMAL",
                "trend_direction": "STABLE",
                "clinical_panel": "HEMATOLOGY / CBC",
                "raw_labels": ["total leucocyte count", "total leucocyte count(WBC)"],
                "history": [
                    {"date": "2025-03-15", "value": 6500.0, "flag": "NORMAL", "source_name": "Local Pathology"},
                    {"date": "2025-07-18", "value": 6700.0, "flag": "NORMAL", "source_name": "Tata 1mg"},
                    {"date": "2025-11-10", "value": 6800.0, "flag": "NORMAL", "source_name": "SRL Diagnostics"},
                    {"date": "2026-03-15", "value": 6850.0, "flag": "NORMAL", "source_name": "ABDM Sandbox Lab"},
                    {"date": "2026-07-18", "value": 7100.0, "flag": "NORMAL", "source_name": "Tata 1mg"},
                    {"date": "2026-12-18", "value": 6950.0, "flag": "NORMAL", "source_name": "Dr. Lal PathLabs"},
                ],
            },
        ],
    }
    pdf_out = build_doctor_report_pdf(sample_profile, sample_analytics)
    with open("sample_doctor_report.pdf", "wb") as f:
        f.write(pdf_out)
    print(f"Generated sample_doctor_report.pdf ({len(pdf_out):,} bytes)")