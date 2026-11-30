"""
CaseSaathi Legal Documents Drafting Router — Step 5: Generate, review, edit,
finalize, and export structured Indian legal drafts (PDF / Word .doc / TXT).
"""

from __future__ import annotations

import html
import re
import textwrap
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from auth import get_current_user
from database import get_session
from models import (
    Brief,
    Case,
    CaseFact,
    GeneratedDocument,
    User,
    VerificationStatus,
)
from providers.llm import get_llm_provider
from schemas.ai_schemas import LegalDocType
from services.access import log_audit, verify_case_access
from services.categorizer import AI_ASSISTED_LABEL

router = APIRouter(tags=["Legal Documents"])


class GenerateLegalDocRequest(BaseModel):
    doc_type: LegalDocType
    custom_instructions: Optional[str] = None
    brief_id: Optional[uuid.UUID] = None


class UpdateLegalDocRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    status: Optional[Literal["draft", "finalized"]] = None


def _serialize_generated_doc(d: GeneratedDocument) -> dict:
    return {
        "id": str(d.id),
        "case_id": str(d.case_id),
        "brief_id": str(d.brief_id) if d.brief_id else None,
        "doc_type": d.doc_type,
        "title": d.title,
        "content": d.content,
        "missing_placeholders": d.missing_placeholders or [],
        "status": d.status,
        "created_by": str(d.created_by),
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        "ai_label": AI_ASSISTED_LABEL,
    }


