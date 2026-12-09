"""
IR -> DOCX. The only place a document becomes a Word file; the PDF is produced by
converting THIS file (services.documents.pdf), so preview and export cannot disagree.

Three modes, chosen by `render()`:
  native  no template: page setup, fonts and spacing come from `doc.page`.
  style   a template without a body marker (or a PDF-derived spec): the template's own page
          setup, styles, header and footer are kept; its body is cleared and the IR blocks
          are rendered into it.
  fill    a Word template with placeholders and/or a body marker: filled IN PLACE. Placeholders
          are replaced run-aware (formatting survives), and the generated paragraphs are
          inserted at the body marker, cloning the marker paragraph's font, size, spacing and
          alignment. Blocks the template already provides (court heading, cause title,
          verification, signature) are skipped so nothing prints twice.

Indic text: every run is scanned; runs with Devanagari/Telugu/... get the Noto family for
that script as the complex-script font (w:cs) and complex-script size/bold flags, so no
glyph is dropped by Word or LibreOffice.
"""

from __future__ import annotations

import copy
import io
import re
from typing import Any, Iterable, Optional

from docx import Document as DocxDocument
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from . import fieldmap
from .fonts import LATIN_SERIF, font_for_text, is_rtl
from .ir import (
    DRAFT_FOOTER,
    PAGE_SIZES_MM,
    PLACEHOLDER_RE,
    Document,
    PageSpec,
    Run,
    block_text,
    runs_text,
)

HANG_MM = 12.7  # numbered paragraph hanging indent (0.5 in)
_ALIGN = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


class Style:
    """Typography the block renderers read; built from PageSpec or from a template paragraph."""

    def __init__(self, font: str, size: float, line: float, after: float, align: str):
        self.font = font
        self.size = size
        self.line = line
        self.after = after
        self.align = align

    @classmethod
    def from_page(cls, p: PageSpec) -> "Style":
        return cls(p.font_family, p.font_size_pt, p.line_spacing, p.paragraph_spacing_pt, p.align)


# ─────────────────────────────── low-level helpers ───────────────────────────────

_RPR_ORDER = ["w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike", "w:dstrike", "w:outline",
              "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden", "w:color", "w:spacing",
              "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText",
              "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath"]
_PPR_ORDER = ["w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl", "w:numPr",
              "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
              "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
              "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection",
              "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange"]
_TBLPR_ORDER = ["w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual", "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW",
                "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"]
_TCPR_ORDER = ["w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders", "w:shd", "w:noWrap", "w:tcMar",
               "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark"]


def _ordered_insert(parent, el, order: list[str]) -> None:
    """Insert `el` into `parent` at its schema position (Word is strict about child order)."""
    tag = el.tag
    names = [qn(n) for n in order]
    try:
        idx = names.index(tag)
    except ValueError:
        parent.append(el)
        return
    later = set(names[idx + 1:])
    for child in parent:
        if child.tag in later:
            child.addprevious(el)
            return
    parent.append(el)



def _set_rfonts(run, latin: str, cs: Optional[str]) -> None:
    rPr = run._r.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        _ordered_insert(rPr, rf, _RPR_ORDER)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        rf.set(qn(attr), latin)
    rf.set(qn("w:cs"), cs or latin)


def _style_run(run, st: Style, text: str, bold: bool, italic: bool, underline: bool, size: Optional[float] = None) -> None:
    size = size or st.size
    cs = font_for_text(text, serif=True)
    _set_rfonts(run, st.font or LATIN_SERIF, cs)
    run.font.size = Pt(size)
    rPr = run._r.get_or_add_rPr()
    szcs = rPr.find(qn("w:szCs"))
    if szcs is None:
        szcs = OxmlElement("w:szCs")
        _ordered_insert(rPr, szcs, _RPR_ORDER)
    szcs.set(qn("w:val"), str(int(round(size * 2))))
    if bold:
        run.bold = True
        _ordered_insert(rPr, OxmlElement("w:bCs"), _RPR_ORDER)
    if italic:
        run.italic = True
        _ordered_insert(rPr, OxmlElement("w:iCs"), _RPR_ORDER)
    if underline:
        run.underline = True
    if cs and is_rtl(text):
        _ordered_insert(rPr, OxmlElement("w:rtl"), _RPR_ORDER)


