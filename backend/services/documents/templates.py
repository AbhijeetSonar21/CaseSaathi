"""
Court-format templates: reading an uploaded Word or PDF format into a reviewable spec, and
building the three sample Word formats that ship with the app.

Format spec (stored in document_templates.spec, edited by the advocate in review):

    {
      "version": 1, "source_format": "docx" | "pdf", "mode": "fill" | "style",
      "page": {"size": "A4", "width_mm": 210, "height_mm": 297, "margins_mm": {top,bottom,left,right}},
      "typography": {"font_family", "font_size_pt", "line_spacing", "space_after_pt", "align", "fonts_used": []},
      "header_text", "footer_text",
      "skeleton": [{"index", "text", "align", "bold"}],      # what the format looks like, top to bottom
      "placeholders": [{"token", "label", "kind", "field", "count"}],   # field = engine field or null (unmapped)
      "body_marker": {"token": "{{BODY}}"} | null,
      "provides": {court_header, cause_title, title, intro, verification, signature, notice_head, vakalatnama_body},
      "sections": [{"key", "label", "present"}],
      "doc_type_guess": "affidavit", "suggested_name": "Affidavit - A4, 12 pt, 1.5 spacing",
      "warnings": [ ... plain-language notes ... ]
    }

.docx   deterministic parse with python-docx (page, margins, fonts, spacing, header/footer,
        paragraph skeleton, placeholders). Filled in place at generation time.
.pdf    layout read with pdfplumber (page size, margins, dominant font and size, line pitch)
        plus the placeholders found in its text; a model call (purpose "template") may refine
        the section / field map, and code sanity-checks whatever it returns. The document is
        then REBUILT as Word from the IR following this spec (style mode).
"""

from __future__ import annotations

import io
import re
import statistics
import zipfile
from collections import Counter
from typing import Any, Optional

from pydantic import BaseModel

from . import fieldmap
from .ir import PAGE_SIZES_MM, Margins, PageSpec

SPEC_VERSION = 1
MAX_TEMPLATE_BYTES = 15 * 1024 * 1024

SECTION_KEYS = [
    ("court_header", "Court heading"),
    ("cause_title", "Cause title (parties)"),
    ("title", "Document title"),
    ("intro", "Opening statement"),
    ("body", "Numbered paragraphs"),
    ("prayer", "Prayer"),
    ("verification", "Verification"),
    ("signature", "Signature block"),
    ("annexures", "Annexures"),
]

DOC_TYPE_WORDS = [
    ("affidavit", r"\baffidavit\b|प्रतिज्ञापत्र|शपथ|అఫిడవిట్|ప్రమాణ"),
    ("vakalatnama", r"\bvakalat\w*|वकालत|వకాలత్"),
    ("legal_notice", r"\blegal notice\b|\bnotice\b|नोटीस|नोटिस"),
    ("plaint", r"\bplaint\b|वाद-?पत्र|दावा"),
    ("written_statement", r"\bwritten statement\b"),
    ("bail_application", r"\bbail\b|जमानत|जामीन"),
    ("petition_draft", r"\bpetition\b|याचिका"),
]
DOC_TYPE_LABEL = {
    "affidavit": "Affidavit", "vakalatnama": "Vakalatnama", "legal_notice": "Legal notice", "plaint": "Plaint",
    "written_statement": "Written statement", "bail_application": "Bail application", "petition_draft": "Petition",
}


class TemplateError(ValueError):
    """Plain-language problem with an uploaded format (safe to show to the advocate)."""


# ─────────────────────────────── file sniffing ───────────────────────────────


def sniff_format(data: bytes, filename: str) -> str:
    """'docx' | 'pdf'. Raises TemplateError for anything else."""
    name = (filename or "").lower()
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" in z.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
    if name.endswith(".doc"):
        raise TemplateError("Old .doc files can't be read. Please save the format as .docx (Word) or PDF and upload it again.")
    raise TemplateError("Please upload a Word (.docx) or PDF file.")


# ─────────────────────────────── helpers ───────────────────────────────


def _mm(emu) -> float:
    return round(emu / 36000.0, 1) if emu is not None else 0.0


def nearest_page_size(w_mm: float, h_mm: float) -> str:
    best, best_d = "A4", 1e9
    for name, (w, h) in PAGE_SIZES_MM.items():
        d = abs(w - w_mm) + abs(h - h_mm)
        if d < best_d:
            best, best_d = name, d
    return best


