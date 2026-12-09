"""
DOCX -> PDF with headless LibreOffice, so the PDF is always a rendering of the very same
DOCX the advocate downloads (preview == export). Also the DOCX -> PDF path for uploaded
Word case documents in the viewer.

- One conversion at a time (LibreOffice profiles are not concurrency-safe); a shared lock
  and a persistent profile directory keep warm conversions around a second.
- Hard timeout; a plain error if the converter is missing or fails.
- Rendered output is cached on disk by a content key (document version + template version +
  renderer version), so repeated previews and exports never convert twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from config import settings

logger = logging.getLogger("casesaathi.documents.pdf")

RENDER_VERSION = "r3"  # bump to invalidate every cached rendering when renderer code changes
CONVERT_TIMEOUT_S = 120

_lock: Optional[asyncio.Lock] = None
_PROFILE_DIR = Path(tempfile.gettempdir()) / "cs_lo_profile"


class ConversionError(RuntimeError):
    """The document could not be converted. The message is safe to show to the advocate."""


def _get_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


def soffice_path() -> Optional[str]:
    return shutil.which("soffice") or shutil.which("libreoffice")


def converter_available() -> bool:
    return soffice_path() is not None


def cache_dir() -> Path:
    d = Path(settings.STORAGE_PATH) / "rendered"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_key(*parts: object) -> str:
    h = hashlib.sha1("|".join(str(p) for p in (RENDER_VERSION, *parts)).encode("utf-8")).hexdigest()
    return h[:20]


def cached_path(namespace: str, key: str, ext: str) -> Path:
    d = cache_dir() / namespace
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{key}.{ext}"


async def convert_to_pdf(data: bytes, suffix: str = ".docx") -> bytes:
    """Convert office bytes (.docx/.doc/.odt/.rtf) to PDF bytes."""
    exe = soffice_path()
    if exe is None:
        raise ConversionError("PDF preview is not available on this server (the converter is not installed).")
    async with _get_lock():
        return await _convert_locked(exe, data, suffix)


async def _convert_locked(exe: str, data: bytes, suffix: str) -> bytes:
    work = Path(tempfile.mkdtemp(prefix="cs_conv_"))
    try:
        src = work / f"in{suffix}"
        src.write_bytes(data)
        _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        cmd = [
            exe,
            f"-env:UserInstallation=file://{_PROFILE_DIR}",
            "--headless", "--norestore", "--nolockcheck", "--nodefault", "--nologo",
            "--convert-to", "pdf:writer_pdf_Export",
            "--outdir", str(work),
            str(src),
        ]
        env = dict(os.environ)
        env.setdefault("HOME", str(work))
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=CONVERT_TIMEOUT_S)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            raise ConversionError("The PDF took too long to prepare. Please try again.")
        pdf = work / "in.pdf"
        if proc.returncode != 0 or not pdf.exists():
            logger.warning("soffice failed rc=%s out=%s err=%s", proc.returncode, out[-300:], err[-300:])
            raise ConversionError("The PDF could not be prepared from this file.")
        return pdf.read_bytes()
    finally:
        shutil.rmtree(work, ignore_errors=True)


async def cached_convert(namespace: str, key: str, build_docx) -> bytes:
    """Return cached PDF bytes for `key`, else build the DOCX via `build_docx()` (sync callable
    returning bytes), convert it, cache and return."""
    path = cached_path(namespace, key, "pdf")
    if path.exists() and path.stat().st_size > 0:
        return path.read_bytes()
    docx_bytes = await asyncio.to_thread(build_docx)
    pdf = await convert_to_pdf(docx_bytes)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(pdf)
    os.replace(tmp, path)
    return pdf