def _add_runs(p, runs: Iterable[Run], st: Style, *, bold: bool = False, italic: bool = False, underline: bool = False, size: Optional[float] = None, highlight_placeholders: bool = True) -> None:
    for r in runs:
        _add_text(p, r.text, st, bold=bold or bool(r.bold), italic=italic or bool(r.italic), underline=underline or bool(r.underline), size=size, highlight=highlight_placeholders)


def _add_text(p, text: str, st: Style, *, bold=False, italic=False, underline=False, size=None, highlight=True) -> None:
    if not text:
        return
    pos = 0
    pieces: list[tuple[str, bool]] = []
    if highlight:
        for m in PLACEHOLDER_RE.finditer(text):
            if m.start() > pos:
                pieces.append((text[pos:m.start()], False))
            pieces.append((m.group(0), True))
            pos = m.end()
    if pos < len(text):
        pieces.append((text[pos:], False))
    for chunk, is_ph in pieces:
        # keep line breaks inside a run
        parts = chunk.split("\n")
        for i, part in enumerate(parts):
            if i > 0:
                p.add_run().add_break(WD_BREAK.LINE)
            if not part:
                continue
            run = p.add_run(part)
            _style_run(run, st, part, bold, italic, underline, size)
            if is_ph:
                run.font.highlight_color = WD_COLOR_INDEX.YELLOW


def _fmt_para(p, st: Style, *, align: Optional[str] = None, line: Optional[float] = None, before: float = 0, after: Optional[float] = None,
              left_mm: float = 0, first_mm: float = 0, keep_next: bool = False, keep_lines: bool = False) -> None:
    pf = p.paragraph_format
    pf.line_spacing = line if line is not None else st.line
    pf.space_before = Pt(before)
    pf.space_after = Pt(st.after if after is None else after)
    a = align or st.align
    p.alignment = _ALIGN.get(a, WD_ALIGN_PARAGRAPH.JUSTIFY)
    if left_mm:
        pf.left_indent = Mm(left_mm)
    if first_mm:
        pf.first_line_indent = Mm(first_mm)
    pf.keep_with_next = keep_next
    pf.keep_together = keep_lines
    pf.widow_control = True


def _rtl_para(p, text: str) -> None:
    if is_rtl(text):
        pPr = p._p.get_or_add_pPr()
        _ordered_insert(pPr, OxmlElement("w:bidi"), _PPR_ORDER)
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _table_borders(tbl, on: bool) -> None:
    tblPr = tbl._tbl.tblPr
    old = tblPr.find(qn("w:tblBorders"))
    if old is not None:
        tblPr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single" if on else "nil")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "444444")
        borders.append(el)
    _ordered_insert(tblPr, borders, _TBLPR_ORDER)