def _clean_font(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    n = re.sub(r"^[A-Z]{6}\+", "", name)
    n = n.replace("PSMT", "").replace("MT", "")
    n = re.sub(r"[-,](Bold|Italic|BoldItalic|Regular|Roman)$", "", n, flags=re.I)
    n = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n)
    return n.strip() or None


def guess_doc_type(text: str, filename: str = "") -> Optional[str]:
    hay = f"{text[:1500]} {filename}".lower()
    for key, pat in DOC_TYPE_WORDS:
        if re.search(pat, hay, re.I):
            return key
    return None


def suggest_name(doc_type: Optional[str], page: dict, ty: dict) -> str:
    label = DOC_TYPE_LABEL.get(doc_type or "", "Court format")
    size = page.get("size", "A4")
    pt = ty.get("font_size_pt")
    ls = ty.get("line_spacing")
    bits = [size]
    if pt:
        bits.append(f"{pt:g} pt")
    if ls:
        bits.append(f"{ls:g} spacing")
    return f"{label} - " + ", ".join(bits)


def _detect_provides(lines: list[str], tokens_fields: set[str]) -> dict[str, bool]:
    """Which composed blocks does the format already provide? `lines` = top-to-bottom text lines."""
    up = [l.strip() for l in lines if l.strip()]
    joined = "\n".join(up)
    first30 = up[:30]
    prov = {
        "court_header": bool({"court_name", "court_line"} & tokens_fields) or any(re.match(r"(?i)^(in the|before the)\b.*\bcourt\b|^in the court of", l) for l in first30[:6]),
        "cause_title": bool({"plaintiff", "defendant"} & tokens_fields) or any(re.search(r"(?i)\b(versus|vs\.?)\b", l) for l in first30),
        "title": any(re.match(r"(?i)^(affidavit|plaint|petition|written statement|vakalatnama|legal notice|application|notice|memo)\b", l) for l in first30)
        or bool({"doc_title"} & tokens_fields),
        "intro": bool(re.search(r"(?i)solemnly (affirm|swear|declare)|do hereby (state|declare|affirm|solemnly)|most respectfully (sheweth|submit)|submits as under", joined)),
        "verification": any(re.match(r"(?i)^verification\b", l) for l in up),
        "signature": any(re.match(r"(?i)^(deponent|\(?signature|advocate for|plaintiff|petitioner|executant|accepted|signed|yours\s+(faithfully|truly|sincerely))\b", l) for l in up[-12:]),
        "notice_head": any(re.match(r"(?i)^to[,:]?$", l) or re.match(r"(?i)^subject\b", l) for l in up),
        "vakalatnama_body": bool(re.search(r"(?i)(appoint|retain).{0,80}advocate", joined)),
    }
    return prov


def provides_to_skip_kinds(provides: dict[str, Any]) -> set[str]:
    """Composed block kinds/types the renderer must not print because the format already has them."""
    skip: set[str] = set()
    if provides.get("court_header"):
        skip.add("court_header")
    if provides.get("cause_title"):
        skip.add("cause_title")
    if provides.get("title"):
        skip |= {"title", "subtitle"}
    if provides.get("intro"):
        skip |= {"intro", "shewith"}
    if provides.get("verification"):
        skip.add("verification")
    if provides.get("signature"):
        skip |= {"signature", "yours"}
    if provides.get("notice_head"):
        skip |= {"letterhead", "through", "date_line", "to", "addressee", "subject", "salutation", "intro"}
    if provides.get("vakalatnama_body"):
        skip |= {"vakalatnama_body", "vakalatnama_ratify", "vakalatnama_witness"}
    return skip


def page_from_spec(spec: dict) -> PageSpec:
    """The IR PageSpec that mirrors a format spec (what the on-screen page should look like)."""
    pg = (spec or {}).get("page") or {}
    ty = (spec or {}).get("typography") or {}
    m = pg.get("margins_mm") or {}
    size = pg.get("size") if pg.get("size") in PAGE_SIZES_MM else "A4"
    try:
        return PageSpec(
            size=size,
            margins_mm=Margins(
                top_mm=float(m.get("top", 25.4)), bottom_mm=float(m.get("bottom", 25.4)),
                left_mm=float(m.get("left", 38.1)), right_mm=float(m.get("right", 25.4)),
            ),
            font_family=ty.get("font_family") or "Times New Roman",
            font_size_pt=float(ty.get("font_size_pt") or 12),
            line_spacing=float(ty.get("line_spacing") or 1.5),
            paragraph_spacing_pt=float(ty.get("space_after_pt") if ty.get("space_after_pt") is not None else 6),
            align=ty.get("align") if ty.get("align") in ("left", "justify") else "justify",
        )
    except Exception:
        return PageSpec()


