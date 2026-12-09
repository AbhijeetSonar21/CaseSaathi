"""
CaseSaathi Seed Data — Rich Indian legal demo data for 2 complete cases.

Keeps Senior Advocate (adv.sharma@casesaathi.in) and Junior Advocate (jr.verma@casesaathi.in)
ready to go with BOTH cases and EVERY workspace tab populated (consultations, facts,
timeline, hearings, documents, tasks, handovers, and regional client updates).
Idempotent: safely seeds fresh databases and backfills missing demo records on existing DBs.
"""

import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from auth import hash_password
from models import (
    User, UserRole,
    Client,
    Case, CaseStatus,
    CaseParticipant,
    Consultation, ConsultationType, ConsultationStatus, ConsentStatus,
    TranscriptSegment,
    Brief,
    CaseFact, FactCategory, ConfidenceLevel, VerificationStatus,
    TimelineEvent,
    Hearing, HearingStatus,
    Document, DocumentChunk,
    GeneratedDocument,
    Task, TaskStatus, TaskPriority, TaskSource,
    Handover, HandoverStatus,
    ClientUpdate, UpdateStatus,
    AuditLog,
)
from providers.llm import deterministic_embedding
from seed_extra import CASE_JOSHI_ID, CASE_MEHTA_ID, seed_extra_cases
from storage import storage


# ═══════════════════════════════════════════════════════
#  FIXED UUIDs (deterministic for cross-references)
# ═══════════════════════════════════════════════════════

USER_SHARMA_ID   = uuid.UUID("a0000000-0000-0000-0000-000000000001")
USER_VERMA_ID    = uuid.UUID("a0000000-0000-0000-0000-000000000002")
USER_NAIR_ID     = uuid.UUID("a0000000-0000-0000-0000-000000000003")

CLIENT_PATIL_ID  = uuid.UUID("b0000000-0000-0000-0000-000000000001")
CLIENT_REDDY_ID  = uuid.UUID("b0000000-0000-0000-0000-000000000002")

CASE_PATIL_ID    = uuid.UUID("c0000000-0000-0000-0000-000000000001")
CASE_REDDY_ID    = uuid.UUID("c0000000-0000-0000-0000-000000000002")

CONSULT_1_ID     = uuid.UUID("d0000000-0000-0000-0000-000000000001")
CONSULT_2_ID     = uuid.UUID("d0000000-0000-0000-0000-000000000002")

BRIEF_1_ID       = uuid.UUID("e0000000-0000-0000-0000-000000000001")
BRIEF_2_ID       = uuid.UUID("e0000000-0000-0000-0000-000000000002")

HEARING_1_PAST   = uuid.UUID("f0000000-0000-0000-0000-000000000001")
HEARING_1_NEXT   = uuid.UUID("f0000000-0000-0000-0000-000000000002")
HEARING_2_PAST   = uuid.UUID("f0000000-0000-0000-0000-000000000003")
HEARING_2_NEXT   = uuid.UUID("f0000000-0000-0000-0000-000000000004")

DOC_1_ID         = uuid.UUID("10000000-0000-0000-0000-000000000001")
DOC_2_ID         = uuid.UUID("10000000-0000-0000-0000-000000000002")
DOC_3_ID         = uuid.UUID("10000000-0000-0000-0000-000000000003")

HANDOVER_1_ID    = uuid.UUID("20000000-0000-0000-0000-000000000001")
HANDOVER_2_ID    = uuid.UUID("20000000-0000-0000-0000-000000000002")

UPDATE_1_ID      = uuid.UUID("30000000-0000-0000-0000-000000000001")
UPDATE_2_ID      = uuid.UUID("30000000-0000-0000-0000-000000000002")
LEGAL_DOC_1_ID   = uuid.UUID("40000000-0000-0000-0000-000000000001")
LEGAL_DOC_2_ID   = uuid.UUID("40000000-0000-0000-0000-000000000002")