def _cell_shade(cell, hex_fill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    _ordered_insert(tcPr, shd, _TCPR_ORDER)


def _set_col_widths(tbl, widths_mm: list[float]) -> None:
    tbl.autofit = False  # python-docx writes <w:tblLayout w:type="fixed"/> in schema order
    for row in tbl.rows:
        for i, w in enumerate(widths_mm):
            if i < len(row.cells):
                row.cells[i].width = Mm(w)
    grid = tbl._tbl.tblGrid
    for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
        if i < len(widths_mm):
            gc.set(qn("w:w"), str(int(widths_mm[i] / 25.4 * 1440)))


def _no_split_rows(tbl) -> None:
    for row in tbl.rows:
        trPr = row._tr.get_or_add_trPr()
        cs = OxmlElement("w:cantSplit")
        trPr.append(cs)


def _text_width_mm(page: PageSpec) -> float:
    w, _h = PAGE_SIZES_MM[page.size]
    return w - page.margins_mm.left_mm - page.margins_mm.right_mm


# ─────────────────────────────── block renderers ───────────────────────────────


class BlockRenderer:
    def __init__(self, docx_doc, st: Style, page: PageSpec, text_width_mm: float, lang: str):
        self.d = docx_doc
        self.st = st
        self.page = page
        self.w = text_width_mm
        self.lang = lang

    # -- helpers --
    def para(self) -> Any:
        return self.d.add_paragraph()

    def render(self, blocks: list[Any], skip_kinds: Iterable[str] = ()) -> None:
        skip = set(skip_kinds)
        for b in blocks:
            if getattr(b, "kind", None) in skip or b.type in skip:
                continue
            getattr(self, f"b_{b.type}")(b)

    # -- court header / cause title --
    def b_court_header(self, b) -> None:
        for i, line in enumerate(b.lines):
            p = self.para()
            _fmt_para(p, self.st, align="center", line=1.15, before=0, after=4, keep_next=True)
            _add_text(p, line, self.st, bold=True)
        if b.subtitle:
            p = self.para()
            _fmt_para(p, self.st, align="center", line=1.15, after=4, keep_next=True)
            _add_text(p, b.subtitle, self.st, bold=True)

    def b_cause_title(self, b) -> None:
        if b.case_line:
            p = self.para()
            _fmt_para(p, self.st, align="center", line=1.15, before=8, after=8, keep_next=True)
            _add_text(p, b.case_line, self.st, bold=True)

        def party_table(parties) -> None:
            n = len(parties)
            tbl = self.d.add_table(rows=n, cols=2)
            _table_borders(tbl, False)
            left_w = self.w * 0.74
            _set_col_widths(tbl, [left_w, self.w - left_w])
            for i, pt in enumerate(parties):
                lc, rc = tbl.rows[i].cells
                lp = lc.paragraphs[0]
                _fmt_para(lp, self.st, align="left", line=1.15, after=2, keep_lines=True)
                prefix = f"{i + 1}.  " if n > 1 else ""
                _add_text(lp, f"{prefix}{pt.name}", self.st, bold=True)
                if pt.detail:
                    _add_text(lp, f", {pt.detail}", self.st)
                rp = rc.paragraphs[0]
                _fmt_para(rp, self.st, align="right", line=1.15, after=2)
                _add_text(rp, f"... {pt.role}" if pt.role else "", self.st, bold=True)
            _no_split_rows(tbl)

        party_table(b.left)
        p = self.para()
        _fmt_para(p, self.st, align="center", line=1.15, before=4, after=4, keep_next=True)
        _add_text(p, b.versus, self.st, bold=True)
        party_table(b.right)
        if b.matter_line:
            p = self.para()
            _fmt_para(p, self.st, align="left", line=1.15, before=6, after=6)
            _add_text(p, b.matter_line, self.st, italic=True)
        sp = self.para()
        _fmt_para(sp, self.st, align="left", line=1.0, after=4)

    # -- text blocks --
    def b_heading(self, b) -> None:
        p = self.para()
        size = self.st.size + (1 if b.level == 1 else 0)
        _fmt_para(p, self.st, align=b.align, line=1.15, before=8 if b.level == 1 else 6, after=8, keep_next=True)
        _add_runs(p, b.runs, self.st, bold=True, underline=b.underline, size=size)
        _rtl_para(p, runs_text(b.runs))

    def b_numbered_para(self, b) -> None:
        p = self.para()
        _fmt_para(p, self.st, left_mm=HANG_MM, first_mm=-HANG_MM)
        # tab stop at the hanging position so the number and text line up
        p.paragraph_format.tab_stops.add_tab_stop(Mm(HANG_MM))
        _add_text(p, f"{b.number}.\t", self.st, highlight=False)
        _add_runs(p, b.runs, self.st)
        _rtl_para(p, runs_text(b.runs))

    def b_para(self, b) -> None:
        p = self.para()
        align = b.align or self.st.align
        first = HANG_MM if (b.indent or (getattr(b, "kind", None) in ("intro", "vakalatnama_body", "vakalatnama_ratify", "vakalatnama_witness") and align in ("justify", "left"))) else 0
        left = 0
        if b.style == "quote":
            left, first = 12.7, 0
        _fmt_para(p, self.st, align=align, left_mm=left, first_mm=first)
        _add_runs(p, b.runs, self.st, italic=(b.style in ("quote", "note")))
        _rtl_para(p, runs_text(b.runs))

    def b_prayer_list(self, b) -> None:
        if b.heading:
            p = self.para()
            _fmt_para(p, self.st, align="center", line=1.15, before=10, after=6, keep_next=True)
            _add_text(p, b.heading, self.st, bold=True, underline=True)
        if b.intro:
            p = self.para()
            _fmt_para(p, self.st, first_mm=HANG_MM, keep_next=True)
            _add_text(p, b.intro, self.st)
        for it in b.items:
            p = self.para()
            _fmt_para(p, self.st, left_mm=HANG_MM * 2, first_mm=-HANG_MM)
            p.paragraph_format.tab_stops.add_tab_stop(Mm(HANG_MM * 2))
            _add_text(p, f"{it.label}\t", self.st, highlight=False)
            _add_runs(p, it.runs, self.st)

    def b_verification(self, b) -> None:
        p = self.para()
        _fmt_para(p, self.st, align="center", line=1.15, before=12, after=6, keep_next=True)
        _add_text(p, b.heading, self.st, bold=True, underline=True)
        p = self.para()
        _fmt_para(p, self.st, first_mm=HANG_MM, keep_lines=True, keep_next=True)  # never strand the signature alone on a page
        _add_runs(p, b.runs, self.st)
        _rtl_para(p, runs_text(b.runs))

    def b_signature(self, b) -> None:
        tbl = self.d.add_table(rows=1, cols=2)
        _table_borders(tbl, False)
        _set_col_widths(tbl, [self.w * 0.5, self.w * 0.5])
        left, right = tbl.rows[0].cells
        lp = left.paragraphs[0]
        _fmt_para(lp, self.st, align="left", line=1.15, before=18, after=2)
        _add_text(lp, f"{self._label('place')}: {b.place if b.place else '____________'}", self.st)
        lp2 = left.add_paragraph()
        _fmt_para(lp2, self.st, align="left", line=1.15, after=2)
        _add_text(lp2, f"{self._label('date')}: {b.date if b.date else '____________'}", self.st)
        first = True
        for s in b.signatories:
            p = right.paragraphs[0] if first else right.add_paragraph()
            first = False
            _fmt_para(p, self.st, align="right", line=1.15, before=26, after=0, keep_next=True)
            _add_text(p, "______________________", self.st)
            for text, bold in ((s.label, True), (s.name, False), (s.detail, False)):
                if text:
                    q = right.add_paragraph()
                    _fmt_para(q, self.st, align="right", line=1.15, after=0)
                    _add_text(q, text, self.st, bold=bold)
        _no_split_rows(tbl)
        for i, line in enumerate(b.attestation):
            p = self.para()
            last = i == len(b.attestation) - 1 and len(b.attestation) > 1
            _fmt_para(p, self.st, align="right" if last else "left", line=1.15, before=14 if i == 0 else 6, after=2, keep_lines=True)
            _add_text(p, line, self.st, italic=not last, bold=last)

    def _label(self, key: str) -> str:
        from . import labels as lb

        return lb.L(self.lang, key)

    def b_annexure_list(self, b) -> None:
        p = self.para()
        _fmt_para(p, self.st, align="center", line=1.15, before=14, after=6, keep_next=True)
        _add_text(p, b.heading, self.st, bold=True, underline=True)
        tbl = self.d.add_table(rows=len(b.items), cols=2)
        _table_borders(tbl, True)
        _set_col_widths(tbl, [self.w * 0.28, self.w * 0.72])
        for i, it in enumerate(b.items):
            c1, c2 = tbl.rows[i].cells
            p1 = c1.paragraphs[0]
            _fmt_para(p1, self.st, align="left", line=1.15, after=2)
            _add_text(p1, it.label, self.st, bold=True)
            p2 = c2.paragraphs[0]
            _fmt_para(p2, self.st, align="left", line=1.15, after=2)
            _add_runs(p2, it.runs, self.st)
        _no_split_rows(tbl)
        sp = self.para()
        _fmt_para(sp, self.st, line=1.0, after=2)

    def b_table(self, b) -> None:
        if not b.rows:
            return
        ncols = max(len(r) for r in b.rows)
        tbl = self.d.add_table(rows=len(b.rows), cols=ncols)
        _table_borders(tbl, b.borders)
        pct = b.col_widths_pct if len(b.col_widths_pct) == ncols else [100 / ncols] * ncols
        _set_col_widths(tbl, [self.w * x / sum(pct) for x in pct])
        for ri, row in enumerate(b.rows):
            for ci in range(ncols):
                cell = tbl.rows[ri].cells[ci]
                p = cell.paragraphs[0]
                _fmt_para(p, self.st, align="left", line=1.15, after=2)
                if ci < len(row):
                    c = row[ci]
                    _add_runs(p, c.runs, self.st, bold=(ri < b.header_rows) or c.bold)
                if ri < b.header_rows:
                    _cell_shade(cell, "E2E8F0")
        if b.header_rows:
            trPr = tbl.rows[0]._tr.get_or_add_trPr()
            h = OxmlElement("w:tblHeader")
            trPr.append(h)
        _no_split_rows(tbl)
        sp = self.para()
        _fmt_para(sp, self.st, line=1.0, after=2)

    def b_page_break(self, b) -> None:
        p = self.para()
        p.add_run().add_break(WD_BREAK.PAGE)


# ─────────────────────────────── page setup / footer ───────────────────────────────


def _setup_section(section, page: PageSpec) -> None:
    w, h = PAGE_SIZES_MM[page.size]
    section.orientation = WD_ORIENT.PORTRAIT
    section.page_width = Mm(w)
    section.page_height = Mm(h)
    section.top_margin = Mm(page.margins_mm.top_mm)
    section.bottom_margin = Mm(page.margins_mm.bottom_mm)
    section.left_margin = Mm(page.margins_mm.left_mm)
    section.right_margin = Mm(page.margins_mm.right_mm)
    section.header_distance = Mm(12.5)
    section.footer_distance = Mm(12.5)


def _field(par, instr: str, st: Style, size: float) -> None:
    run = par.add_run()
    _style_run(run, st, "0", False, False, False, size)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_begin)
    run2 = par.add_run()
    _style_run(run2, st, "0", False, False, False, size)
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = instr
    run2._r.append(it)
    run3 = par.add_run()
    _style_run(run3, st, "0", False, False, False, size)
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    run3._r.append(sep)
    run4 = par.add_run("1")
    _style_run(run4, st, "1", False, False, False, size)
    run5 = par.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run5._r.append(end)