def sanitize_spec(spec: dict) -> dict:
    """Coerce an advocate-edited spec back into the known shape (never trust stored or posted JSON)."""
    out = dict(spec or {})
    out["version"] = SPEC_VERSION
    pg = dict(out.get("page") or {})
    pg["size"] = pg.get("size") if pg.get("size") in PAGE_SIZES_MM else "A4"
    m = dict(pg.get("margins_mm") or {})
    for k, d in (("top", 25.4), ("bottom", 25.4), ("left", 38.1), ("right", 25.4)):
        try:
            v = float(m.get(k, d))
        except (TypeError, ValueError):
            v = d
        m[k] = max(5.0, min(v, 80.0))
    pg["margins_mm"] = m
    out["page"] = pg
    ty = dict(out.get("typography") or {})
    try:
        ty["font_size_pt"] = max(6.0, min(float(ty.get("font_size_pt") or 12), 28.0))
        ty["line_spacing"] = max(0.8, min(float(ty.get("line_spacing") or 1.5), 3.0))
    except (TypeError, ValueError):
        ty["font_size_pt"], ty["line_spacing"] = 12.0, 1.5
    ty["font_family"] = str(ty.get("font_family") or "Times New Roman")[:80]
    out["typography"] = ty
    fixed = []
    for ph in out.get("placeholders") or []:
        if not isinstance(ph, dict) or not ph.get("token"):
            continue
        field = ph.get("field")
        fixed.append({
            "token": str(ph["token"])[:80], "label": str(ph.get("label") or "")[:80], "kind": str(ph.get("kind") or "braces"),
            "field": field if field in fieldmap.KNOWN_FIELDS else None, "count": int(ph.get("count") or 1),
        })
    out["placeholders"] = fixed
    out["mode"] = out.get("mode") if out.get("mode") in ("fill", "style") else "style"
    out["provides"] = {k: bool(v) for k, v in (out.get("provides") or {}).items()}
    return out


# ─────────────────────────────── DOCX parsing ───────────────────────────────


