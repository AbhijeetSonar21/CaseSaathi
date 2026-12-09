"""
CaseSaathi Storage Service — file storage abstraction with local filesystem backend.
Designed for drop-in replacement with S3/MinIO by implementing the same interface.

Safety rules (B-06):
  * client-supplied file names are never used as paths: they are reduced to a safe base name
    (no directories, no "..", limited characters and length);
  * every path is resolved and checked to stay inside the storage root BEFORE anything is written,
    read or deleted, including paths read back from the database;
  * directory components (case / consultation ids) must be valid UUIDs.
"""

import os
import re
import shutil
import unicodedata
import uuid
from pathlib import Path
from typing import Optional

import aiofiles

from config import settings

AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".webm", ".flac", ".mp4", ".amr", ".3gp"}


class StoragePathError(ValueError):
    """Raised when a path would leave the storage root or a name/id is not acceptable."""


def safe_filename(name: Optional[str], default: str = "file", max_length: int = 120) -> str:
    """Reduce a client-supplied file name to a harmless base name (keeps the extension)."""
    raw = unicodedata.normalize("NFKC", str(name or "")).replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]  # drop any directory part
    base = "".join(ch for ch in base if ch.isprintable())
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    stem = re.sub(r"[^\w\- ]+", "_", stem, flags=re.UNICODE).strip(" ._-")
    ext = re.sub(r"[^A-Za-z0-9]+", "", ext)[:10]
    if not stem:
        stem = default
    stem = re.sub(r"\.{2,}", ".", stem)
    keep = max(1, max_length - (len(ext) + 1 if ext else 0))
    stem = stem[:keep]
    return f"{stem}.{ext.lower()}" if ext else stem


def _uuid_dir(value: object) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        raise StoragePathError("Invalid identifier for a storage folder")