def _footer(section, st: Style, page: PageSpec, draft: bool, lang: str, *, replace: bool) -> None:
    ft = section.footer
    ft.is_linked_to_previous = False
    paras = ft.paragraphs
    if replace:
        for p in list(paras)[1:]:
            p._p.getparent().remove(p._p)
        p0 = ft.paragraphs[0]
        for r in list(p0.runs):
            r._r.getparent().remove(r._r)
    else:
        p0 = ft.add_paragraph()
    if page.page_numbers:
        _fmt_para(p0, st, align="center", line=1.0, after=0)
        _add_text(p0, "Page ", st, size=9, highlight=False)
        _field(p0, "PAGE", st, 9)
        _add_text(p0, " of ", st, size=9, highlight=False)
        _field(p0, "NUMPAGES", st, 9)
    if draft:
        q = ft.add_paragraph()
        _fmt_para(q, st, align="center", line=1.0, before=2, after=0)
        _add_text(q, DRAFT_FOOTER, st, size=8, highlight=False)
        for r in q.runs:
            r.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)


def _core_props(d, doc: Document) -> None:
    cp = d.core_properties
    cp.title = doc.title[:200]
    cp.author = "CaseSaathi"
    cp.comments = ""


# ─────────────────────────────── native / style rendering ───────────────────────────────