def parse_docx(data: bytes, filename: str = "") -> dict:
    from docx import Document as DocxDocument

    try:
        d = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise TemplateError("This Word file could not be read. Re-save it as .docx and upload again.") from exc

    sec = d.sections[0]
    w_mm, h_mm = _mm(sec.page_width), _mm(sec.page_height)
    page = {
        "size": nearest_page_size(w_mm, h_mm), "width_mm": w_mm, "height_mm": h_mm,
        "margins_mm": {"top": _mm(sec.top_margin), "bottom": _mm(sec.bottom_margin), "left": _mm(sec.left_margin), "right": _mm(sec.right_margin)},
    }

    # typography: dominant font/size by characters, spacing/alignment by paragraphs
    font_chars: Counter = Counter()
    size_chars: Counter = Counter()
    spacings: list[float] = []
    short_spacings: list[float] = []
    afters: list[float] = []
    aligns: Counter = Counter()
    normal = d.styles["Normal"]
    normal_font = normal.font.name
    normal_size = normal.font.size.pt if normal.font.size else None
    for p in d.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue
        for r in p.runs:
            n = len(r.text.strip())
            if not n:
                continue
            fname = r.font.name or p.style.font.name or normal_font
            fsize = (r.font.size.pt if r.font.size else None) or (p.style.font.size.pt if p.style.font and p.style.font.size else None) or normal_size
            if fname:
                font_chars[fname] += n
            if fsize:
                size_chars[round(fsize, 1)] += n
        pf = p.paragraph_format
        ls = pf.line_spacing if pf.line_spacing is not None else p.style.paragraph_format.line_spacing
        # body spacing is read from body-length paragraphs; headings and party lines are often tighter
        if len(txt) > 60:
            if isinstance(ls, float):
                spacings.append(ls)
            elif ls is not None and hasattr(ls, "pt") and normal_size:
                spacings.append(round(ls.pt / (normal_size * 1.15), 2))
        elif isinstance(ls, float):
            short_spacings.append(ls)
        sa = pf.space_after if pf.space_after is not None else p.style.paragraph_format.space_after
        if sa is not None:
            afters.append(sa.pt)
        if len(txt) > 60 and p.alignment is not None:
            aligns[str(p.alignment).split(".")[-1].split(" ")[0].lower()] += 1
    ns = normal.paragraph_format.line_spacing
    font = (font_chars.most_common(1)[0][0] if font_chars else normal_font) or "Times New Roman"
    size = (size_chars.most_common(1)[0][0] if size_chars else normal_size) or 12.0
    pool = spacings or short_spacings
    spacing = round(statistics.median(pool) * 4) / 4 if pool else (ns if isinstance(ns, float) else 1.15)
    align = "justify" if aligns.get("justify", 0) >= aligns.get("left", 0) and aligns.get("justify", 0) > 0 else "left"
    typography = {
        "font_family": font, "font_size_pt": float(size), "line_spacing": float(spacing),
        "space_after_pt": round(statistics.median(afters), 1) if afters else 6.0, "align": align,
        "fonts_used": [f for f, _ in font_chars.most_common(5)],
    }

    # skeleton + tokens
    skeleton: list[dict] = []
    lines: list[str] = []
    for i, p in enumerate(d.paragraphs):
        t = p.text.strip()
        if not t:
            continue
        lines.append(t)
        if len(skeleton) < 60:
            bold = any(r.bold for r in p.runs if r.text.strip())
            skeleton.append({"index": i, "text": t[:140], "align": (str(p.alignment).split(".")[-1].split(" ")[0].lower() if p.alignment is not None else "left"), "bold": bool(bold)})
    # tables, headers, footers also carry placeholders
    all_text: list[str] = list(lines)
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                for cp in c.paragraphs:
                    if cp.text.strip():
                        all_text.append(cp.text.strip())
    header_text, footer_text = "", ""
    for s in d.sections[:1]:
        header_text = " ".join(p.text.strip() for p in s.header.paragraphs if p.text.strip())
        footer_text = " ".join(p.text.strip() for p in s.footer.paragraphs if p.text.strip())
        if header_text:
            all_text.append(header_text)
        if footer_text:
            all_text.append(footer_text)

    ph_counter: dict[str, dict] = {}
    body_marker = None
    for t in all_text:
        for tok in fieldmap.find_tokens(t):
            if tok.kind == "blank":
                continue  # blanks are matched by context at fill time; listed below
            if fieldmap.is_body_marker(tok.label):
                if body_marker is None and t.strip() == tok.token:
                    body_marker = {"token": tok.token}
                continue
            e = ph_counter.setdefault(tok.token, {"token": tok.token, "label": tok.label, "kind": tok.kind, "field": tok.field, "count": 0})
            e["count"] += 1
    blanks_mapped = 0
    blanks_total = 0
    for t in all_text:
        for tok in fieldmap.find_tokens(t):
            if tok.kind == "blank":
                blanks_total += 1
                if tok.field:
                    blanks_mapped += 1
    placeholders = list(ph_counter.values())
    tokens_fields = {p["field"] for p in placeholders if p["field"]}
    provides = _detect_provides(lines, tokens_fields)
    mode = "fill" if (body_marker or placeholders or blanks_mapped) else "style"

    doc_type = guess_doc_type("\n".join(lines[:12]), filename)
    warnings: list[str] = []
    unmapped = [p["token"] for p in placeholders if not p["field"]]
    if unmapped:
        warnings.append(f"{len(unmapped)} placeholder(s) are not matched to case details yet: {', '.join(unmapped[:6])}. Match them below or they will print as highlighted blanks.")
    if mode == "style":
        warnings.append("No placeholders or body marker found. The page setup, fonts, header and footer of this format will be applied to the generated document.")
    elif not body_marker:
        warnings.append("No body marker found. Generated paragraphs will be inserted before the verification or signature section. Add {{BODY}} where they should go for exact control.")
    if blanks_total and not blanks_mapped:
        warnings.append("Blank lines (____) were found but could not be matched to case details; they will stay blank for filling by hand.")

    sections = [{"key": k, "label": lbl, "present": bool(provides.get(k)) or (k == "body" and bool(body_marker))} for k, lbl in SECTION_KEYS]
    spec = {
        "version": SPEC_VERSION, "source_format": "docx", "mode": mode, "page": page, "typography": typography,
        "header_text": header_text[:300], "footer_text": footer_text[:300], "skeleton": skeleton,
        "placeholders": placeholders, "blanks": {"total": blanks_total, "matched": blanks_mapped},
        "body_marker": body_marker, "provides": provides, "sections": sections,
        "doc_type_guess": doc_type, "warnings": warnings,
    }
    spec["suggested_name"] = suggest_name(doc_type, page, typography)
    return spec


