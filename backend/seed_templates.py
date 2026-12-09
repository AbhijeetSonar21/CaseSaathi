"""
Sample court formats (affidavit, legal notice, vakalatnama), built by code as real Word
files at seed time so Demo Mode and a fresh install can try "generate with a court format"
immediately. Idempotent: re-running never duplicates a sample and restores a missing file.
Called from init_db.py; the seed data itself (seed.py) is untouched.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import DocumentTemplate
from services.documents import templates as tpl

_NS = uuid.UUID("5a1e0000-0000-4000-8000-00000000d0c5")


def sample_id(key: str) -> uuid.UUID:
    return uuid.uuid5(_NS, key)


def template_dir(template_id: uuid.UUID) -> Path:
    d = Path(settings.STORAGE_PATH) / "templates" / str(template_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


async def run_seed_templates(session: AsyncSession) -> int:
    created = 0
    for key, meta in tpl.SAMPLES.items():
        tid = sample_id(key)
        data = tpl.build_sample_docx(meta["kind"])
        rel = f"templates/{tid}/{meta['filename']}"
        row = (await session.execute(select(DocumentTemplate).where(DocumentTemplate.sample_key == key))).scalar_one_or_none()
        full = Path(settings.STORAGE_PATH) / rel
        if row is not None:
            # Keep the samples in step with the code that reads them (a parser fix re-reads the file).
            template_dir(tid)
            new_spec = tpl.sanitize_spec(tpl.parse_docx(data, meta["filename"]))
            if not full.exists() or row.spec != new_spec:
                full.write_bytes(data)
                row.spec = new_spec
                row.file_size = len(data)
                row.sha256 = hashlib.sha256(data).hexdigest()
            continue
        template_dir(tid)
        full.write_bytes(data)
        spec = tpl.sanitize_spec(tpl.parse_docx(data, meta["filename"]))
        session.add(
            DocumentTemplate(
                id=tid,
                name=meta["name"],
                description=meta["description"],
                doc_type=meta["doc_type"],
                language="en",
                source_format="docx",
                original_filename=meta["filename"],
                file_path=rel,
                file_size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                spec=spec,
                status="ready",
                is_sample=True,
                sample_key=key,
                created_by=None,
            )
        )
        created += 1
    await session.commit()
    if created:
        print(f"  ✓ Sample court formats seeded ({created})")
    return created