class StorageService:
    """
    Async file storage abstraction.
    Stores audio clips and uploaded documents on the local filesystem.
    """

    def __init__(self, base_path: Optional[str] = None):
        self.base_path = Path(base_path or settings.STORAGE_PATH)
        self.audio_path = self.base_path / "audio"
        self.documents_path = self.base_path / "documents"
        # Directories are created lazily on write; this only tries so that a missing mount shows up early.
        for p in (self.audio_path, self.documents_path):
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass

    # ── path safety ────────────────────────────────────

    def resolve_inside(self, relative_path: str) -> Path:
        """Full path for a path relative to the storage root; refuses anything outside it."""
        if relative_path is None or str(relative_path).strip() == "":
            raise StoragePathError("Empty storage path")
        if "\x00" in str(relative_path):
            raise StoragePathError("Invalid storage path")
        root = self.base_path.resolve()
        full = (root / str(relative_path)).resolve()
        try:
            full.relative_to(root)
        except ValueError:
            raise StoragePathError("Path is outside the storage folder")
        return full

    def _unique_in(self, directory: Path, filename: str) -> Path:
        target = directory / filename
        if not target.exists():
            return target
        stem, dot, ext = filename.rpartition(".")
        if not dot:
            stem, ext = filename, ""
        return directory / (f"{stem}_{uuid.uuid4().hex[:6]}" + (f".{ext}" if ext else ""))

    # ── writes ─────────────────────────────────────────

    async def save_audio(
        self,
        data: bytes,
        consultation_id: str,
        filename: Optional[str] = None,
    ) -> str:
        """Save an audio clip. Returns the relative file path.

        The stored name is generated here; a client-supplied name only contributes its extension
        (and only if it is a known audio type).
        """
        folder = _uuid_dir(consultation_id)
        ext = ".wav"
        if filename:
            candidate = Path(safe_filename(filename)).suffix.lower()
            if candidate in AUDIO_EXTENSIONS:
                ext = candidate
        consult_dir = self.audio_path / folder
        consult_dir.mkdir(parents=True, exist_ok=True)
        file_path = consult_dir / f"{uuid.uuid4().hex[:12]}{ext}"
        self.resolve_inside(str(file_path.relative_to(self.base_path)))
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(data)
        return str(file_path.relative_to(self.base_path))

    async def append_live_audio(self, consultation_id: str, pcm_chunk: bytes) -> str:
        """Append raw 16 kHz PCM from a live session to its spool file (no audio lost on disconnect).

        Returns the spool path relative to the storage root.
        """
        folder = _uuid_dir(consultation_id)
        consult_dir = self.audio_path / folder
        consult_dir.mkdir(parents=True, exist_ok=True)
        spool = consult_dir / "live.pcm"
        async with aiofiles.open(spool, "ab") as f:
            await f.write(pcm_chunk)
        return str(spool.relative_to(self.base_path))

    async def read_live_audio(self, consultation_id: str) -> bytes:
        spool = self.audio_path / _uuid_dir(consultation_id) / "live.pcm"
        if not spool.exists():
            return b""
        async with aiofiles.open(spool, "rb") as f:
            return await f.read()

    async def discard_live_audio(self, consultation_id: str) -> None:
        spool = self.audio_path / _uuid_dir(consultation_id) / "live.pcm"
        try:
            os.remove(spool)
        except OSError:
            pass

    async def save_audio_named(self, data: bytes, consultation_id: str, name: str) -> str:
        """Write a fixed, server-chosen name (e.g. "session.wav") in the consultation folder."""
        folder = _uuid_dir(consultation_id)
        safe = safe_filename(name, default="audio")
        consult_dir = self.audio_path / folder
        consult_dir.mkdir(parents=True, exist_ok=True)
        file_path = consult_dir / safe
        self.resolve_inside(str(file_path.relative_to(self.base_path)))
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(data)
        return str(file_path.relative_to(self.base_path))

    async def save_document(
        self,
        data: bytes,
        case_id: str,
        filename: str,
    ) -> str:
        """Save an uploaded document. Returns the relative file path."""
        folder = _uuid_dir(case_id)
        case_dir = self.documents_path / folder
        case_dir.mkdir(parents=True, exist_ok=True)
        file_path = self._unique_in(case_dir, safe_filename(filename, default="document"))
        self.resolve_inside(str(file_path.relative_to(self.base_path)))
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(data)
        return str(file_path.relative_to(self.base_path))

    # ── reads / deletes ────────────────────────────────

    async def read_file(self, relative_path: str) -> bytes:
        """Read a file by its relative path within storage."""
        full_path = self.resolve_inside(relative_path)
        async with aiofiles.open(full_path, "rb") as f:
            return await f.read()

    async def delete_file(self, relative_path: str) -> bool:
        """Delete a file. Returns True if successful, False if not found (or the path is not allowed)."""
        try:
            full_path = self.resolve_inside(relative_path)
            os.remove(full_path)
            return True
        except (OSError, StoragePathError):
            return False

    async def file_exists(self, relative_path: str) -> bool:
        """Check whether a file exists."""
        try:
            return self.resolve_inside(relative_path).exists()
        except StoragePathError:
            return False

    async def remove_folder(self, kind: str, owner_id: str) -> bool:
        """Remove a whole audio/<consultation> or documents/<case> folder (after permanent deletion)."""
        if kind not in {"audio", "documents"}:
            raise StoragePathError("Unknown storage folder")
        target = self.base_path / kind / _uuid_dir(owner_id)
        self.resolve_inside(str(target.relative_to(self.base_path)))
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            return True
        return False

    def get_audio_url(self, relative_path: str) -> str:
        """Return the API-facing URL for an audio file."""
        return f"/api/storage/audio/{relative_path}"

    def get_document_url(self, relative_path: str) -> str:
        """Return the API-facing URL for a document file."""
        return f"/api/storage/documents/{relative_path}"

    def get_full_path(self, relative_path: str) -> Path:
        """Resolve a relative path to its full filesystem path (inside the storage root only)."""
        return self.resolve_inside(relative_path)


# Singleton instance used throughout the app
storage = StorageService()