# ─────────────────────────────── PDF parsing ───────────────────────────────


class _PdfSection(BaseModel):
    key: str
    present: bool


class _PdfField(BaseModel):
    label: str
    field: str  # one of the known field keys, or "" when none fits


class _PdfRead(BaseModel):
    document_type: str
    language: str
    sections: list[_PdfSection]
    fields: list[_PdfField]
    numbering_style: str
    notes: list[str]


def _pdf_layout(data: bytes) -> dict:
    import pdfplumber

    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:
        raise TemplateError("This PDF could not be read. Re-save it and upload again.") from exc
    with pdf:
        if not pdf.pages:
            raise TemplateError("This PDF has no pages.")
        pg0 = pdf.pages[0]
        w_mm, h_mm = round(float(pg0.width) / 72 * 25.4, 1), round(float(pg0.height) / 72 * 25.4, 1)
        fonts: Counter = Counter()
        sizes: Counter = Counter()
        lefts, rights, tops, bottoms = [], [], [], []
        line_tops: list[float] = []
        text_lines: list[str] = []
        bold_lines: set[str] = set()
        total_chars = 0
        for page in pdf.pages[:4]:
            chars = [c for c in page.chars if c.get("text", "").strip()]
            total_chars += len(chars)
            for c in chars:
                fonts[_clean_font(c.get("fontname"))] += 1
                sizes[round(float(c.get("size", 0)), 1)] += 1
            if chars:
                lefts.append(min(c["x0"] for c in chars))
                rights.append(float(page.width) - max(c["x1"] for c in chars))
                tops.append(min(c["top"] for c in chars))
                bottoms.append(float(page.height) - max(c["bottom"] for c in chars))
            try:
                txt = page.extract_text(layout=False) or ""
            except Exception:
                txt = ""
            text_lines += [l for l in txt.splitlines() if l.strip()]
        # line pitch from the first page: cluster chars by rounded top
        tops_rounded = sorted({round(float(c["top"]), 0) for c in pg0.chars if c.get("text", "").strip()})
        gaps = [b - a for a, b in zip(tops_rounded, tops_rounded[1:]) if 8 <= b - a <= 60]
    body_size = sizes.most_common(1)[0][0] if sizes else 12.0
    pitch = statistics.median(gaps) if gaps else body_size * 1.5
    spacing = max(1.0, min(2.0, round(pitch / (body_size * 1.15) * 4) / 4))
    font = next((f for f, _ in fonts.most_common() if f), "Times New Roman")
    return {
        "width_mm": w_mm, "height_mm": h_mm,
        "margins": {
            "left": round(min(lefts) / 72 * 25.4, 1) if lefts else 25.4,
            "right": round(min(rights) / 72 * 25.4, 1) if rights else 25.4,
            "top": round(min(tops) / 72 * 25.4, 1) if tops else 25.4,
            "bottom": round(min(bottoms) / 72 * 25.4, 1) if bottoms else 25.4,
        },
        "font": font, "size": float(body_size), "spacing": float(spacing),
        "fonts_used": [f for f, _ in fonts.most_common(4) if f], "text_lines": text_lines, "has_text": total_chars > 20,
    }


