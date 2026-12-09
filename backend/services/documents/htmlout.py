"""
HTML rendering of the IR for the "html" and legacy "doc" exports (a web page Word can open).
The DOCX/PDF exports are the court-formatted ones; this is the lightweight, selectable-text
version. Same IR, no other source.
"""

from __future__ import annotations

import html
from typing import Any

from .ir import DRAFT_FOOTER, PAGE_SIZES_MM, Document, runs_text


def _e(s: Any) -> str:
    return html.escape(str(s or ""))


def _runs(runs) -> str:
    out = []
    for r in runs:
        t = _e(r.text).replace("\n", "<br/>")
        if r.bold:
            t = f"<b>{t}</b>"
        if r.italic:
            t = f"<i>{t}</i>"
        if r.underline:
            t = f"<u>{t}</u>"
        out.append(t)
    return "".join(out)


def _party(p) -> str:
    extra = f"<br/><span class='d'>{_e(p.detail)}</span>" if p.detail else ""
    return f"<b>{_e(p.name)}</b>{extra}"


def _block(b: Any) -> str:
    t = b.type
    if t == "court_header":
        lines = "".join(f"<div>{_e(x)}</div>" for x in b.lines)
        sub = f"<div class='sub'>{_e(b.subtitle)}</div>" if b.subtitle else ""
        return f"<div class='court'>{lines}{sub}</div>"
    if t == "cause_title":
        left = "".join(f"<p>{_party(p)}<br/><span class='r'>… {_e(p.role)}</span></p>" for p in b.left)
        right = "".join(f"<p>{_party(p)}<br/><span class='r'>… {_e(p.role)}</span></p>" for p in b.right)
        matter = f"<p class='c'>{_e(b.matter_line)}</p>" if b.matter_line else ""
        return (
            f"<p class='c'><b>{_e(b.case_line)}</b></p>"
            f"<table class='cause'><tr><td>{left}</td><td class='vs'>{_e(b.versus)}</td><td>{right}</td></tr></table>{matter}"
        )
    if t == "heading":
        style = "text-align:center;" if b.align == "center" else ""
        u = "text-decoration:underline;" if b.underline else ""
        return f"<h{b.level + 1} style='{style}{u}'>{_runs(b.runs)}</h{b.level + 1}>"
    if t == "numbered_para":
        return f"<p class='np'><span class='n'>{b.number}.</span> {_runs(b.runs)}</p>"
    if t == "para":
        al = f" style='text-align:{b.align}'" if b.align else ""
        cls = {"quote": "quote", "note": "note"}.get(b.style, "")
        return f"<p class='{cls}'{al}>{_runs(b.runs)}</p>"
    if t == "prayer_list":
        head = f"<h3 style='text-align:center'>{_e(b.heading)}</h3>" if b.heading else ""
        intro = f"<p>{_e(b.intro)}</p>" if b.intro else ""
        items = "".join(f"<p class='pr'><span class='n'>{_e(i.label)}</span> {_runs(i.runs)}</p>" for i in b.items)
        return head + intro + items
    if t == "verification":
        where = ""
        if b.place or b.date:
            where = f"<p>Place: {_e(b.place) or '________'} &nbsp;&nbsp; Date: {_e(b.date) or '________'}</p>"
        return f"<h3 style='text-align:center'>{_e(b.heading)}</h3><p>{_runs(b.runs)}</p>{where}"
    if t == "signature":
        where = ""
        if b.place or b.date:
            where = f"<p>Place: {_e(b.place) or '________'}<br/>Date: {_e(b.date) or '________'}</p>"
        sig = "".join(
            f"<p class='sig'><b>{_e(s.label)}</b><br/>{_e(s.name)}<br/><span class='d'>{_e(s.detail)}</span></p>" for s in b.signatories
        )
        att = "".join(f"<p class='note'>{_e(x)}</p>" for x in b.attestation)
        return where + sig + att
    if t == "annexure_list":
        rows = "".join(f"<tr><td>{_e(i.label)}</td><td>{_runs(i.runs)}</td></tr>" for i in b.items)
        return f"<h3 style='text-align:center'>{_e(b.heading)}</h3><table class='grid'>{rows}</table>"
    if t == "table":
        rows = []
        for ri, row in enumerate(b.rows):
            tag = "th" if ri < b.header_rows else "td"
            rows.append("<tr>" + "".join(f"<{tag}>{_runs(c.runs)}</{tag}>" for c in row) + "</tr>")
        return "<table class='grid'>" + "".join(rows) + "</table>"
    if t == "page_break":
        return "<div style='page-break-after:always'></div>"
    return ""


def render_html(doc: Document, *, draft: bool) -> str:
    w, h = PAGE_SIZES_MM.get(doc.page.size, PAGE_SIZES_MM["A4"])
    m = doc.page.margins_mm
    body = "\n".join(_block(b) for b in doc.blocks)
    foot = f"<p class='foot'>{_e(DRAFT_FOOTER)}</p>" if draft else ""
    return f"""<!DOCTYPE html>
<html xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w="urn:schemas-microsoft-com:office:word" xmlns="http://www.w3.org/TR/REC-html40" lang="{_e(doc.language)}">
<head>
<meta charset="utf-8" />
<title>{_e(doc.title)}</title>
<style>
  @page {{ size: {w}mm {h}mm; margin: {m.top_mm}mm {m.right_mm}mm {m.bottom_mm}mm {m.left_mm}mm; }}
  body {{ font-family: '{_e(doc.page.font_family)}', 'Liberation Serif', 'Noto Serif Devanagari', 'Noto Serif Telugu', serif; font-size: {doc.page.font_size_pt}pt; line-height: {doc.page.line_spacing}; color: #111; }}
  p {{ margin: 0 0 {doc.page.paragraph_spacing_pt}pt; text-align: {doc.page.align}; }}
  .court {{ text-align: center; font-weight: bold; text-transform: uppercase; margin-bottom: 12pt; }}
  .court .sub {{ font-weight: normal; text-transform: none; }}
  .c {{ text-align: center; }}
  .cause {{ width: 100%; border-collapse: collapse; margin-bottom: 12pt; }}
  .cause td {{ vertical-align: top; width: 45%; }}
  .cause td.vs {{ width: 10%; text-align: center; vertical-align: middle; }}
  .r {{ font-style: italic; }}
  .d {{ font-weight: normal; }}
  .np {{ padding-left: 12.7mm; text-indent: -12.7mm; }}
  .np .n, .pr .n {{ display: inline-block; width: 12.7mm; text-indent: 0; }}
  .pr {{ padding-left: 25.4mm; text-indent: -12.7mm; }}
  .quote {{ margin-left: 12.7mm; font-style: italic; }}
  .note {{ font-size: 0.9em; }}
  .sig {{ text-align: right; margin-top: 30pt; }}
  .grid {{ width: 100%; border-collapse: collapse; }}
  .grid td, .grid th {{ border: 0.5pt solid #444; padding: 3pt 5pt; vertical-align: top; text-align: left; }}
  .foot {{ margin-top: 24pt; color: #666; font-size: 9pt; text-align: center; }}
  h2, h3, h4 {{ margin: 12pt 0 6pt; }}
</style>
</head>
<body>
{body}
{foot}
</body>
</html>
"""