def _base_style(d, st: Style) -> None:
    normal = d.styles["Normal"]
    normal.font.name = st.font
    normal.font.size = Pt(st.size)
    rPr = normal.element.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        _ordered_insert(rPr, rf, _RPR_ORDER)
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        rf.set(qn(a), st.font)


def _clear_body(d) -> None:
    body = d.element.body
    for el in list(body):
        if el.tag != qn("w:sectPr"):
            body.remove(el)


def render_native(doc: Document, *, draft: bool) -> bytes:
    d = DocxDocument()
    _clear_body(d)
    st = Style.from_page(doc.page)
    _base_style(d, st)
    _setup_section(d.sections[0], doc.page)
    _footer(d.sections[0], st, doc.page, draft, doc.language, replace=True)
    BlockRenderer(d, st, doc.page, _text_width_mm(doc.page), doc.language).render(doc.blocks)
    _core_props(d, doc)
    return _save(d)


def _save(d) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def render_style_mode(doc: Document, template_bytes: bytes, spec: dict, *, draft: bool) -> bytes:
    """Keep the template's page setup, styles, header and footer; render the IR into it."""
    d = DocxDocument(io.BytesIO(template_bytes))
    _clear_body(d)
    sec = d.sections[0]
    st = _style_from_spec(spec, doc.page)
    page = doc.page.model_copy(deep=True)
    _footer_draft_only(sec, st, draft)
    w = (sec.page_width.mm if sec.page_width else PAGE_SIZES_MM[page.size][0]) - (sec.left_margin.mm if sec.left_margin else 25) - (sec.right_margin.mm if sec.right_margin else 25)
    BlockRenderer(d, st, page, w, doc.language).render(doc.blocks)
    _core_props(d, doc)
    return _save(d)