_BRIEF_1_STRUCTURED_SNAPSHOT = {
    "summary_sections": {
        "narrative_summary": (
            "Client Ramesh Patil owns 2.5 acres of land in Kothrud, Pune under a registered 2015 sale deed "
            "(HVL4/2015/8842). In 2021, neighbouring developer/party Deshmukh demolished the eastern boundary wall "
            "and encroached upon roughly 500 sq ft by commencing unauthorized construction. Patil lodged FIR No. 234/2021 "
            "at Kothrud Police Station, followed by a police spot panchnama in March 2022 confirming fresh construction. "
            "Patil seeks an urgent interim stay order and permanent injunction before Pune Civil Court, while obtaining the "
            "updated 7/12 land extract from the tehsildar's office and commissioning an approved surveyor demarcation."
        ),
        "background": "Civil suit (RCS/2026/412) before Pune Civil Court concerning residential/land boundary encroachment in Kothrud, Pune.",
        "parties_overview": [
            "Ramesh Patil (Plaintiff / Registered Land Owner)",
            "Deshmukh (Defendant / Alleged Encroacher)",
        ],
        "nature_of_dispute": "Civil — Immovable Property Encroachment, Permanent Injunction & Interim Stay",
        "sequence_of_events": [
            "14 May 2015: Ramesh Patil acquires 2.5 acres in Kothrud via registered Sale Deed No. HVL4/2015/8842.",
            "2021: Defendant Deshmukh allegedly breaks the boundary wall and encroaches ~500 sq ft.",
            "2021: FIR No. 234/2021 lodged by Patil at Kothrud Police Station.",
            "March 2022: Police spot panchnama records fresh construction over the disputed portion.",
            "2026: Matter instituted before Pune Civil Court (RCS/2026/412) with interim status quo order in force.",
        ],
        "key_allegations_and_claims": [
            "Unlawful demolition of boundary wall and unauthorized construction across ~500 sq ft.",
            "Prayer for temporary stay order and decree of permanent prohibitory/mandatory injunction.",
        ],
        "arguments_and_defenses": [
            "Pending verification of whether Deshmukh claims an alternate boundary alignment or prior permission.",
        ],
        "evidence_mentioned": [
            "Registered Sale Deed (2015, No. HVL4/2015/8842)",
            "FIR No. 234/2021 (Kothrud Police Station)",
            "Police Spot Panchnama (March 2022)",
        ],
        "current_stage": "Interim stay / status quo compliance and revenue record (7/12 utara) collection stage.",
    },
    "snapshot": {
        "case_title": "Patil vs. Deshmukh — Land Encroachment",
        "case_type": "Civil — Immovable Property Encroachment & Injunction",
        "parties_involved": [
            "Ramesh Patil (Plaintiff / Registered Owner)",
            "Deshmukh (Defendant / Alleged Encroacher)",
        ],
        "important_people_and_roles": [
            "Ramesh Patil — Plaintiff & Registered Title Holder",
            "Deshmukh — Defendant erecting construction on disputed strip",
            "Investigating Officer, Kothrud PS — Prepared March 2022 Spot Panchnama",
            "Kothrud Tehsildar — Competent authority for certified 7/12 extract",
        ],
        "important_dates_and_timeline": [
            {"date_text": "2015", "event_date": "2015-05-14", "description": "Registered Sale Deed in favour of Ramesh Patil for 2.5 acres (exact date from the Sale Deed document)", "is_approximate": False, "source_segment_id": None},
            {"date_text": "2021", "event_date": "2021-06-01", "description": "Boundary wall broken by Deshmukh and ~500 sq ft occupied; FIR 234/2021 filed at Kothrud PS", "is_approximate": True, "source_segment_id": "seg_01"},
            {"date_text": "March 2022", "event_date": "2022-03-15", "description": "Police spot panchnama confirming encroachment and brick construction", "is_approximate": False, "source_segment_id": "seg_05"},
        ],
        "key_facts": [
            {"statement": "Ramesh Patil is the registered owner of 2.5 acres in Kothrud, Pune under the 2015 Sale Deed.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_03", "start_time": 15.0, "end_time": 28.0},
            {"statement": "Deshmukh broke the eastern boundary wall in 2021 and occupied approximately 500 sq ft.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_05", "start_time": 43.0, "end_time": 58.0},
            {"statement": "FIR No. 234/2021 was lodged at Kothrud Police Station and a panchnama was prepared in March 2022.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_07", "start_time": 65.0, "end_time": 76.0},
        ],
        "main_allegations_and_claims": [
            {"statement": "Wrongful trespass, demolition of boundary wall, and illegal construction over 500 sq ft.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_05", "start_time": 43.0, "end_time": 58.0},
            {"statement": "Seeking interim stay order, permanent injunction, and potential damages/removal of structure.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_08", "start_time": 77.0, "end_time": 95.0},
        ],
        "important_evidence_and_documents": [
            {"statement": "Registered Sale Deed (2015) — HVL4/2015/8842 (Available; number taken from the document)", "source_basis": "explicitly_mentioned", "source_segment_id": None, "start_time": None, "end_time": None},
            {"statement": "Police Panchnama (March 2022) & FIR 234/2021 copy (Available)", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_07", "start_time": 65.0, "end_time": 76.0},
            {"statement": "Certified 7/12 land extract (utara) from Tehsildar office (Needed / Missing)", "source_basis": "missing_needs_confirmation", "source_segment_id": "seg_02", "start_time": 9.0, "end_time": 14.0},
        ],
        "key_legal_issues": [
            {"statement": "Proof of lawful title, continuous possession, and exact boundary demarcation of the 500 sq ft strip.", "source_basis": "ai_inferred", "source_segment_id": "seg_04", "start_time": 29.0, "end_time": 42.0},
            {"statement": "Maintainability of interim status quo continuation & mandatory injunction under Specific Relief Act.", "source_basis": "ai_inferred", "source_segment_id": "seg_08", "start_time": 77.0, "end_time": 95.0},
        ],
        "important_highlights": [
            "Certified 7/12 utara and government-approved surveyor report remain critical to press permanent injunction.",
            "Police Panchnama (March 2022) corroborates construction post-2021 boundary wall breach.",
        ],
        "current_case_status": "Pending in Pune Civil Court (RCS/2026/412) — Interim status quo granted; revenue extract & surveyor measurement awaited.",
        "missing_information": [
            "Certified 7/12 extract (utara) from Kothrud Tehsildar Office",
            "Exact municipal/revenue survey demarcation map showing the 500 sq ft encroachment",
            "Whether Deshmukh relies on any prior agreement or counter-survey",
        ],
        "follow_up_questions": [
            "Is there any existing boundary demarcation or T.I.L.R. survey map?",
            "Has Deshmukh been served any prior advocate legal notice?",
            "Are independent neighbouring witnesses available for affidavit?",
        ],
        "suggested_tasks": [
            "Obtain 7/12 extract from tehsildar's office",
            "File application for stay order in Pune Civil Court",
            "Arrange government-approved surveyor for encroachment area survey",
        ],
    },
}

_BRIEF_2_STRUCTURED_SNAPSHOT = {
    "summary_sections": {
        "narrative_summary": (
            "Landlord Srinivas Reddy let out commercial premises in Banjara Hills, Hyderabad to tenant Mr. Rao under "
            "a commercial lease registered in 2020 at SRO Banjara Hills at ₹50,000/month, expressly prohibiting subleasing. "
            "Since 2024, Mr. Rao stopped paying rent for 18 consecutive months (arrears totalling ₹9,00,000) and unauthorizedly "
            "subleased the premises to a garments shop. Advocate plans to serve a statutory termination notice under Section 106 "
            "of the Transfer of Property Act and pursue eviction plus recovery of ₹9,00,000 in Hyderabad City Civil Court."
        ),
        "background": "Commercial lease eviction & recovery suit (OS/2026/189) before Hyderabad City Civil Court.",
        "parties_overview": [
            "Srinivas Reddy (Plaintiff / Landlord)",
            "Mr. Rao (Defendant / Commercial Tenant)",
        ],
        "nature_of_dispute": "Civil — Commercial Lease Termination, Eviction & Rent Arrears Recovery",
        "sequence_of_events": [
            "2020: Commercial lease deed registered at Sub-Registrar Banjara Hills fixing monthly rent at ₹50,000 and barring sublease.",
            "2024–2026: Tenant defaulted on monthly rent for 18 consecutive months (₹9,00,000 due).",
            "Ongoing: Tenant unauthorizedly subleased the premises to a garments shop.",
            "Current: Suit instituted (OS/2026/189); summons issued for defendant appearance & written statement.",
        ],
        "key_allegations_and_claims": [
            "18 months of unpaid rent arrears totalling ₹9,00,000 (@ ₹50,000/month).",
            "Breach of sublease prohibition clause (Clause 7) by permitting garments shop occupancy.",
            "Prayer for decree of vacant possession/eviction and arrears recovery with interest.",
        ],
        "arguments_and_defenses": [
            "Defendant's written statement not yet filed; check whether any rent receipts or oral adjustments are alleged.",
        ],
        "evidence_mentioned": [
            "Registered Lease Agreement (2020, SRO Banjara Hills)",
            "Tenant default timeline covering 18 unpaid months",
        ],
        "current_stage": "Summons served; awaiting defendant appearance and written statement.",
    },
    "snapshot": {
        "case_title": "Reddy vs. Rao — Commercial Lease Eviction",
        "case_type": "Civil — Commercial Lease Eviction & Rent Recovery",
        "parties_involved": [
            "Srinivas Reddy (Plaintiff / Landlord)",
            "Mr. Rao (Defendant / Tenant)",
            "Unauthorized Garments Shop Occupant (Sub-lessee — details to confirm)",
        ],
        "important_people_and_roles": [
            "Srinivas Reddy — Registered Owner & Lessor",
            "Mr. Rao — Lessee in default (18 months arrears)",
            "Sub-Registrar, Banjara Hills — Custodian of 2020 Lease Deed record",
        ],
        "important_dates_and_timeline": [
            {"date_text": "2020", "event_date": "2020-06-15", "description": "Commercial lease registered at Sub-Registrar Office Banjara Hills", "is_approximate": True, "source_segment_id": "seg_03"},
            {"date_text": "2024", "event_date": "2024-01-05", "description": "Tenant Mr. Rao stopped paying monthly rent of ₹50,000 (18 months unpaid)", "is_approximate": True, "source_segment_id": "seg_01"},
        ],
        "key_facts": [
            {"statement": "Commercial lease agreement for Banjara Hills property registered in 2020 at SRO Banjara Hills.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_03", "start_time": 21.0, "end_time": 34.0},
            {"statement": "Agreed monthly rent is ₹50,000, unpaid for 18 months totalling ₹9,00,000 arrears.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_03", "start_time": 21.0, "end_time": 34.0},
            {"statement": "Premises allegedly subleased without written permission to a garments shop.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_05", "start_time": 42.0, "end_time": 55.0},
        ],
        "main_allegations_and_claims": [
            {"statement": "Recovery of ₹9,00,000 rent arrears plus mesne profits and decree of eviction under Sec 106 TPA.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_06", "start_time": 56.0, "end_time": 68.0},
        ],
        "important_evidence_and_documents": [
            {"statement": "Registered 2020 Commercial Lease Deed (Available)", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_03", "start_time": 21.0, "end_time": 34.0},
            {"statement": "Bank statement proof of last rent payment date (Needed / Missing)", "source_basis": "missing_needs_confirmation", "source_segment_id": "seg_04", "start_time": 35.0, "end_time": 41.0},
            {"statement": "Photographs & proof of unauthorized garments shop sublease (Needed / Missing)", "source_basis": "missing_needs_confirmation", "source_segment_id": "seg_05", "start_time": 42.0, "end_time": 55.0},
        ],
        "key_legal_issues": [
            {"statement": "Validity of lease termination notice under Section 106 of Transfer of Property Act, 1882.", "source_basis": "ai_inferred", "source_segment_id": "seg_06", "start_time": 56.0, "end_time": 68.0},
            {"statement": "Breach of Clause 7 (subletting bar) entitling immediate eviction and damages.", "source_basis": "ai_inferred", "source_segment_id": "seg_05", "start_time": 42.0, "end_time": 55.0},
        ],
        "important_highlights": [
            "Registered Lease Deed Clause 7 strictly prohibits subleasing.",
            "₹9,00,000 total principal rent arrears across 18 months at ₹50,000/month.",
        ],
        "current_case_status": "Pending in Hyderabad City Civil Court (OS/2026/189) — Awaiting Defendant written statement.",
        "missing_information": [
            "Bank statements proving date of last rent received",
            "Name/entity of garments shop sub-lessee and photographic proof",
            "RPAD acknowledgment card for Section 106 notice",
        ],
        "follow_up_questions": [
            "Do you have WhatsApp/email messages demanding unpaid rent from Rao?",
            "Was a security deposit adjusted against any prior month?",
            "What is the exact trade name on the garments shop signboard?",
        ],
        "suggested_tasks": [
            "Issue legal notice under Section 106, Transfer of Property Act",
            "Gather evidence of unauthorized sublease to garments shop",
        ],
    },
}


def _build_simple_pdf(lines: list[str]) -> bytes:
    """Create a minimal valid single-page PDF 1.4 with readable text."""
    escaped = [
        line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        for line in lines
    ]
    text_ops = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
    for idx, line in enumerate(escaped):
        if idx == 0:
            text_ops.append(f"({line}) Tj")
        else:
            text_ops.append(f"T* ({line}) Tj")
    text_ops.append("ET")
    stream = "\n".join(text_ops).encode("latin-1", errors="replace")

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
        + stream
        + b"\nendstream\nendobj\n",
    ]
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


async def _seed_documents_handovers_updates(session: AsyncSession, now_utc: datetime, in_two_weeks: date, in_three_weeks: date) -> None:
    """Ensure documents, handovers, and client updates exist for both demo cases."""

    # Documents + chunks
    doc_count_res = await session.execute(select(func.count()).select_from(Document))
    if doc_count_res.scalar() == 0:
        doc_specs = [
            (
                DOC_1_ID,
                CASE_PATIL_ID,
                "Sale_Deed_2015.pdf",
                [
                    "REGISTERED SALE DEED - Kothrud, Pune (Survey No. 48/2)",
                    "Executed on 14 May 2015 in favour of Purchaser: Ramesh Patil.",
                    "Total Land Area: 2.5 Acres (10,117 sq meters), bounded on East by Municipal Road.",
                    "Sub-Registrar Office Haveli-4, Pune Registration No. HVL4/2015/8842.",
                    "Consideration paid: INR 48,00,000 via RTGS. Peaceful possession handed over in 2015.",
                ],
            ),
            (
                DOC_2_ID,
                CASE_PATIL_ID,
                "Kothrud_FIR_234_2021.pdf",
                [
                    "FIRST INFORMATION REPORT (FIR No. 234/2021) - Kothrud Police Station, Pune",
                    "Complainant: Ramesh Patil | Accused: Deshmukh & Associates.",
                    "Incident: Illegal demolition of East boundary wall and encroachment of approx 500 sq ft.",
                    "Spot Panchnama carried out in March 2022 confirming fresh brick construction inside survey boundary.",
                ],
            ),
            (
                DOC_3_ID,
                CASE_REDDY_ID,
                "Registered_Lease_Agreement_2020.pdf",
                [
                    "REGISTERED COMMERCIAL LEASE DEED - Banjara Hills, Hyderabad",
                    "Lessor: Srinivas Reddy | Lessee: Mr. Rao (Registered 2020 at SRO Banjara Hills).",
                    "Monthly Rent: INR 50,000 payable by the 5th of every calendar month.",
                    "Clause 7 (Subletting Prohibited): Lessee shall NOT sublease, assign, or part with possession.",
                    "Default Clause: Non-payment for 2 consecutive months entitles Lessor to terminate under Sec 106 TPA.",
                ],
            ),
        ]
        for doc_id, c_id, fname, lines in doc_specs:
            pdf_bytes = _build_simple_pdf(lines)
            rel_path = await storage.save_document(pdf_bytes, str(c_id), fname)
            full_text = "\n".join(lines)
            session.add(
                Document(
                    id=doc_id,
                    case_id=c_id,
                    filename=fname,
                    file_path=rel_path,
                    file_type="application/pdf",
                    file_size=len(pdf_bytes),
                    uploaded_by=USER_SHARMA_ID,
                    extracted_text=full_text,
                )
            )
            await session.flush()
            session.add(
                DocumentChunk(
                    document_id=doc_id,
                    chunk_index=0,
                    chunk_text=full_text,
                    embedding=deterministic_embedding(full_text),
                )
            )

    # Handovers
    ho_count_res = await session.execute(select(func.count()).select_from(Handover))
    if ho_count_res.scalar() == 0:
        session.add_all(
            [
                Handover(
                    id=HANDOVER_1_ID,
                    case_id=CASE_PATIL_ID,
                    senior_id=USER_SHARMA_ID,
                    junior_id=USER_VERMA_ID,
                    senior_instructions=(
                        "Rahul, press strongly for continuation of the interim status quo order on the next date. "
                        "Ensure Anjali collects the certified 7/12 utara from Kothrud tehsildar office before filing the reply."
                    ),
                    case_background=(
                        "Suit RCS/2026/412 for permanent injunction against Deshmukh's 500 sq ft encroachment on Ramesh Patil's "
                        "2.5-acre Kothrud property. Verified facts establish 2015 registered sale deed, 2021 boundary wall demolition, "
                        "FIR 234/2021 at Kothrud PS, and March 2022 police panchnama."
                    ),
                    status=HandoverStatus.RELEASED,
                    released_at=now_utc - timedelta(days=2),
                ),
                Handover(
                    id=HANDOVER_2_ID,
                    case_id=CASE_REDDY_ID,
                    senior_id=USER_SHARMA_ID,
                    junior_id=USER_VERMA_ID,
                    senior_instructions=(
                        "Verify Section 106 Transfer of Property Act notice dispatch receipt and attach photographs "
                        "of the unauthorized garments shop operating on the Banjara Hills premises."
                    ),
                    case_background=(
                        "Commercial lease eviction and INR 9,00,000 rent recovery suit (OS/2026/189) for Srinivas Reddy. "
                        "Registered 2020 lease at SRO Banjara Hills fixes monthly rent at INR 50,000 and prohibits subleasing under Clause 7."
                    ),
                    status=HandoverStatus.ACKNOWLEDGED,
                    released_at=now_utc - timedelta(days=3),
                    acknowledged_at=now_utc - timedelta(days=2),
                ),
            ]
        )

    # Client Updates
    upd_count_res = await session.execute(select(func.count()).select_from(ClientUpdate))
    if upd_count_res.scalar() == 0:
        session.add_all(
            [
                ClientUpdate(
                    id=UPDATE_1_ID,
                    case_id=CASE_PATIL_ID,
                    language="hi",
                    content=(
                        f"नमस्ते Ramesh Patil जी,\n\n"
                        f"आपके मामले (RCS/2026/412, Pune Civil Court) की सत्यापित स्थिति:\n"
                        f"• न्यायालय ने विवादित भूमि पर यथास्थिति (Status Quo) बनाए रखने का अंतरिम आदेश दिया है।\n"
                        f"• FIR 234/2021 (कोथरूड थाना) और मार्च 2022 का पंचनामा रिकॉर्ड पर सत्यापित हैं।\n\n"
                        f"अगली सुनवाई की तारीख: {in_two_weeks.isoformat()}।\n"
                        f"कृपया तहसीलदार कार्यालय से अद्यतन 7/12 उतारा की प्रति उपलब्ध कराएँ।\n\n"
                        f"— CaseSaathi Advocate Office"
                    ),
                    status=UpdateStatus.APPROVED,
                    approved_by=USER_SHARMA_ID,
                    approved_at=now_utc - timedelta(days=1),
                ),
                ClientUpdate(
                    id=UPDATE_2_ID,
                    case_id=CASE_REDDY_ID,
                    language="te",
                    content=(
                        f"నమస్కారం Srinivas Reddy గారు,\n\n"
                        f"మీ కేసు (OS/2026/189, Hyderabad City Civil Court) యొక్క ధృవీకరించబడిన వివరాలు:\n"
                        f"• 2020లో బంజారా హిల్స్ సబ్-రిజిస్ట్రార్ కార్యాలయంలో నమోదైన లీజు ఒప్పందం మరియు ₹50,000 నెలవారీ అద్దె వివరాలు రికార్డ్ చేయబడ్డాయి.\n"
                        f"• 18 నెలల పెండింగ్ అద్దె ₹9,00,000 వసూలు మరియు ఖాళీ చేయించేందుకు చట్టపరమైన నోటీసు సిద్ధంగా ఉంది.\n\n"
                        f"తదుపరి విచారణ తేదీ: {in_three_weeks.isoformat()}.\n\n"
                        f"— CaseSaathi Advocate Office"
                    ),
                    status=UpdateStatus.DRAFT,
                ),
            ]
        )

    # Backfill 12-part structured snapshots onto seeded briefs if absent
    for b_id, snap_payload in (
        (BRIEF_1_ID, _BRIEF_1_STRUCTURED_SNAPSHOT),
        (BRIEF_2_ID, _BRIEF_2_STRUCTURED_SNAPSHOT),
    ):
        b_res = await session.execute(select(Brief).where(Brief.id == b_id))
        brief_row = b_res.scalar_one_or_none()
        if brief_row is not None and brief_row.structured_snapshot is None:
            brief_row.summary_status = "confirmed"
            brief_row.confirmed_by = USER_SHARMA_ID
            brief_row.confirmed_at = brief_row.confirmed_at or (now_utc - timedelta(days=5))
            brief_row.structured_snapshot = snap_payload

    # Sample Generated Legal Documents (Step 5)
    gdoc_count_res = await session.execute(select(func.count()).select_from(GeneratedDocument))
    if gdoc_count_res.scalar() == 0:
        session.add_all(
            [
                GeneratedDocument(
                    id=LEGAL_DOC_1_ID,
                    case_id=CASE_PATIL_ID,
                    brief_id=BRIEF_1_ID,
                    doc_type="legal_notice",
                    title="LEGAL NOTICE DRAFT — Re: Patil vs. Deshmukh Encroachment",
                    content=(
                        "LEGAL NOTICE\n"
                        "Date: Current Office Record | Ref: RCS/2026/412\n"
                        "============================================================\n"
                        "THROUGH REGISTERED A.D. / SPEED POST\n\n"
                        "To,\nMr. Deshmukh\n[FULL POSTAL ADDRESS TO BE CONFIRMED]\n\n"
                        "Subject: Cease and Desist & Removal of Unauthorized Encroachment (Approx. 500 sq. ft.) "
                        "at Survey No. 48/2, Kothrud, Pune\n\n"
                        "Sir,\n\n"
                        "Under instructions from my client Shri Ramesh Patil, registered owner of 2.5 acres of land "
                        "at Kothrud, Pune under Sale Deed No. HVL4/2015/8842 dated 14 May 2015, I state as follows:\n\n"
                        "1. That in 2021, you unlawfully demolished our client's eastern boundary wall and encroached "
                        "upon approximately 500 sq. ft. of land by commencing unauthorized construction.\n"
                        "2. That my client lodged FIR No. 234/2021 at Kothrud Police Station, pursuant to which a police "
                        "spot panchnama in March 2022 confirmed fresh unauthorized construction.\n\n"
                        "DEMAND:\n"
                        "You are hereby called upon within 15 days to halt all construction, remove the encroaching structure, "
                        "and restore peaceful possession, failing which our client shall press full permanent injunction and "
                        "damages before the Hon'ble Pune Civil Court at your risk and costs.\n\n"
                        "Yours faithfully,\nAdv. Priya Sharma"
                    ),
                    missing_placeholders=[
                        "Defendant's full residential/office postal address",
                        "Certified 7/12 utara exhibit reference from Kothrud Tehsildar",
                    ],
                    status="finalized",
                    created_by=USER_SHARMA_ID,
                ),
                GeneratedDocument(
                    id=LEGAL_DOC_2_ID,
                    case_id=CASE_REDDY_ID,
                    brief_id=BRIEF_2_ID,
                    doc_type="legal_notice",
                    title="SECTION 106 TPA LEGAL NOTICE DRAFT — Re: Reddy vs. Rao",
                    content=(
                        "STATUTORY NOTICE UNDER SECTION 106 OF THE TRANSFER OF PROPERTY ACT, 1882\n"
                        "Ref: OS/2026/189 | Court: Hyderabad City Civil Court\n"
                        "============================================================\n"
                        "To,\nMr. Rao\n[TENANT SERVICE ADDRESS TO BE CONFIRMED]\n\n"
                        "Subject: Termination of Commercial Lease & Demand for Rs. 9,00,000 Rent Arrears\n\n"
                        "Sir,\n\n"
                        "On behalf of my client Shri Srinivas Reddy (Lessor), take notice that under the Registered Lease "
                        "Deed (2020, SRO Banjara Hills), monthly rent is fixed at Rs. 50,000 and subleasing is expressly barred:\n\n"
                        "1. You have defaulted on monthly rent for 18 consecutive months since 2024, amounting to Rs. 9,00,000.\n"
                        "2. You have further breached Clause 7 by unauthorizedly subleasing the premises to a garments shop.\n\n"
                        "DEMAND:\n"
                        "Within 15 days of receipt of this notice, clear total arrears of Rs. 9,00,000 and deliver vacant, "
                        "peaceful possession of the Banjara Hills premises.\n\n"
                        "Yours faithfully,\n[ADVOCATE SIGNATURE & ENROLMENT NO.]"
                    ),
                    missing_placeholders=[
                        "RPAD dispatch number & service address",
                        "Sub-lessee garments shop trade name",
                    ],
                    status="draft",
                    created_by=USER_SHARMA_ID,
                ),
            ]
        )


async def _roll_forward_dates(session: AsyncSession, today: date) -> None:
    """A demo database that has been running for weeks must not show a "next hearing" or a due task in the past.
    Dates of the four sample cases that are still open but already behind us move forward by whole weeks (same weekday)."""
    from models import Case as _Case

    def roll(d: date | None) -> date | None:
        if d is None or d >= today:
            return d
        return d + timedelta(weeks=((today - d).days + 6) // 7)

    sample_ids = [CASE_PATIL_ID, CASE_REDDY_ID, CASE_JOSHI_ID, CASE_MEHTA_ID]
    for case in (await session.execute(select(_Case).where(_Case.id.in_(sample_ids)))).scalars().all():
        case.next_hearing_date = roll(case.next_hearing_date)
    for h in (await session.execute(select(Hearing).where(Hearing.case_id.in_(sample_ids), Hearing.status == HearingStatus.SCHEDULED))).scalars().all():
        h.hearing_date = roll(h.hearing_date)
    for t in (await session.execute(select(Task).where(Task.case_id.in_(sample_ids), Task.status != TaskStatus.COMPLETED))).scalars().all():
        t.due_date = roll(t.due_date)
    await session.commit()


async def run_seed(session: AsyncSession) -> None:
    """Idempotently seed all demo data and backfill updates for existing databases."""
    now_utc = datetime.now(timezone.utc)
    today = date.today()
    two_weeks_ago = now_utc - timedelta(days=14)
    one_week_ago = now_utc - timedelta(days=7)
    yesterday = today - timedelta(days=1)
    in_one_week = today + timedelta(days=7)
    in_two_weeks = today + timedelta(days=14)
    in_three_weeks = today + timedelta(days=21)
    three_weeks_ago = today - timedelta(days=21)

    result = await session.execute(select(func.count()).select_from(User))
    if result.scalar() > 0:
        # Backfill unique phone numbers, Junior Advocate assignment on Case 2, and full tab records
        demo_phones = {
            USER_SHARMA_ID: "+919820000001",
            USER_VERMA_ID: "+919820000002",
            USER_NAIR_ID: "+919820000003",
        }
        for uid, phone_val in demo_phones.items():
            u_res = await session.execute(select(User).where(User.id == uid))
            u = u_res.scalar_one_or_none()
            if u and not u.phone:
                u.phone = phone_val

        # Ensure Junior Advocate is on Case 2 so Sr & Jr both have all seeded cases
        part_res = await session.execute(
            select(CaseParticipant).where(
                CaseParticipant.case_id == CASE_REDDY_ID,
                CaseParticipant.user_id == USER_VERMA_ID,
            )
        )
        if part_res.scalar_one_or_none() is None:
            case_res = await session.execute(select(Case).where(Case.id == CASE_REDDY_ID))
            if case_res.scalar_one_or_none() is not None:
                session.add(
                    CaseParticipant(
                        case_id=CASE_REDDY_ID,
                        user_id=USER_VERMA_ID,
                        role="assisting_advocate",
                    )
                )

        await _seed_documents_handovers_updates(session, now_utc, in_two_weeks, in_three_weeks)
        await session.commit()
        await seed_extra_cases(session)
        await _roll_forward_dates(session, today)
        print("  ✓ Existing database verified & demo records synced")
        return

    hashed_pw = hash_password("demo123")

    # ── 1. Users (distinct emails & phone numbers) ─────

    users = [
        User(
            id=USER_SHARMA_ID,
            email="adv.sharma@casesaathi.in",
            phone="+919820000001",
            password_hash=hashed_pw,
            full_name="Adv. Priya Sharma",
            role=UserRole.SENIOR_ADVOCATE,
            preferred_language="hi",
        ),
        User(
            id=USER_VERMA_ID,
            email="jr.verma@casesaathi.in",
            phone="+919820000002",
            password_hash=hashed_pw,
            full_name="Adv. Rahul Verma",
            role=UserRole.JUNIOR_ADVOCATE,
            preferred_language="en",
        ),
        User(
            id=USER_NAIR_ID,
            email="clerk.nair@casesaathi.in",
            phone="+919820000003",
            password_hash=hashed_pw,
            full_name="Anjali Nair",
            role=UserRole.PARALEGAL,
            preferred_language="en",
        ),
    ]
    session.add_all(users)
    await session.flush()

    # ── 2. Clients ─────────────────────────────────────

    clients = [
        Client(
            id=CLIENT_PATIL_ID,
            name="Ramesh Patil",
            language="hi",
            phone="+91-9876543210",
            email="ramesh.patil@example.com",
            address="Flat 302, Shanti Nagar, Kothrud, Pune 411038",
        ),
        Client(
            id=CLIENT_REDDY_ID,
            name="Srinivas Reddy",
            language="te",
            phone="+91-9123456780",
            email="srinivas.reddy@example.com",
            address="12-1-45, Banjara Hills, Hyderabad 500034",
        ),
    ]
    session.add_all(clients)
    await session.flush()

    # ── 3. Cases ───────────────────────────────────────

    cases = [
        Case(
            id=CASE_PATIL_ID,
            case_number="RCS/2026/412",
            title="Patil vs. Deshmukh — Land Encroachment Dispute",
            court="Pune Civil Court, 3rd Joint Civil Judge Senior Division",
            judge="Hon'ble Judge S.M. Kulkarni",
            case_type="Civil — Land Encroachment & Permanent Injunction",
            status=CaseStatus.ACTIVE,
            language="hi",
            client_id=CLIENT_PATIL_ID,
            next_hearing_date=in_two_weeks,
        ),
        Case(
            id=CASE_REDDY_ID,
            case_number="OS/2026/189",
            title="Reddy vs. Rao — Commercial Lease Violation & Rent Recovery",
            court="Hyderabad City Civil Court, IV Additional Chief Judge",
            judge="Hon'ble Judge K. Venkataraman",
            case_type="Civil — Commercial Lease & Eviction",
            status=CaseStatus.ACTIVE,
            language="te",
            client_id=CLIENT_REDDY_ID,
            next_hearing_date=in_three_weeks,
        ),
    ]
    session.add_all(cases)
    await session.flush()

    # ── 4. Case Participants (Both Sr & Jr on ALL cases)

    participants = [
        CaseParticipant(case_id=CASE_PATIL_ID, user_id=USER_SHARMA_ID, role="lead_advocate"),
        CaseParticipant(case_id=CASE_PATIL_ID, user_id=USER_VERMA_ID, role="assisting_advocate"),
        CaseParticipant(case_id=CASE_PATIL_ID, user_id=USER_NAIR_ID, role="paralegal"),
        CaseParticipant(case_id=CASE_REDDY_ID, user_id=USER_SHARMA_ID, role="lead_advocate"),
        CaseParticipant(case_id=CASE_REDDY_ID, user_id=USER_VERMA_ID, role="assisting_advocate"),
        CaseParticipant(case_id=CASE_REDDY_ID, user_id=USER_NAIR_ID, role="paralegal"),
    ]
    session.add_all(participants)
    await session.flush()

    # ── 5. Consultations (completed) ───────────────────

    consultations = [
        Consultation(
            id=CONSULT_1_ID,
            case_id=CASE_PATIL_ID,
            advocate_id=USER_SHARMA_ID,
            session_type=ConsultationType.FULL_RECORDING,
            consent_status=ConsentStatus.GRANTED,
            consent_language="hi",
            consent_timestamp_utc=two_weeks_ago,
            status=ConsultationStatus.COMPLETED,
            started_at=two_weeks_ago,
            ended_at=two_weeks_ago + timedelta(minutes=12),
        ),
        Consultation(
            id=CONSULT_2_ID,
            case_id=CASE_REDDY_ID,
            advocate_id=USER_SHARMA_ID,
            session_type=ConsultationType.FULL_RECORDING,
            consent_status=ConsentStatus.GRANTED,
            consent_language="te",
            consent_timestamp_utc=one_week_ago,
            status=ConsultationStatus.COMPLETED,
            started_at=one_week_ago,
            ended_at=one_week_ago + timedelta(minutes=8),
        ),
    ]
    session.add_all(consultations)
    await session.flush()

    # ── 6. Transcript Segments (with pgvector embeddings)

    patil_rows = [
        (0, "seg_01", "Client", "HI-EN",
         "Sir, 2021 mein Deshmukh ne hamare zameen pe encroachment kiya hai. Hum Pune Civil Court mein case file karna chahte hain.",
         "Sir, in 2021 Deshmukh encroached on our land. We want to file a case in Pune Civil Court.",
         0.0, 8.5, 0.94, 28.5),
        (1, "seg_02", "Advocate", "HI-EN",
         "Aapke paas 7/12 utara hai? Land records dikhayiye.",
         "Do you have the 7/12 extract? Show me the land records.",
         9.0, 14.0, 0.97, 32.0),
        (2, "seg_03", "Client", "HI-EN",
         "7/12 utara abhi mere paas nahi hai, lekin sale deed hai 2015 ka. Ramesh Patil naam se registered hai. Total area 2.5 acre hai.",
         "I don't have the 7/12 extract right now, but I have the sale deed from 2015. It's registered in the name of Ramesh Patil. Total area is 2.5 acres.",
         15.0, 28.0, 0.92, 26.0),
        (3, "seg_04", "Advocate", "EN",
         "I see. We need to get the 7/12 extract from the tehsildar's office. Without that, our case for encroachment will be weak. How much area has been encroached?",
         "I see. We need to get the 7/12 extract from the tehsildar's office. Without that, our case for encroachment will be weak. How much area has been encroached?",
         29.0, 42.0, 0.98, 35.0),
        (4, "seg_05", "Client", "HI-EN",
         "Sir, Deshmukh ne boundary wall todkar apna construction shuru kar diya hai. Lagbhag 500 square feet area pe kabza kar liya hai. Panchnama bhi karwaya tha police se March 2022 mein.",
         "Sir, Deshmukh broke the boundary wall and started his construction. He has occupied about 500 square feet of area. We also got a panchnama done by the police in March 2022.",
         43.0, 58.0, 0.91, 24.0),
        (5, "seg_06", "Advocate", "HI-EN",
         "Panchnama ki copy hai? Aur FIR file ki thi?",
         "Do you have a copy of the panchnama? And did you file an FIR?",
         59.0, 64.0, 0.96, 30.0),
        (6, "seg_07", "Client", "HI",
         "Haan sir, FIR number 234/2021 hai, Kothrud police station mein file ki thi. Panchnama ki copy mere paas hai.",
         "Yes sir, the FIR number is 234/2021, it was filed at Kothrud police station. I have a copy of the panchnama.",
         65.0, 76.0, 0.93, 27.0),
        (7, "seg_08", "Advocate", "EN",
         "Good. We'll file for a stay order and permanent injunction. The encroachment area needs to be surveyed by a government-approved surveyor. I'll also check if we can claim damages under the BNS provisions.",
         "Good. We'll file for a stay order and permanent injunction. The encroachment area needs to be surveyed by a government-approved surveyor. I'll also check if we can claim damages under the BNS provisions.",
         77.0, 95.0, 0.97, 34.0),
    ]

    reddy_rows = [
        (0, "seg_01", "Client", "TE-EN",
         "Sir, Rao garu nannu commercial lease agreement violate chesaru. 2024 nundi rent pay cheyatle. Naa property Banjara Hills lo undi.",
         "Sir, Mr. Rao has violated the commercial lease agreement. He hasn't been paying rent since 2024. My property is in Banjara Hills.",
         0.0, 12.0, 0.90, 25.0),
        (1, "seg_02", "Advocate", "TE-EN",
         "Lease agreement copy undi mee daggara? Registration details cheppandi.",
         "Do you have a copy of the lease agreement? Tell me the registration details.",
         13.0, 20.0, 0.95, 30.0),
        (2, "seg_03", "Client", "TE-EN",
         "Agreement registered chesamu 2020 lo, Sub-Registrar Banjara Hills office lo. Monthly rent 50,000 rupees fix chesamu. Last 18 months ga pay cheyaledu. Total 9 lakhs pending undi sir.",
         "We registered the agreement in 2020, at the Sub-Registrar Banjara Hills office. Monthly rent was fixed at 50,000 rupees. He hasn't paid for the last 18 months. Total 9 lakhs is pending sir.",
         21.0, 38.0, 0.89, 23.0),
        (3, "seg_04", "Advocate", "EN",
         "We need to issue a legal notice first under the Transfer of Property Act, Section 106. After that, we'll file for eviction and recovery of the outstanding rent amount.",
         "We need to issue a legal notice first under the Transfer of Property Act, Section 106. After that, we'll file for eviction and recovery of the outstanding rent amount.",
         39.0, 52.0, 0.97, 33.0),
        (4, "seg_05", "Client", "TE-EN",
         "Sir, Rao garu property sublease kuda chesaru without permission. Oka garments shop ki ichesaru. Lease agreement lo sublease prohibited ani clearly mention chesamu.",
         "Sir, Mr. Rao has also subleased the property without permission. He gave it to a garments shop. In the lease agreement, we clearly mentioned that sublease is prohibited.",
         53.0, 68.0, 0.88, 22.0),
    ]

    all_segments = []
    for consult_id, rows in ((CONSULT_1_ID, patil_rows), (CONSULT_2_ID, reddy_rows)):
        for idx, sid, spk, lang, orig, trans, st, et, conf, snr in rows:
            all_segments.append(
                TranscriptSegment(
                    consultation_id=consult_id,
                    segment_index=idx,
                    source_segment_id=sid,
                    speaker=spk,
                    language=lang,
                    original_text=orig,
                    translated_text=trans,
                    start_time=st,
                    end_time=et,
                    confidence=conf,
                    snr_db=snr,
                    embedding=deterministic_embedding(trans),
                )
            )
    session.add_all(all_segments)
    await session.flush()

    # ── 7. Briefs ──────────────────────────────────────

    briefs = [
        Brief(
            id=BRIEF_1_ID,
            case_id=CASE_PATIL_ID,
            consultation_id=CONSULT_1_ID,
            summary=(
                "Client Ramesh Patil seeks legal remedy against Deshmukh for encroachment on his "
                "2.5-acre land in Pune. Deshmukh allegedly broke the boundary wall and constructed "
                "on approximately 500 sq ft of Patil's land in 2021. Client has sale deed (2015), "
                "police panchnama (March 2022), and FIR (234/2021, Kothrud PS). Advocate plans to "
                "file for stay order and permanent injunction. Key missing document: 7/12 utara "
                "from tehsildar's office."
            ),
            summary_status="confirmed",
            confirmed_by=USER_SHARMA_ID,
            confirmed_at=two_weeks_ago + timedelta(minutes=30),
            structured_snapshot=_BRIEF_1_STRUCTURED_SNAPSHOT,
            parties=[
                "Ramesh Patil (Plaintiff / Land Owner)",
                "Deshmukh (Defendant / Alleged Encroacher)",
            ],
            missing_documents=[
                "7/12 Utara (land extract) from tehsildar's office",
                "Government-approved surveyor report of encroached area",
                "Copy of original boundary wall construction plan",
            ],
            missing_information=[
                "Exact area mentioned in the original sale deed",
                "Whether Deshmukh has any counter-claim or prior agreement",
                "Current status of FIR 234/2021 investigation",
            ],
            follow_up_questions=[
                "Is there any existing boundary demarcation or survey map?",
                "Has Deshmukh been served any prior notice?",
                "Are there any witnesses to the encroachment?",
                "What is the current market value of the encroached area?",
            ],
            suggested_tasks=[
                "Obtain 7/12 extract from tehsildar's office",
                "File application for stay order in Pune Civil Court",
                "Arrange government-approved surveyor for encroachment area survey",
                "Collect certified copy of FIR 234/2021 and panchnama",
            ],
        ),
        Brief(
            id=BRIEF_2_ID,
            case_id=CASE_REDDY_ID,
            consultation_id=CONSULT_2_ID,
            summary=(
                "Client Srinivas Reddy seeks eviction and rent recovery against Rao for violating "
                "commercial lease agreement. Property in Banjara Hills, Hyderabad. Agreement "
                "registered in 2020 at Sub-Registrar Banjara Hills. Monthly rent of ₹50,000 unpaid "
                "for 18 months (total ₹9 lakhs). Additionally, Rao subleased the property to a "
                "garments shop without permission, violating the sublease prohibition clause."
            ),
            summary_status="confirmed",
            confirmed_by=USER_SHARMA_ID,
            confirmed_at=one_week_ago + timedelta(minutes=25),
            structured_snapshot=_BRIEF_2_STRUCTURED_SNAPSHOT,
            parties=[
                "Srinivas Reddy (Plaintiff / Landlord)",
                "Rao (Defendant / Tenant)",
            ],
            missing_documents=[
                "Bank statements showing last rent payment date",
                "Photographs and witness affidavit of unauthorized sublease",
            ],
            missing_information=[
                "Sublessee's details and sublease terms",
                "Lock-in period details in the lease agreement",
            ],
            follow_up_questions=[
                "Do you have correspondence showing rent demands to Rao?",
                "Has any legal notice been issued previously?",
                "What is the lock-in period in the lease agreement?",
                "Is the garments shop still operating on the premises?",
            ],
            suggested_tasks=[
                "Issue legal notice under Section 106, Transfer of Property Act",
                "Gather evidence of unauthorized sublease",
                "Calculate total outstanding rent with applicable interest",
                "File suit for eviction and rent recovery in Hyderabad City Civil Court",
            ],
        ),
    ]
    session.add_all(briefs)
    await session.flush()

    # ── 8. Case Facts (mix of verified & unverified on BOTH cases)

    patil_facts = [
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.PARTY,
            statement="Ramesh Patil is the plaintiff and registered owner of the disputed 2.5-acre land in Kothrud, Pune",
            source_segment_id="seg_03", start_time=15.0, end_time=28.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=two_weeks_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.PARTY,
            statement="Deshmukh is the defendant who allegedly encroached on Patil's land",
            source_segment_id="seg_01", start_time=0.0, end_time=8.5,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=two_weeks_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.FACT,
            statement="Encroachment occurred in 2021 when Deshmukh broke the boundary wall",
            source_segment_id="seg_01", start_time=0.0, end_time=8.5,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=two_weeks_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.EVIDENCE,
            statement="Sale deed from 2015 registered in the name of Ramesh Patil for 2.5 acres total area",
            source_segment_id="seg_03", start_time=15.0, end_time=28.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        ),
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.FACT,
            statement="Deshmukh broke the boundary wall and started construction, occupying approximately 500 square feet of Patil's land",
            source_segment_id="seg_05", start_time=43.0, end_time=58.0,
            confidence=ConfidenceLevel.MEDIUM, needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        ),
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.EVIDENCE,
            statement="Panchnama conducted by police in March 2022 documenting the encroachment",
            source_segment_id="seg_05", start_time=43.0, end_time=58.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=two_weeks_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.EVIDENCE,
            statement="FIR number 234/2021 filed at Kothrud police station",
            source_segment_id="seg_07", start_time=65.0, end_time=76.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=two_weeks_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_PATIL_ID, brief_id=BRIEF_1_ID,
            category=FactCategory.CLAIM,
            statement="Requesting stay order and permanent injunction against further encroachment, with potential damages claim under BNS",
            source_segment_id="seg_08", start_time=77.0, end_time=95.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=False,
            verification_status=VerificationStatus.UNVERIFIED,
        ),
    ]

    reddy_facts = [
        CaseFact(
            case_id=CASE_REDDY_ID, brief_id=BRIEF_2_ID,
            category=FactCategory.PARTY,
            statement="Srinivas Reddy is the plaintiff and landlord of the commercial property in Banjara Hills, Hyderabad",
            source_segment_id="seg_01", start_time=0.0, end_time=12.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=one_week_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_REDDY_ID, brief_id=BRIEF_2_ID,
            category=FactCategory.PARTY,
            statement="Rao is the defendant and tenant who violated the commercial lease agreement",
            source_segment_id="seg_01", start_time=0.0, end_time=12.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=one_week_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_REDDY_ID, brief_id=BRIEF_2_ID,
            category=FactCategory.EVIDENCE,
            statement="Commercial lease agreement registered in 2020 at Sub-Registrar Banjara Hills office with monthly rent of ₹50,000",
            source_segment_id="seg_03", start_time=21.0, end_time=38.0,
            confidence=ConfidenceLevel.HIGH, needs_verification=True,
            verification_status=VerificationStatus.VERIFIED,
            verified_by=USER_SHARMA_ID, verified_at=one_week_ago + timedelta(hours=1),
        ),
        CaseFact(
            case_id=CASE_REDDY_ID, brief_id=BRIEF_2_ID,
            category=FactCategory.FACT,
            statement="Rent unpaid for last 18 months — total outstanding amount is ₹9,00,000 (9 lakhs)",
            source_segment_id="seg_03", start_time=21.0, end_time=38.0,
            confidence=ConfidenceLevel.MEDIUM, needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        ),
        CaseFact(
            case_id=CASE_REDDY_ID, brief_id=BRIEF_2_ID,
            category=FactCategory.FACT,
            statement="Rao subleased the property to a garments shop without permission, violating the sublease prohibition clause",
            source_segment_id="seg_05", start_time=53.0, end_time=68.0,
            confidence=ConfidenceLevel.MEDIUM, needs_verification=True,
            verification_status=VerificationStatus.UNVERIFIED,
        ),
    ]

    session.add_all(patil_facts + reddy_facts)
    await session.flush()

    # ── 9. Timeline Events ─────────────────────────────

    timeline_events = [
        TimelineEvent(
            case_id=CASE_PATIL_ID,
            date_text="2015",
            event_date=date(2015, 1, 1),
            description="Sale deed registered in the name of Ramesh Patil for 2.5 acres in Kothrud, Pune",
            is_approximate=True,
            source_segment_id="seg_03",
            source_type="consultation",
        ),
        TimelineEvent(
            case_id=CASE_PATIL_ID,
            date_text="2021",
            event_date=date(2021, 1, 1),
            description="Deshmukh encroached on Patil's land by breaking the boundary wall and starting construction",
            is_approximate=True,
            source_segment_id="seg_01",
            source_type="consultation",
        ),
        TimelineEvent(
            case_id=CASE_PATIL_ID,
            date_text="2021",
            event_date=date(2021, 6, 15),
            description="FIR 234/2021 filed at Kothrud police station regarding the encroachment",
            is_approximate=True,
            source_segment_id="seg_07",
            source_type="consultation",
        ),
        TimelineEvent(
            case_id=CASE_PATIL_ID,
            date_text="March 2022",
            event_date=date(2022, 3, 15),
            description="Panchnama conducted by police documenting the encroachment on 500 sq ft area",
            is_approximate=False,
            source_segment_id="seg_05",
            source_type="consultation",
        ),
        TimelineEvent(
            case_id=CASE_PATIL_ID,
            date_text=str(three_weeks_ago),
            event_date=three_weeks_ago,
            description="Previous hearing: Court directed both parties to submit written statements within two weeks",
            is_approximate=False,
            source_type="hearing",
        ),
        TimelineEvent(
            case_id=CASE_REDDY_ID,
            date_text="2020",
            event_date=date(2020, 1, 1),
            description="Commercial lease agreement registered at Sub-Registrar Banjara Hills with monthly rent ₹50,000",
            is_approximate=True,
            source_segment_id="seg_03",
            source_type="consultation",
        ),
        TimelineEvent(
            case_id=CASE_REDDY_ID,
            date_text="2024",
            event_date=date(2024, 1, 1),
            description="Rao stopped paying rent on the commercial lease",
            is_approximate=True,
            source_segment_id="seg_01",
            source_type="consultation",
        ),
        TimelineEvent(
            case_id=CASE_REDDY_ID,
            date_text=str(two_weeks_ago.date()),
            event_date=two_weeks_ago.date(),
            description="Admission hearing: Court issued notice to Defendant Rao and directed filing of registered lease deed",
            is_approximate=False,
            source_type="hearing",
        ),
    ]
    session.add_all(timeline_events)
    await session.flush()

    # ── 10. Hearings ───────────────────────────────────

    hearings = [
        Hearing(
            id=HEARING_1_PAST,
            case_id=CASE_PATIL_ID,
            hearing_date=three_weeks_ago,
            court_directions=[
                "Both parties to submit written statements within two weeks",
                "Plaintiff to produce 7/12 extract and survey report",
                "Next date to be fixed for arguments on injunction application",
            ],
            next_hearing_date=in_two_weeks,
            orders_passed="Interim order: Status quo to be maintained on the disputed property until further orders",
            arguments_made=[
                "Plaintiff argued for urgent stay order citing ongoing construction",
                "Defendant's counsel sought time to file written statement",
            ],
            pending_tasks=[
                "Submit written statement",
                "Produce 7/12 extract",
                "Obtain surveyor report",
            ],
            status=HearingStatus.COMPLETED,
            notes="Judge was receptive to the stay application. Defendant's counsel appeared unprepared.",
        ),
        Hearing(
            id=HEARING_1_NEXT,
            case_id=CASE_PATIL_ID,
            hearing_date=in_two_weeks,
            status=HearingStatus.SCHEDULED,
            notes="Arguments on injunction application. Ensure 7/12 extract and survey report are ready.",
        ),
        Hearing(
            id=HEARING_2_PAST,
            case_id=CASE_REDDY_ID,
            hearing_date=two_weeks_ago.date(),
            court_directions=[
                "Issue summons to Defendant Rao",
                "Plaintiff to file original registered lease deed and rent ledger",
            ],
            next_hearing_date=in_three_weeks,
            orders_passed="Notice issued to Defendant returnable in 3 weeks",
            arguments_made=[
                "Plaintiff submitted prima facie proof of 18 months rent default and unauthorized sublease",
            ],
            pending_tasks=[
                "Serve notice & file affidavit of service",
            ],
            status=HearingStatus.COMPLETED,
            notes="Summons ordered via court process server and RPAD.",
        ),
        Hearing(
            id=HEARING_2_NEXT,
            case_id=CASE_REDDY_ID,
            hearing_date=in_three_weeks,
            status=HearingStatus.SCHEDULED,
            notes="Defendant appearance and filing of written statement.",
        ),
    ]
    session.add_all(hearings)
    await session.flush()

    # ── 11. Tasks ──────────────────────────────────────

    tasks = [
        Task(
            case_id=CASE_PATIL_ID,
            title="Obtain 7/12 extract from tehsildar's office",
            description="Visit tehsildar's office in Kothrud, Pune to obtain the 7/12 utara for the disputed land.",
            assigned_to=USER_NAIR_ID,
            due_date=yesterday,
            status=TaskStatus.PENDING,
            priority=TaskPriority.HIGH,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=True,
        ),
        Task(
            case_id=CASE_PATIL_ID,
            title="File application for stay order in Pune Civil Court",
            description="Draft and file the stay order application citing the interim status quo order.",
            assigned_to=USER_VERMA_ID,
            due_date=in_one_week,
            status=TaskStatus.IN_PROGRESS,
            priority=TaskPriority.HIGH,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=True,
        ),
        Task(
            case_id=CASE_PATIL_ID,
            title="Arrange government-approved surveyor for encroachment area survey",
            description="Needed to measure the encroached area; the client will arrange access to the land.",
            assigned_to=USER_VERMA_ID,
            due_date=in_two_weeks,
            status=TaskStatus.PENDING,
            priority=TaskPriority.MEDIUM,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=False,
        ),
        Task(
            case_id=CASE_REDDY_ID,
            title="Issue legal notice under Section 106, Transfer of Property Act",
            description="Draft and send legal notice to Rao demanding ₹9 lakhs outstanding rent.",
            assigned_to=USER_VERMA_ID,
            due_date=in_one_week,
            status=TaskStatus.PENDING,
            priority=TaskPriority.HIGH,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=True,
        ),
        Task(
            case_id=CASE_REDDY_ID,
            title="Gather evidence of unauthorized sublease to garments shop",
            description="Collect photographs of the garments shop operating at the premises.",
            assigned_to=USER_NAIR_ID,
            due_date=in_two_weeks,
            status=TaskStatus.PENDING,
            priority=TaskPriority.MEDIUM,
            source=TaskSource.AI_SUGGESTED,
            ai_confirmed=False,
        ),
    ]
    session.add_all(tasks)
    await session.flush()

    # ── 12. Documents, Handovers & Client Updates ──────

    await _seed_documents_handovers_updates(
        session, now_utc, in_two_weeks, in_three_weeks
    )

    # ── 13. Audit Logs ─────────────────────────────────

    audit_logs = [
        AuditLog(
            user_id=USER_SHARMA_ID,
            case_id=CASE_PATIL_ID,
            action="case_created",
            details={"case_number": "RCS/2026/412"},
        ),
        AuditLog(
            user_id=USER_SHARMA_ID,
            case_id=CASE_PATIL_ID,
            action="consultation_completed",
            details={"consultation_id": str(CONSULT_1_ID), "duration_minutes": 12},
        ),
        AuditLog(
            user_id=USER_SHARMA_ID,
            case_id=CASE_PATIL_ID,
            action="facts_verified",
            details={"verified_count": 5, "total_extracted": 8},
        ),
        AuditLog(
            user_id=USER_SHARMA_ID,
            case_id=CASE_PATIL_ID,
            action="handover_released",
            details={"handover_id": str(HANDOVER_1_ID), "junior_id": str(USER_VERMA_ID)},
        ),
        AuditLog(
            user_id=USER_SHARMA_ID,
            case_id=CASE_REDDY_ID,
            action="case_created",
            details={"case_number": "OS/2026/189"},
        ),
        AuditLog(
            user_id=USER_SHARMA_ID,
            case_id=CASE_REDDY_ID,
            action="consultation_completed",
            details={"consultation_id": str(CONSULT_2_ID), "duration_minutes": 8},
        ),
    ]
    session.add_all(audit_logs)
    await session.commit()

    # Extra cases that deliberately share vocabulary with the two above (isolation checks).
    await seed_extra_cases(session)

    print("  ✓ Seed data inserted successfully")
    print("    → Sr Advocate (adv.sharma@casesaathi.in) & Jr Advocate (jr.verma@casesaathi.in) assigned to all cases")
    print("    → Documents, Handovers, Client Updates, Timeline, Hearings & Tasks populated")
