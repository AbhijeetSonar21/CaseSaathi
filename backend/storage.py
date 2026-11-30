"""
CaseSaathi Storage Service — file storage abstraction with local filesystem backend.
Designed for drop-in replacement with S3/MinIO by implementing the same interface.
"""

import os
import uuid
from pathlib import Path
from typing import Optional

import aiofiles

from config import settings


class StorageService:
    """
    Async file storage abstraction.
    Stores audio clips and uploaded documents on the local filesystem.
    """

    def __init__(self, base_path: Optional[str] = None):
        self.base_path = Path(base_path or settings.STORAGE_PATH)
        self.audio_path = self.base_path / "audio"
        self.documents_path = self.base_path / "documents"
        # Ensure directories exist
        self.audio_path.mkdir(parents=True, exist_ok=True)
        self.documents_path.mkdir(parents=True, exist_ok=True)

    async def save_audio(
        self,
        data: bytes,
        consultation_id: str,
        filename: Optional[str] = None,
    ) -> str:
        """Save an audio clip. Returns the relative file path."""
        if filename is None:
            filename = f"{consultation_id}_{uuid.uuid4().hex[:8]}.wav"
        consult_dir = self.audio_path / str(consultation_id)
        consult_dir.mkdir(parents=True, exist_ok=True)
        file_path = consult_dir / filename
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
        case_dir = self.documents_path / str(case_id)
        case_dir.mkdir(parents=True, exist_ok=True)
        file_path = case_dir / filename
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(data)
        return str(file_path.relative_to(self.base_path))

    async def read_file(self, relative_path: str) -> bytes:
        """Read a file by its relative path within storage."""
        full_path = self.base_path / relative_path
        async with aiofiles.open(full_path, "rb") as f:
            return await f.read()

    async def delete_file(self, relative_path: str) -> bool:
        """Delete a file. Returns True if successful, False if not found."""
        full_path = self.base_path / relative_path
        try:
            os.remove(full_path)
            return True
        except OSError:
            return False

    async def file_exists(self, relative_path: str) -> bool:
        """Check whether a file exists."""
        full_path = self.base_path / relative_path
        return full_path.exists()

    def get_audio_url(self, relative_path: str) -> str:
        """Return the API-facing URL for an audio file."""
        return f"/api/storage/audio/{relative_path}"

    def get_document_url(self, relative_path: str) -> str:
        """Return the API-facing URL for a document file."""
        return f"/api/storage/documents/{relative_path}"

    def get_full_path(self, relative_path: str) -> Path:
        """Resolve a relative path to its full filesystem path."""
        return self.base_path / relative_path


# Singleton instance used throughout the app
storage = StorageService()