def _style_from_spec(spec: dict, page: PageSpec) -> Style:
    ty = (spec or {}).get("typography") or {}
    return Style(
        ty.get("font_family") or page.font_family,
        float(ty.get("font_size_pt") or page.font_size_pt),
        float(ty.get("line_spacing") or page.line_spacing),
        float(ty.get("space_after_pt") if ty.get("space_after_pt") is not None else page.paragraph_spacing_pt),
        ty.get("align") or page.align,
    )


def _footer_draft_only(section, st: Style, draft: bool) -> None:
    if not draft:
        return
    ft = section.footer
    q = ft.add_paragraph()
    _fmt_para(q, st, align="center", line=1.0, before=2, after=0)
    _add_text(q, DRAFT_FOOTER, st, size=8, highlight=False)
    for r in q.runs:
        r.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)


# ─────────────────────────────── template fill ───────────────────────────────


def _iter_paragraphs(d) -> Iterable[Any]:
    """Every paragraph in the body, tables, headers and footers."""
    yield from d.paragraphs
    for t in d.tables:
        yield from _table_paragraphs(t)
    for s in d.sections:
        for part in (s.header, s.footer, s.first_page_header, s.first_page_footer, s.even_page_header, s.even_page_footer):
            try:
                yield from part.paragraphs
                for t in part.tables:
                    yield from _table_paragraphs(t)
            except Exception:
                continue


def _table_paragraphs(t) -> Iterable[Any]:
    for row in t.rows:
        for cell in row.cells:
            yield from cell.paragraphs
            for nt in cell.tables:
                yield from _table_paragraphs(nt)


def _split_run(p, run, offset: int) -> None:
    """Split `run` at character `offset` into two runs with identical formatting."""
    from docx.text.run import Run

    new_r = copy.deepcopy(run._r)
    run._r.addnext(new_r)
    right = Run(new_r, p)
    t = run.text
    run.text = t[:offset]
    right.text = t[offset:]


def _split_at(p, pos: int) -> None:
    acc = 0
    for r in p.runs:
        n = len(r.text)
        if acc < pos < acc + n:
            _split_run(p, r, pos - acc)
            return
        acc += n


def _replace_span(p, start: int, end: int, new_text: str, *, highlight: bool = False) -> None:
    """Replace characters [start, end) of the paragraph text. Runs are split at the span edges so
    only the placeholder changes: the surrounding text keeps its formatting and a highlight
    (for a still-unknown value) covers just the replacement."""
    _split_at(p, start)
    _split_at(p, end)
    acc = 0
    first = True
    for r in list(p.runs):
        n = len(r.text)
        r_start, r_end = acc, acc + n
        acc = r_end
        if n == 0 or r_end <= start or r_start >= end:
            continue
        if first:
            r.text = new_text
            if highlight:
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW
            first = False
        else:
            r.text = ""


def _fill_paragraph(p, values: dict[str, str], token_map: dict[str, Optional[str]]) -> int:
    """Replace placeholders in one paragraph. Returns the number of replacements made."""
    n = 0
    # Replace from the end so earlier offsets stay valid.
    text = p.text
    toks = fieldmap.find_tokens(text)
    for t in reversed(toks):
        if t.kind != "blank" and fieldmap.is_body_marker(t.label):
            continue
        field = t.field if t.kind == "blank" else (token_map[t.token] if t.token in token_map else t.field)
        val = values.get(field or "") if field else None
        if t.kind == "blank":
            # only fill blanks whose value is known; a placeholder value stays a blank for ink
            if not val or PLACEHOLDER_RE.search(val):
                continue
            _replace_span(p, t.start, t.end, val)
            n += 1
        else:
            if val is None:
                # unmapped / unknown: leave a visible, highlighted placeholder
                _replace_span(p, t.start, t.end, f"[{t.label}]", highlight=True)
            else:
                _replace_span(p, t.start, t.end, val, highlight=bool(PLACEHOLDER_RE.search(val)))
            n += 1
    return n