def _safe_filename(title: str, ext: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_")[:60] or "legal_draft"
    return f"{slug}.{ext}"


def _normalize_pdf_text(text: str) -> str:
    """Normalize common Unicode punctuation/currency for WinAnsi Helvetica PDF streams."""
    replacements = {
        "₹": "Rs. ",
        "—": " - ",
        "–": "-",
        "•": "*",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "\u00a0": " ",
    }
    out = text
    for src, dst in replacements.items():
        out = out.replace(src, dst)
    return out


def _build_multipage_pdf(title: str, body: str) -> bytes:
    """Create a valid multi-page PDF 1.4 document with wrapped lines."""
    raw_lines = [title.upper(), "=" * min(72, max(24, len(title))), ""]
    for paragraph in body.splitlines():
        stripped = paragraph.rstrip()
        if not stripped:
            raw_lines.append("")
            continue
        wrapped = textwrap.wrap(_normalize_pdf_text(stripped), width=84) or [""]
        raw_lines.extend(wrapped)

    lines_per_page = 44
    pages_lines: list[list[str]] = [
        raw_lines[i : i + lines_per_page]
        for i in range(0, max(1, len(raw_lines)), lines_per_page)
    ]

    # Object numbering:
    # 1 = Catalog, 2 = Pages, 3 = Font (/F1 Helvetica), then pairs (Page obj, Content stream obj)
    objs: list[bytes] = []
    page_obj_ids: list[int] = []
    next_id = 4
    page_streams: list[tuple[int, int, bytes]] = []

    for page_idx, page_lines in enumerate(pages_lines):
        page_id = next_id
        stream_id = next_id + 1
        next_id += 2
        page_obj_ids.append(page_id)

        ops = ["BT", "/F1 10.5 Tf", "48 748 Td", "15 TL"]
        for line_idx, line in enumerate(page_lines):
            esc = (
                line.replace("\\", "\\\\")
                .replace("(", "\\(")
                .replace(")", "\\)")
            )
            if line_idx == 0:
                ops.append(f"({esc}) Tj")
            else:
                ops.append(f"T* ({esc}) Tj")
        # Footer page number
        ops.append("T* ( ) Tj")
        ops.append(f"T* (--- Page {page_idx + 1} of {len(pages_lines)} | K Saathi Legal Draft ---) Tj")
        ops.append("ET")
        stream_bytes = "\n".join(ops).encode("latin-1", errors="replace")
        page_streams.append((page_id, stream_id, stream_bytes))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {len(page_obj_ids)} >>\nendobj\n".encode(
            "ascii"
        )
    )
    objs.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for page_id, stream_id, stream_bytes in page_streams:
        objs.append(
            (
                f"{page_id} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>\n"
                f"endobj\n"
            ).encode("ascii")
        )
        objs.append(
            f"{stream_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)


def _build_word_doc(title: str, body: str, doc_status: str) -> bytes:
    """Build a clean Word-compatible (.doc) HTML document preserving Unicode & legal structure."""
    escaped_title = html.escape(title)
    paragraphs_html = []
    for line in body.splitlines():
        if not line.strip():
            paragraphs_html.append("<p style='margin:6pt 0;'>&nbsp;</p>")
        else:
            paragraphs_html.append(
                f"<p style='margin:4pt 0; white-space:pre-wrap;'>{html.escape(line)}</p>"
            )

    doc_html = f"""<!DOCTYPE html>
<html xmlns:o="urn:schemas-microsoft-com:office:office"
      xmlns:w="urn:schemas-microsoft-com:office:word"
      xmlns="http://www.w3.org/TR/REC-html40">
<head>
<meta charset="utf-8" />
<title>{escaped_title}</title>
<style>
  body {{ font-family: 'Times New Roman', 'Noto Sans Devanagari', serif; font-size: 12pt; line-height: 1.5; color: #111827; margin: 1in; }}
  h1 {{ font-size: 14pt; text-align: center; text-transform: uppercase; border-bottom: 1.5pt solid #1f2937; padding-bottom: 6pt; margin-bottom: 14pt; }}
  .meta {{ font-size: 9.5pt; color: #4b5563; text-align: center; margin-bottom: 18pt; }}
</style>
</head>
<body>
  <h1>{escaped_title}</h1>
  <div class="meta">Generated by K Saathi ({html.escape(AI_ASSISTED_LABEL)}) | Status: {html.escape(doc_status.upper())}</div>
  {"".join(paragraphs_html)}
</body>
</html>"""
    return doc_html.encode("utf-8")


@router.get("/api/cases/{case_id}/legal-docs")
async def list_legal_documents(
    case_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """List AI-drafted and advocate-edited legal documents for a case."""
    await verify_case_access(session, case_id, current_user)
    res = await session.execute(
        select(GeneratedDocument)
        .where(GeneratedDocument.case_id == case_id)
        .order_by(GeneratedDocument.created_at.desc())
    )
    return [_serialize_generated_doc(d) for d in res.scalars().all()]


@router.post("/api/cases/{case_id}/legal-docs/generate", status_code=status.HTTP_201_CREATED)
async def generate_legal_document_draft(
    case_id: uuid.UUID,
    payload: GenerateLegalDocRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    Step 5: Generate an Indian legal document draft grounded in the approved case summary,
    12-part structured snapshot, and verified case facts.
    """
    await verify_case_access(session, case_id, current_user)

    c_res = await session.execute(
        select(Case).options(selectinload(Case.client)).where(Case.id == case_id)
    )
    case = c_res.scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")

    if payload.brief_id:
        b_res = await session.execute(
            select(Brief).where(Brief.id == payload.brief_id, Brief.case_id == case_id)
        )
        brief = b_res.scalar_one_or_none()
    else:
        b_res = await session.execute(
            select(Brief)
            .where(Brief.case_id == case_id)
            .order_by(Brief.confirmed_at.desc().nullslast(), Brief.created_at.desc())
        )
        briefs = list(b_res.scalars().all())
        brief = next((b for b in briefs if b.summary_status == "confirmed"), None) or (
            briefs[0] if briefs else None
        )

    f_res = await session.execute(
        select(CaseFact)
        .where(
            CaseFact.case_id == case_id,
            CaseFact.verification_status == VerificationStatus.VERIFIED,
        )
        .order_by(CaseFact.created_at.asc())
    )
    verified_facts = [
        {
            "id": str(f.id),
            "category": f.category.value,
            "statement": f.statement,
            "source_segment_id": f.source_segment_id,
            "source_basis": f.source_basis,
        }
        for f in f_res.scalars().all()
    ]

    if brief is None and not verified_facts:
        raise HTTPException(
            status_code=400,
            detail="Record a consultation summary or verify case facts before generating legal drafts.",
        )

    if brief is not None and brief.summary_status != "confirmed" and not verified_facts:
        raise HTTPException(
            status_code=400,
            detail="Please confirm the Case Summary first so K Saathi can finalize the structured Case Snapshot before drafting legal documents.",
        )

    approved_summary = (
        brief.summary
        if brief is not None
        else f"Case {case.case_number} ({case.title}) before {case.court}."
    )
    snapshot_dict = (brief.structured_snapshot or {}).get("snapshot") if brief else None

    case_info = {
        "case_number": case.case_number,
        "title": case.title,
        "court": case.court,
        "judge": case.judge,
        "case_type": case.case_type,
        "language": case.language,
        "client_name": case.client.name if case.client else "Client",
        "next_hearing_date": case.next_hearing_date.isoformat() if case.next_hearing_date else None,
    }

    llm = get_llm_provider()
    draft = await llm.generate_legal_document(
        doc_type=payload.doc_type,
        approved_summary=approved_summary,
        snapshot=snapshot_dict,
        case_info=case_info,
        verified_facts=verified_facts,
        custom_instructions=payload.custom_instructions,
    )

    gen_doc = GeneratedDocument(
        case_id=case_id,
        brief_id=brief.id if brief else None,
        doc_type=draft.doc_type,
        title=draft.title,
        content=draft.formatted_content,
        missing_placeholders=draft.missing_placeholders,
        status="draft",
        created_by=current_user.id,
    )
    session.add(gen_doc)
    await session.flush()

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="legal_doc_generated",
        details={
            "generated_doc_id": str(gen_doc.id),
            "doc_type": draft.doc_type,
            "provider": llm.provider_name,
        },
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(gen_doc)
    return _serialize_generated_doc(gen_doc)


@router.patch("/api/legal-docs/{doc_id}")
async def update_legal_document_draft(
    doc_id: uuid.UUID,
    payload: UpdateLegalDocRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Edit title/content or mark a generated legal document draft as finalized."""
    res = await session.execute(
        select(GeneratedDocument).where(GeneratedDocument.id == doc_id)
    )
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Generated document not found")

    await verify_case_access(session, doc.case_id, current_user)

    if payload.title is not None:
        cleaned_title = payload.title.strip()
        if not cleaned_title:
            raise HTTPException(status_code=400, detail="Document title cannot be empty")
        doc.title = cleaned_title

    if payload.content is not None:
        cleaned_content = payload.content.strip()
        if not cleaned_content:
            raise HTTPException(status_code=400, detail="Document content cannot be empty")
        doc.content = cleaned_content

    if payload.status is not None:
        doc.status = payload.status

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=doc.case_id,
        action="legal_doc_finalized" if payload.status == "finalized" else "legal_doc_updated",
        details={"generated_doc_id": str(doc.id), "status": doc.status},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()
    await session.refresh(doc)
    return _serialize_generated_doc(doc)


@router.delete("/api/legal-docs/{doc_id}")
async def delete_legal_document_draft(
    doc_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Delete a generated legal document draft."""
    res = await session.execute(
        select(GeneratedDocument).where(GeneratedDocument.id == doc_id)
    )
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Generated document not found")

    await verify_case_access(session, doc.case_id, current_user)
    case_id = doc.case_id
    doc_type = doc.doc_type

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=case_id,
        action="legal_doc_deleted",
        details={"generated_doc_id": str(doc_id), "doc_type": doc_type},
        ip_address=request.client.host if request.client else None,
    )
    await session.delete(doc)
    await session.commit()
    return {"deleted": True, "id": str(doc_id)}


@router.get("/api/legal-docs/{doc_id}/export")
async def export_legal_document(
    doc_id: uuid.UUID,
    request: Request,
    format: Literal["pdf", "doc", "txt"] = Query(default="pdf"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """Export an approved/edited legal document draft as PDF, Word (.doc), or TXT."""
    res = await session.execute(
        select(GeneratedDocument).where(GeneratedDocument.id == doc_id)
    )
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Generated document not found")

    await verify_case_access(session, doc.case_id, current_user)

    await log_audit(
        session,
        user_id=current_user.id,
        case_id=doc.case_id,
        action="legal_doc_exported",
        details={"generated_doc_id": str(doc.id), "format": format},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()

    fname = _safe_filename(doc.title, format)
    if format == "txt":
        payload_bytes = (
            f"{doc.title}\n"
            f"[{AI_ASSISTED_LABEL} | Status: {doc.status.upper()}]\n"
            f"{'=' * 64}\n\n"
            f"{doc.content}\n"
        ).encode("utf-8")
        media_type = "text/plain; charset=utf-8"
    elif format == "doc":
        payload_bytes = _build_word_doc(doc.title, doc.content, doc.status)
        media_type = "application/msword; charset=utf-8"
    else:
        payload_bytes = _build_multipage_pdf(doc.title, doc.content)
        media_type = "application/pdf"

    return Response(
        content=payload_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
