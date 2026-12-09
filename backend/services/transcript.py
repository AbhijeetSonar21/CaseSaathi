"""
Transcript documents for recorded sessions: speaker turns, plain text, Word (.docx) and PDF.

  build_turns(segments)   merge consecutive segments of the same speaker into readable paragraphs
  render_txt / render_docx / render_pdf   clean documents with a header, speaker-labelled body and footer

Advocate corrections replace the spoken text in the document (the original is always kept in the record).
Off-the-record gaps appear as "— Off the record (mm:ss–mm:ss) —". Indic scripts are set in Noto fonts; the PDF
is produced from the Word file by LibreOffice (which embeds the fonts), so what you see in Word is what you print.
"""

from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from services.dates import format_ist, to_ist

FOOTER_LABEL = "AI-assisted transcript · Advocate to verify"
OFF_RECORD_MARK = "[OFF THE RECORD"


def mm_ss(seconds: float) -> str:
    total = max(0, int(seconds or 0))
    return f"{total // 60:02d}:{total % 60:02d}"


def is_off_record_marker(seg: Any) -> bool:
    return OFF_RECORD_MARK in (getattr(seg, "original_text", "") or "").upper()


def segment_text(seg: Any) -> str:
    """What the advocate sees: their correction, else the English rendering, else what was said."""
    return (getattr(seg, "edited_text", None) or getattr(seg, "translated_text", None) or getattr(seg, "original_text", "") or "").strip()


@dataclass
class Turn:
    speaker: str
    start: float
    end: float
    text: str
    original_text: str
    segment_ids: list[str] = field(default_factory=list)
    language: Optional[str] = None
    edited: bool = False

    def as_dict(self) -> dict:
        return {
            "speaker": self.speaker,
            "start": self.start,
            "end": self.end,
            "start_label": mm_ss(self.start),
            "text": self.text,
            "original_text": self.original_text,
            "segment_ids": self.segment_ids,
            "language": self.language,
            "edited": self.edited,
        }


@dataclass
class Gap:
    start: float
    end: float
    after_turn: int  # index of the turn before the gap (-1 = gap comes first)

    def as_dict(self) -> dict:
        return {
            "start": self.start,
            "end": self.end,
            "label": f"Off the record ({mm_ss(self.start)}–{mm_ss(self.end)})",
            "after_turn": self.after_turn,
        }


def build_turns(segments: list[Any]) -> tuple[list[Turn], list[Gap]]:
    """Merge consecutive same-speaker segments; off-the-record markers become gaps (never text)."""
    segs = sorted(segments, key=lambda s: s.segment_index)
    turns: list[Turn] = []
    gaps: list[Gap] = []
    pending_gap_start: Optional[float] = None
    pending_gap_marker_end: float = 0.0

    def close_gap(next_start: Optional[float]) -> None:
        nonlocal pending_gap_start
        if pending_gap_start is None:
            return
        end = next_start if next_start is not None and next_start > pending_gap_start else pending_gap_marker_end
        gaps.append(Gap(pending_gap_start, max(end, pending_gap_start), len(turns) - 1))
        pending_gap_start = None

    for seg in segs:
        if is_off_record_marker(seg):
            close_gap(seg.start_time)
            pending_gap_start = float(seg.start_time or 0.0)
            pending_gap_marker_end = float(seg.end_time or pending_gap_start)
            continue
        text = segment_text(seg)
        if not text or text.lower() == "(no speech detected)":
            continue
        had_gap = pending_gap_start is not None
        close_gap(seg.start_time)
        speaker = (seg.speaker or "Speaker").strip() or "Speaker"
        orig = (seg.original_text or "").strip()
        edited = bool(getattr(seg, "edited_text", None))
        if turns and turns[-1].speaker == speaker and not had_gap:
            t = turns[-1]
            t.text = f"{t.text} {text}".strip()
            t.original_text = f"{t.original_text} {orig}".strip()
            t.end = float(seg.end_time or t.end)
            t.segment_ids.append(seg.source_segment_id)
            t.edited = t.edited or edited
        else:
            turns.append(
                Turn(
                    speaker=speaker,
                    start=float(seg.start_time or 0.0),
                    end=float(seg.end_time or 0.0),
                    text=text,
                    original_text=orig,
                    segment_ids=[seg.source_segment_id],
                    language=(seg.language or None),
                    edited=edited,
                )
            )
    close_gap(None)
    return turns, gaps