def _marker_style(marker_p, spec: dict, page: PageSpec) -> Style:
    """Typography for generated paragraphs: the marker paragraph's own formatting first."""
    base = _style_from_spec(spec, page)
    r = next((r for r in marker_p.runs if r.text.strip()), None) or (marker_p.runs[0] if marker_p.runs else None)
    if r is not None:
        if r.font.name:
            base.font = r.font.name
        if r.font.size:
            base.size = r.font.size.pt
    pf = marker_p.paragraph_format
    if pf.line_spacing and isinstance(pf.line_spacing, float):
        base.line = pf.line_spacing
    if pf.space_after is not None:
        base.after = pf.space_after.pt
    return base


def render_fill(doc: Document, template_bytes: bytes, spec: dict, *, draft: bool) -> bytes:
    d = DocxDocument(io.BytesIO(template_bytes))
    values: dict[str, str] = dict(doc.fields)
    values.setdefault("doc_title", doc.title)
    token_map: dict[str, Optional[str]] = {}
    for ph in (spec or {}).get("placeholders", []):
        token_map[ph["token"]] = ph.get("field")

    # 1. find the body marker paragraph before replacing anything
    marker = None
    for p in d.paragraphs:
        if fieldmap.body_marker_in(p.text):
            marker = p
            break

    # 2. placeholders everywhere
    for p in list(_iter_paragraphs(d)):
        if p is marker:
            continue
        _fill_paragraph(p, values, token_map)

    from .templates import provides_to_skip_kinds

    skip = provides_to_skip_kinds((spec or {}).get("provides") or {})

    page = doc.page
    sec = d.sections[0]
    w = (sec.page_width.mm if sec.page_width else 210) - (sec.left_margin.mm if sec.left_margin else 25) - (sec.right_margin.mm if sec.right_margin else 25)

    # 3. render the IR blocks into a scratch run at the end of the body, then move them
    anchor = marker
    if anchor is None:
        anchor = _fallback_anchor(d, spec)
    st = _marker_style(anchor, spec, page) if anchor is not None else _style_from_spec(spec, page)
    body = d.element.body
    # Blocks from the verification / signature onward belong AFTER the template's own closing
    # section when the template provides it (annexure list); everything before goes at the marker.
    tail_start = len(doc.blocks)
    if skip & {"verification", "signature"}:
        tail_start = next((i for i, b in enumerate(doc.blocks) if b.type in ("verification", "signature")), len(doc.blocks))
    renderer = BlockRenderer(d, st, page, w, doc.language)
    before = list(body)
    renderer.render(doc.blocks[:tail_start], skip_kinds=skip)
    new_elems = [el for el in body if el not in before and el.tag != qn("w:sectPr")]
    if anchor is not None:
        for el in new_elems:
            anchor._p.addprevious(el)
        if marker is not None:
            marker._p.getparent().remove(marker._p)
    # else: left at the end (before sectPr), where python-docx appended them
    if tail_start < len(doc.blocks):
        renderer.render(doc.blocks[tail_start:], skip_kinds=skip)  # appended at the end of the body

    if draft:
        for i, s in enumerate(d.sections):
            if i == 0 or not s.footer.is_linked_to_previous:
                _footer_draft_only(s, st, True)
    _core_props(d, doc)
    return _save(d)


def _fallback_anchor(d, spec: dict):
    """No marker: insert before the VERIFICATION / signature paragraph when the template has one."""
    for p in d.paragraphs:
        t = p.text.strip().lower()
        if t.startswith(("verification", "verified at", "deponent", "sd/-", "advocate for")):
            return p
    return None


# ─────────────────────────────── public API ───────────────────────────────


def render(doc: Document, *, draft: bool, template_bytes: Optional[bytes] = None, spec: Optional[dict] = None, is_pdf_template: bool = False) -> bytes:
    """DOCX bytes for `doc`. `draft` adds the draft footer."""
    if template_bytes and not is_pdf_template:
        mode = (spec or {}).get("mode") or "style"
        if mode == "fill":
            return render_fill(doc, template_bytes, spec or {}, draft=draft)
        return render_style_mode(doc, template_bytes, spec or {}, draft=draft)
    return render_native(doc, draft=draft)


def render_plain_text(doc: Document, *, draft: bool) -> str:
    from .ir import document_text

    head = f"{doc.title}\n"
    if draft:
        head += f"[{DRAFT_FOOTER}]\n"
    return head + "=" * 64 + "\n\n" + document_text(doc) + "\n"
