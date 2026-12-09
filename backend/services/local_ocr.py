"""
Reading scanned pages and photos on this computer (Tesseract OCR with Indian-language data).

Used when no cloud reader is configured or it fails (AI_MODE=local, quota, outage). Tesseract never invents text:
an unreadable page yields little or nothing, which the upload flow already labels as unreadable.

Script first, then language: Tesseract's orientation-and-script detection (OSD) names the page's script, and the
page is read with that script's languages plus English (legal papers mix English terms into Indian-language text).
Reading every page with every language at once would be slower and less accurate.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import tempfile
from typing import Optional

logger = logging.getLogger("casesaathi.ocr")

# OSD script name -> Tesseract languages (installed in the backend image).
SCRIPT_LANGS: dict[str, str] = {
    "Devanagari": "hin+mar+eng",
    "Telugu": "tel+eng",
    "Tamil": "tam+eng",
    "Kannada": "kan+eng",
    "Malayalam": "mal+eng",
    "Bengali": "ben+eng",
    "Gujarati": "guj+eng",
    "Gurmukhi": "pan+eng",
    "Oriya": "ori+eng",
    "Arabic": "urd+eng",
    "Latin": "eng",
}
# Case language (registry code) -> languages. Used when script detection is inconclusive, and when the page's script is
# the case language's own script (so a Nepali or Sanskrit page is read with that language's data, not Hindi's).
# Konkani, Maithili, Dogri and Bodo have no Tesseract data of their own: the nearest Devanagari languages read them.
# Kashmiri is read with Urdu's data, Manipuri in Bengali script with Bengali's; Ol Chiki (Santali) and Meitei Mayek
# have no Tesseract data, so such pages need the cloud reader.
LANG_HINTS: dict[str, str] = {
    "hi": "hin+eng", "mr": "mar+hin+eng", "te": "tel+eng", "ta": "tam+eng", "kn": "kan+eng", "ml": "mal+eng",
    "bn": "ben+eng", "gu": "guj+eng", "pa": "pan+eng", "od": "ori+eng", "or": "ori+eng", "ur": "urd+eng", "en": "eng",
    "as": "asm+ben+eng", "ne": "nep+hin+eng", "sa": "san+hin+eng", "kok": "mar+hin+eng", "mai": "hin+nep+eng",
    "doi": "hin+eng", "brx": "hin+eng", "sd": "snd+urd+eng", "ks": "urd+eng", "mni": "ben+eng",
}
# Which OSD script each case language is written in (for the rule above).
_HINT_SCRIPT: dict[str, str] = {
    **{c: "Devanagari" for c in ("hi", "mr", "ne", "sa", "kok", "mai", "doi", "brx")},
    "as": "Bengali", "bn": "Bengali", "mni": "Bengali", "ur": "Arabic", "sd": "Arabic", "ks": "Arabic",
}
MAX_PAGES = 20
PAGE_TIMEOUT_S = 60.0
_SCRIPT_LINE = re.compile(r"^Script:\s*(\w+)", re.M)
_SCRIPT_CONF = re.compile(r"^Script confidence:\s*([\d.]+)", re.M)


def available() -> bool:
    return shutil.which("tesseract") is not None


_installed: Optional[set[str]] = None


def installed_languages() -> set[str]:
    global _installed
    if _installed is None:
        _installed = _list_languages()
    return _installed


def _list_languages() -> set[str]:
    import subprocess

    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return set()
    return {ln.strip() for ln in out.splitlines()[1:] if ln.strip()}


async def _run(args: list[str], timeout: float) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, ""
    text = out.decode("utf-8", "replace")
    if proc.returncode != 0 and not text:
        text = err.decode("utf-8", "replace")
    return proc.returncode or 0, text


async def detect_script(image_path: str) -> Optional[str]:
    code, out = await _run(["tesseract", image_path, "stdout", "--psm", "0", "-l", "osd"], timeout=30)
    if code != 0:
        return None
    m, c = _SCRIPT_LINE.search(out), _SCRIPT_CONF.search(out)
    if not m:
        return None
    if c and float(c.group(1)) < 0.5:  # a near-blank or very noisy page
        return None
    return m.group(1)


def _hint_code(hint: Optional[str]) -> str:
    from services.languages import normalize_language

    return normalize_language(hint) or ""


def _langs(script: Optional[str], hint: Optional[str]) -> str:
    code = _hint_code(hint)
    if script and _HINT_SCRIPT.get(code) == script:
        wanted = LANG_HINTS[code]
    else:
        wanted = SCRIPT_LANGS.get(script or "") or LANG_HINTS.get(code) or "eng"
    have = installed_languages()
    if have:
        kept = [l for l in wanted.split("+") if l in have]
        return "+".join(kept) or "eng"
    return wanted


async def _mean_confidence(path: str, langs: str) -> float:
    """Length-weighted mean word confidence (0-100) of reading the page with `langs`."""
    code, out = await _run(["tesseract", path, "stdout", "-l", langs, "--psm", "3", "tsv"], timeout=PAGE_TIMEOUT_S)
    if code != 0:
        return 0.0
    total = weight = 0.0
    for line in out.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) < 12 or not cols[11].strip():
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        if conf >= 0:
            n = len(cols[11].strip())
            total += conf * n
            weight += n
    return total / weight if weight else 0.0


async def _best_languages(path: str, lang_hint: Optional[str]) -> str:
    """Script detection needs a fair amount of text and gives up on short pages. Then read the page once per script
    (in parallel) and keep the languages that read it with the highest confidence."""
    candidates: list[str] = []
    for langs in [LANG_HINTS.get(_hint_code(lang_hint), ""), *SCRIPT_LANGS.values()]:
        langs = _langs_installed(langs)
        if langs and langs not in candidates:
            candidates.append(langs)
    sem = asyncio.Semaphore(4)

    async def score(langs: str) -> tuple[float, str]:
        async with sem:
            return await _mean_confidence(path, langs), langs

    results = await asyncio.gather(*(score(c) for c in candidates))
    best = max(results, key=lambda r: r[0], default=(0.0, "eng"))
    return best[1]


def _langs_installed(wanted: str) -> str:
    if not wanted:
        return ""
    have = installed_languages()
    if not have:
        return wanted
    return "+".join(l for l in wanted.split("+") if l in have)


async def read_image_file(path: str, *, lang_hint: Optional[str] = None) -> str:
    script = await detect_script(path)
    langs = _langs(script, lang_hint) if script else await _best_languages(path, lang_hint)
    code, out = await _run(["tesseract", path, "stdout", "-l", langs, "--psm", "3"], timeout=PAGE_TIMEOUT_S)
    if code != 0:
        logger.warning("tesseract failed (%s) on a page: %s", langs, out[:200])
        return ""
    return tidy(out)


_TRAILING_ZWNJ = re.compile("\u200c(?=[\\s.,;:!?)\\]\"'।॥]|$)")


def tidy(text: str) -> str:
    """Tesseract ends many Tamil/Telugu words with an invisible zero-width non-joiner ("நான்\u200c"); it changes
    nothing on screen but breaks search and matching, so a trailing one is removed."""
    return _TRAILING_ZWNJ.sub("", text or "").strip()


async def read_image(data: bytes, *, lang_hint: Optional[str] = None) -> str:
    if not available():
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "page.img")
        with open(path, "wb") as f:
            f.write(data)
        # Tesseract reads PNG/JPEG/TIFF/BMP/WebP directly; anything else is normalised to PNG first.
        try:
            from PIL import Image

            with Image.open(path) as im:
                if im.format not in ("PNG", "JPEG", "TIFF", "BMP", "WEBP"):
                    png = os.path.join(tmp, "page.png")
                    im.convert("RGB").save(png)
                    path = png
        except Exception:
            pass
        return await read_image_file(path, lang_hint=lang_hint)


async def read_pdf(data: bytes, *, lang_hint: Optional[str] = None, max_pages: int = MAX_PAGES) -> str:
    """Render each page at 300 dpi (poppler) and read it. Pages are joined with [Page n] markers."""
    if not available() or shutil.which("pdftoppm") is None:
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        pdf = os.path.join(tmp, "in.pdf")
        with open(pdf, "wb") as f:
            f.write(data)
        code, out = await _run(["pdftoppm", "-r", "300", "-gray", "-png", "-l", str(max_pages), pdf, os.path.join(tmp, "p")], timeout=180)
        if code != 0:
            logger.warning("pdftoppm failed: %s", out[:200])
            return ""
        pages = sorted(p for p in os.listdir(tmp) if p.startswith("p") and p.endswith(".png"))
        texts: list[str] = []
        for i, name in enumerate(pages):
            t = await read_image_file(os.path.join(tmp, name), lang_hint=lang_hint)
            if t:
                texts.append(f"[Page {i + 1}] {t}" if len(pages) > 1 else t)
        return "\n\n".join(texts)