def interleave(turns: list[Turn], gaps: list[Gap]) -> list[tuple[str, Any]]:
    """Ordered items ("turn", Turn) / ("gap", Gap) for rendering."""
    items: list[tuple[str, Any]] = []
    by_after: dict[int, list[Gap]] = {}
    for g in gaps:
        by_after.setdefault(g.after_turn, []).append(g)
    for g in by_after.get(-1, []):
        items.append(("gap", g))
    for i, t in enumerate(turns):
        items.append(("turn", t))
        for g in by_after.get(i, []):
            items.append(("gap", g))
    return items


MODE_LABELS = {
    "dictation": "Advocate dictation",
    "live_no_audio": "Live session (audio not kept)",
    "full_recording": "Full recording",
}


def safe_filename_part(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", value or "").strip("-") or "case"


def export_filename(case_number: str, started_at: Optional[datetime], ext: str) -> str:
    day = to_ist(started_at).strftime("%Y-%m-%d") if started_at else "session"
    return f"{safe_filename_part(case_number)}_consultation_{day}.{ext}"


@dataclass
class TranscriptDoc:
    case_number: str
    case_title: str
    started_at: Optional[datetime]
    mode: str
    duration_seconds: float
    participants: list[str]
    turns: list[Turn]
    gaps: list[Gap]
    language: str = "en"
    translated_to: Optional[str] = None

    def header_lines(self) -> list[tuple[str, str]]:
        when = format_ist(self.started_at, "%d %b %Y, %I:%M %p IST") if self.started_at else "—"
        lines = [
            ("Case", f"{self.case_number} · {self.case_title}"),
            ("Session", when),
            ("Mode", MODE_LABELS.get(self.mode, self.mode.replace("_", " ").title())),
            ("Duration", mm_ss(self.duration_seconds) if self.duration_seconds else "—"),
            ("Participants", ", ".join(self.participants) if self.participants else "—"),
        ]
        if self.translated_to:
            lines.append(("Translated to", self.translated_to))
        return lines


# ═══════════════════════════════════════════════════════
#  TXT
# ═══════════════════════════════════════════════════════

def render_txt(doc: TranscriptDoc) -> bytes:
    lines = ["CONSULTATION TRANSCRIPT", ""]
    for k, v in doc.header_lines():
        lines.append(f"{k}: {v}")
    lines += ["", "-" * 60, ""]
    for kind, item in interleave(doc.turns, doc.gaps):
        if kind == "gap":
            lines += [f"— Off the record ({mm_ss(item.start)}–{mm_ss(item.end)}) —", ""]
        else:
            lines += [f"[{mm_ss(item.start)}] {item.speaker}", item.text, ""]
    lines += ["-" * 60, FOOTER_LABEL, ""]
    return "\n".join(lines).encode("utf-8")


# ═══════════════════════════════════════════════════════
#  DOCX
# ═══════════════════════════════════════════════════════

_SCRIPT_FONTS = [
    ((0x0900, 0x097F), "Noto Sans Devanagari"),
    ((0x0980, 0x09FF), "Noto Sans Bengali"),
    ((0x0A00, 0x0A7F), "Noto Sans Gurmukhi"),
    ((0x0A80, 0x0AFF), "Noto Sans Gujarati"),
    ((0x0B00, 0x0B7F), "Noto Sans Oriya"),
    ((0x0B80, 0x0BFF), "Noto Sans Tamil"),
    ((0x0C00, 0x0C7F), "Noto Sans Telugu"),
    ((0x0C80, 0x0CFF), "Noto Sans Kannada"),
    ((0x0D00, 0x0D7F), "Noto Sans Malayalam"),
    ((0x0600, 0x06FF), "Noto Naskh Arabic"),
    ((0x0750, 0x077F), "Noto Naskh Arabic"),
    ((0xABC0, 0xABFF), "Noto Sans Meetei Mayek"),
    ((0x1C50, 0x1C7F), "Noto Sans Ol Chiki"),
]


def script_font(ch: str) -> str:
    cp = ord(ch)
    for (lo, hi), name in _SCRIPT_FONTS:
        if lo <= cp <= hi:
            return name
    return "Noto Sans"


def _runs_by_script(text: str) -> list[tuple[str, str]]:
    """Split text into (chunk, font) pieces; neutral characters stick to the surrounding script."""
    out: list[tuple[str, str]] = []
    cur_font: Optional[str] = None
    buf: list[str] = []
    for ch in text:
        f = script_font(ch)
        if f == "Noto Sans" and (ch.isspace() or not ch.isalpha()) and cur_font:
            f = cur_font  # spaces/punctuation keep the current script
        if cur_font is None:
            cur_font = f
        if f != cur_font:
            out.append(("".join(buf), cur_font))
            buf, cur_font = [], f
        buf.append(ch)
    if buf:
        out.append(("".join(buf), cur_font or "Noto Sans"))
    return out


def render_docx(doc: TranscriptDoc) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    document = Document()
    sec = document.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Cm(2.2))
    sec.top_margin, sec.bottom_margin = Cm(2.0), Cm(2.0)

    normal = document.styles["Normal"]
    normal.font.name = "Noto Sans"
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:cs"), "Noto Sans")

    def add_text(par, text: str, *, bold=False, size: Optional[float] = None, color: Optional[RGBColor] = None, italic=False):
        for chunk, font in _runs_by_script(text):
            run = par.add_run(chunk)
            run.bold = bold
            run.italic = italic
            run.font.name = "Noto Sans"
            rfonts = run._element.get_or_add_rPr().get_or_add_rFonts()
            rfonts.set(qn("w:cs"), font)
            rfonts.set(qn("w:eastAsia"), font)
            if size:
                run.font.size = Pt(size)
            if color is not None:
                run.font.color.rgb = color

    NAVY = RGBColor(0x0F, 0x17, 0x2A)
    SLATE = RGBColor(0x47, 0x55, 0x69)

    title = document.add_paragraph()
    add_text(title, "Consultation transcript", bold=True, size=16, color=NAVY)
    title.paragraph_format.space_after = Pt(6)

    for key, value in doc.header_lines():
        p = document.add_paragraph()
        p.paragraph_format.space_after = Pt(1)
        add_text(p, f"{key}: ", bold=True, size=10, color=SLATE)
        add_text(p, value, size=10)
    rule = document.add_paragraph()
    rule.paragraph_format.space_after = Pt(8)
    add_text(rule, "─" * 46, size=8, color=RGBColor(0xCB, 0xD5, 0xE1))

    for kind, item in interleave(doc.turns, doc.gaps):
        if kind == "gap":
            p = document.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(6)
            add_text(p, f"— Off the record ({mm_ss(item.start)}–{mm_ss(item.end)}) —", italic=True, size=10, color=SLATE)
            continue
        head = document.add_paragraph()
        head.paragraph_format.space_before = Pt(6)
        head.paragraph_format.space_after = Pt(1)
        head.paragraph_format.keep_with_next = True
        add_text(head, f"[{mm_ss(item.start)}] ", size=9, color=SLATE)
        add_text(head, item.speaker, bold=True, size=10.5, color=NAVY)
        body = document.add_paragraph()
        body.paragraph_format.space_after = Pt(4)
        body.paragraph_format.line_spacing = 1.25
        add_text(body, item.text)

    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_text(footer, FOOTER_LABEL, size=8.5, color=SLATE)

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