async def parse_pdf(data: bytes, filename: str = "") -> dict:
    import asyncio

    from services import ai_gateway

    lay = await asyncio.to_thread(_pdf_layout, data)
    page = {
        "size": nearest_page_size(lay["width_mm"], lay["height_mm"]), "width_mm": lay["width_mm"], "height_mm": lay["height_mm"],
        "margins_mm": {k: max(10.0, min(v, 60.0)) for k, v in lay["margins"].items()},
    }
    typography = {
        "font_family": lay["font"] if lay["font"] and lay["font"].lower() not in ("unknown",) else "Times New Roman",
        "font_size_pt": lay["size"], "line_spacing": lay["spacing"], "space_after_pt": 6.0, "align": "justify",
        "fonts_used": lay["fonts_used"],
    }
    lines = lay["text_lines"]
    skeleton = [{"index": i, "text": t[:140], "align": "left", "bold": False} for i, t in enumerate(lines[:60])]
    ph_counter: dict[str, dict] = {}
    blanks_total = blanks_mapped = 0
    for t in lines:
        for tok in fieldmap.find_tokens(t):
            if tok.kind == "blank":
                blanks_total += 1
                blanks_mapped += 1 if tok.field else 0
                continue
            if fieldmap.is_body_marker(tok.label):
                continue
            e = ph_counter.setdefault(tok.token, {"token": tok.token, "label": tok.label, "kind": tok.kind, "field": tok.field, "count": 0})
            e["count"] += 1
    placeholders = list(ph_counter.values())
    provides = _detect_provides(lines, {p["field"] for p in placeholders if p["field"]})
    doc_type = guess_doc_type("\n".join(lines[:12]), filename)
    warnings = ["PDF formats are rebuilt as Word documents that follow this layout. Check the preview and correct anything below."]
    if not lay["has_text"]:
        warnings.append("This PDF has no selectable text (it may be a scan). Page size and margins were read; fonts default to Times New Roman 12 pt.")

    refined: Optional[_PdfRead] = None
    if lay["has_text"]:
        from google.genai import types as gtypes  # local: only needed on the live path

        fields_list = ", ".join(sorted(fieldmap.KNOWN_FIELDS))
        sec_list = ", ".join(k for k, _ in SECTION_KEYS)
        pdf_part = gtypes.Part.from_bytes(data=data, mime_type="application/pdf") if ai_gateway.ai_live() else ""
        prompt: Any = [
            pdf_part,
            "This is a court document FORMAT (a sample or blank form) used by an Indian advocate. Read its structure only; do not copy any "
            "personal details.\n"
            f"1. document_type: one of affidavit, vakalatnama, legal_notice, plaint, written_statement, bail_application, petition_draft, other.\n"
            f"2. language: ISO code of the main language (en, hi, mr, te, ta ...).\n"
            f"3. sections: for each key in [{sec_list}] say whether the format has it.\n"
            f"4. fields: every blank or filled-in value a clerk would replace for a new case (names, court, case number, dates, address ...). "
            f"For each, `label` is its text in the document and `field` is the closest key from [{fields_list}], or an empty string if none fits.\n"
            "5. numbering_style: how paragraphs are numbered (for example '1.', '(1)', 'none').\n"
            "6. notes: up to 4 short notes about anything unusual in the layout.",
        ]
        prompt = [p for p in prompt if p != ""]
        # On-device models read text, not PDF files: give them the text read from the PDF, line by line.
        pdf_text = "\n".join(lines)[:12000]
        local_prompt = ["DOCUMENT TEXT (read from the PDF, one line per line):\n" + pdf_text, prompt[-1]]
        res = await ai_gateway.generate_json(
            "template",
            prompt=prompt if ai_gateway.ai_live() else "demo",
            local_prompt=local_prompt if ai_gateway.ai_live() else None,
            schema=_PdfRead,
            system="You read the structure of legal document formats. You never invent content.",
            mock=lambda: _mock_pdf_read(lines, provides, doc_type, placeholders),
            timeout_s=45,
        )
        if res.ok and res.data is not None:
            refined = res.data
        else:
            warnings.append("The layout was read, but the section map could not be refined automatically. Review it below.")

    sections = [{"key": k, "label": lbl, "present": bool(provides.get(k)) or k == "body"} for k, lbl in SECTION_KEYS]
    if refined is not None:
        present = {s.key: s.present for s in refined.sections if s.key in dict(SECTION_KEYS)}
        for s in sections:
            if s["key"] in present:
                s["present"] = bool(present[s["key"]])
        known = set(fieldmap.KNOWN_FIELDS)
        for f in refined.fields[:40]:
            key = f.field if f.field in known else None
            tok = f"[{f.label.strip()[:50]}]"
            if f.label.strip() and tok not in ph_counter and not any(p["label"].lower() == f.label.strip().lower() for p in placeholders):
                placeholders.append({"token": tok, "label": f.label.strip()[:50], "kind": "detected", "field": key, "count": 1})
        if refined.document_type in DOC_TYPE_LABEL:
            doc_type = doc_type or refined.document_type
        for n in refined.notes[:4]:
            if n.strip():
                warnings.append(n.strip()[:200])

    spec = {
        "version": SPEC_VERSION, "source_format": "pdf", "mode": "style", "page": page, "typography": typography,
        "header_text": "", "footer_text": "", "skeleton": skeleton, "placeholders": placeholders,
        "blanks": {"total": blanks_total, "matched": blanks_mapped}, "body_marker": None,
        "provides": {k: False for k in ("court_header", "cause_title", "title", "intro", "verification", "signature", "notice_head", "vakalatnama_body")},
        "sections": sections, "doc_type_guess": doc_type, "warnings": warnings,
        "detected_sections": {k: bool(v) for k, v in provides.items()},
    }
    spec["suggested_name"] = suggest_name(doc_type, page, typography)
    return spec