# ═══════════════════════════════════════════════════════
#  PDF (Word -> PDF through LibreOffice so the fonts are embedded)
# ═══════════════════════════════════════════════════════

class PdfUnavailable(RuntimeError):
    pass


def pdf_available() -> bool:
    return bool(shutil.which("soffice") or shutil.which("libreoffice"))


async def render_pdf(doc: TranscriptDoc, timeout: float = 90.0) -> bytes:
    binary = shutil.which("soffice") or shutil.which("libreoffice")
    if not binary:
        raise PdfUnavailable("PDF export is not available on this server right now.")
    docx_bytes = render_docx(doc)
    with tempfile.TemporaryDirectory(prefix="cs_tr_") as tmp:
        src = os.path.join(tmp, "transcript.docx")
        with open(src, "wb") as f:
            f.write(docx_bytes)
        profile = os.path.join(tmp, "lo_profile")
        proc = await asyncio.create_subprocess_exec(
            binary,
            f"-env:UserInstallation=file://{profile}",
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            tmp,
            src,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise PdfUnavailable("The PDF took too long to prepare. Try the Word version.")
        out = os.path.join(tmp, "transcript.pdf")
        if not os.path.exists(out):
            raise PdfUnavailable("The PDF could not be prepared. Try the Word version.")
        with open(out, "rb") as f:
            return f.read()