def _mock_pdf_read(lines: list[str], provides: dict, doc_type: Optional[str], placeholders: list[dict]) -> _PdfRead:
    """Deterministic stand-in for the model read (Demo Mode): the same heuristics the code already ran."""
    return _PdfRead(
        document_type=doc_type or "other",
        language="en",
        sections=[_PdfSection(key=k, present=bool(provides.get(k)) or k == "body") for k, _ in SECTION_KEYS],
        fields=[_PdfField(label=p["label"], field=p["field"] or "") for p in placeholders[:30]],
        numbering_style="1.",
        notes=[],
    )


# ─────────────────────────────── sample formats (built by code) ───────────────────────────────


def _new_doc(margins=(25.4, 25.4, 38.1, 25.4), size="A4", font="Times New Roman", pt=12.0, spacing=1.5):
    from docx import Document as DocxDocument
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt

    d = DocxDocument()
    s = d.sections[0]
    w, h = PAGE_SIZES_MM[size]
    s.page_width, s.page_height = Mm(w), Mm(h)
    s.top_margin, s.bottom_margin, s.left_margin, s.right_margin = Mm(margins[0]), Mm(margins[1]), Mm(margins[2]), Mm(margins[3])
    n = d.styles["Normal"]
    n.font.name = font
    n.font.size = Pt(pt)
    n.paragraph_format.line_spacing = spacing
    n.paragraph_format.space_after = Pt(6)
    rpr = n.element.get_or_add_rPr()
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rf.set(qn(a), font)
    return d, WD_ALIGN_PARAGRAPH, Pt


def _p(d, text, align=None, bold=False, underline=False, after=None, before=None, spacing=None, WD=None, Pt=None):
    p = d.add_paragraph()
    r = p.add_run(text)
    r.bold = bold
    r.underline = underline
    if align:
        p.alignment = align
    if after is not None:
        p.paragraph_format.space_after = Pt(after)
    if before is not None:
        p.paragraph_format.space_before = Pt(before)
    if spacing is not None:
        p.paragraph_format.line_spacing = spacing
    return p


def _footer_text(d, text, WD, Pt):
    f = d.sections[0].footer
    p = f.paragraphs[0]
    p.text = text
    p.alignment = WD.CENTER
    for r in p.runs:
        r.font.size = Pt(9)


def build_sample_docx(kind: str) -> bytes:
    """The three sample court formats. Distinct margins and fonts so tests can prove they survive."""
    if kind == "affidavit":
        d, WD, Pt = _new_doc(margins=(30.0, 25.0, 40.0, 25.0), pt=13.0, spacing=1.5)
        _p(d, "{{court_line}}", WD.CENTER, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "{{case_line}}", WD.CENTER, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "{{plaintiff}}  ... {{plaintiff_role}}", WD.LEFT, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "Versus", WD.CENTER, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "{{defendant}}  ... {{defendant_role}}", WD.LEFT, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "AFFIDAVIT OF {{deponent_name}}", WD.CENTER, bold=True, underline=True, before=10, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "I, {{deponent_name}}, aged about {{deponent_age}} years, Occupation: {{deponent_occupation}}, resident of {{deponent_address}}, "
              "the {{deponent_role}} in the above matter, do hereby solemnly affirm and state on oath as under:", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "{{BODY}}", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "VERIFICATION", WD.CENTER, bold=True, underline=True, before=10, WD=WD, Pt=Pt)
        _p(d, "Verified at {{place}} on this ____ day of ____________, {{year}} that the contents of the above affidavit are true and correct "
              "to my knowledge and belief, and nothing material has been concealed therefrom.", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "DEPONENT", WD.RIGHT, bold=True, before=24, WD=WD, Pt=Pt)
        _footer_text(d, "{{case_number}}  |  Affidavit of {{deponent_name}}", WD, Pt)
    elif kind == "legal_notice":
        d, WD, Pt = _new_doc(margins=(25.4, 25.4, 30.0, 25.0), font="Times New Roman", pt=12.0, spacing=1.5)
        _p(d, "{{advocate_name}}", WD.CENTER, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "Advocate", WD.CENTER, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "THROUGH REGISTERED A.D. / SPEED POST / E-MAIL", WD.LEFT, bold=True, before=10, WD=WD, Pt=Pt)
        _p(d, "Date: {{date}}", WD.RIGHT, WD=WD, Pt=Pt)
        _p(d, "To,", WD.LEFT, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "{{defendant}}", WD.LEFT, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "Subject: {{subject}}", WD.LEFT, bold=True, before=6, WD=WD, Pt=Pt)
        _p(d, "Sir / Madam,", WD.LEFT, WD=WD, Pt=Pt)
        _p(d, "Under instructions from and on behalf of my client, {{client_name}}, resident of {{client_address}}, I hereby serve upon you the following Legal Notice:", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "{{BODY}}", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "Yours faithfully,", WD.LEFT, before=10, WD=WD, Pt=Pt)
        _p(d, "{{advocate_name}}", WD.RIGHT, bold=True, before=20, WD=WD, Pt=Pt)
        _p(d, "Advocate", WD.RIGHT, WD=WD, Pt=Pt)
        _footer_text(d, "Legal notice  |  {{case_number}}", WD, Pt)
    elif kind == "vakalatnama":
        d, WD, Pt = _new_doc(margins=(25.4, 25.4, 38.1, 25.4), pt=12.0, spacing=1.5)
        _p(d, "{{court_line}}", WD.CENTER, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "{{case_line}}", WD.CENTER, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "{{plaintiff}}  ... {{plaintiff_role}}", WD.LEFT, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "Versus", WD.CENTER, bold=True, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "{{defendant}}  ... {{defendant_role}}", WD.LEFT, spacing=1.15, WD=WD, Pt=Pt)
        _p(d, "VAKALATNAMA", WD.CENTER, bold=True, underline=True, before=10, WD=WD, Pt=Pt)
        _p(d, "KNOW ALL PERSONS BY THESE PRESENTS that I/We, {{deponent_name}}, the {{deponent_role}} in the above matter, do hereby appoint and retain "
              "{{advocate_name}}, Advocate, to appear, act and plead for me/us in the above matter and in all proceedings arising from it, to sign, file and verify "
              "pleadings, applications, appeals and other documents, to produce and examine witnesses, to receive and give receipts for money, documents and "
              "process, and generally to do all lawful acts necessary for the conduct of the matter.", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "I/We agree to ratify and abide by all acts done by the Advocate in pursuance of this authority.", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "IN WITNESS WHEREOF I/We have set my/our hand to this Vakalatnama at {{place}} on this ____ day of ____________, {{year}}.", WD.JUSTIFY, WD=WD, Pt=Pt)
        _p(d, "{{deponent_name}}", WD.RIGHT, bold=True, before=24, WD=WD, Pt=Pt)
        _p(d, "ACCEPTED: {{advocate_name}}, Advocate", WD.LEFT, before=10, WD=WD, Pt=Pt)
        _footer_text(d, "{{case_number}}", WD, Pt)
    else:
        raise KeyError(kind)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


SAMPLES: dict[str, dict] = {
    "sample_affidavit": {
        "kind": "affidavit", "doc_type": "affidavit", "filename": "Sample_Affidavit_Format.docx",
        "name": "Sample - Affidavit (A4, 13 pt, 1.5 spacing)",
        "description": "A sample affidavit format with a court heading, cause title, deponent statement, verification and signature. Upload your own to replace it.",
    },
    "sample_legal_notice": {
        "kind": "legal_notice", "doc_type": "legal_notice", "filename": "Sample_Legal_Notice_Format.docx",
        "name": "Sample - Legal notice (A4, 12 pt, 1.5 spacing)",
        "description": "A sample advocate's legal notice on the client's instructions. Upload your own to replace it.",
    },
    "sample_vakalatnama": {
        "kind": "vakalatnama", "doc_type": "vakalatnama", "filename": "Sample_Vakalatnama_Format.docx",
        "name": "Sample - Vakalatnama (A4, 12 pt, 1.5 spacing)",
        "description": "A sample vakalatnama authorising the advocate to appear and act. Upload your own to replace it.",
    },
}
