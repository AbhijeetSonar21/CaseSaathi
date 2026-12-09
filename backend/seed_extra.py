"""
CaseSaathi extra demo cases.

Two additional cases that DELIBERATELY share vocabulary with the original two
(Patil land encroachment in Pune, Reddy commercial lease in Hyderabad) while
using different names, cities, dates and amounts. They exist so that any
cross-case leakage in search, Q&A, summaries or voice-command matching shows up:

  * Joshi vs. Kulkarni, Nashik: a second plot-encroachment case (7/12 extract,
    sale deed, FIR, panchnama, legal notice, injunction). The opposing party shares
    a surname with the judge of the Pune case.
  * Mehta vs. Mehta, Mumbai: a matrimonial case (divorce, maintenance, custody)
    that still talks about rent, a flat, a legal notice and a reply.

Everything is idempotent: each case is created only when its fixed id is missing.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    Brief,
    Case,
    CaseFact,
    CaseParticipant,
    CaseStatus,
    Client,
    ClientUpdate,
    ConfidenceLevel,
    ConsentStatus,
    Consultation,
    ConsultationStatus,
    ConsultationType,
    Document,
    DocumentChunk,
    FactCategory,
    Handover,
    HandoverStatus,
    Hearing,
    HearingStatus,
    Task,
    TaskPriority,
    TaskSource,
    TaskStatus,
    TimelineEvent,
    TranscriptSegment,
    UpdateStatus,
    VerificationStatus,
)
from providers.llm import deterministic_embedding
from storage import storage

USER_SHARMA_ID = uuid.UUID("a0000000-0000-0000-0000-000000000001")
USER_VERMA_ID = uuid.UUID("a0000000-0000-0000-0000-000000000002")
USER_NAIR_ID = uuid.UUID("a0000000-0000-0000-0000-000000000003")

CLIENT_JOSHI_ID = uuid.UUID("b0000000-0000-0000-0000-000000000003")
CLIENT_MEHTA_ID = uuid.UUID("b0000000-0000-0000-0000-000000000004")

CASE_JOSHI_ID = uuid.UUID("c0000000-0000-0000-0000-000000000003")
CASE_MEHTA_ID = uuid.UUID("c0000000-0000-0000-0000-000000000004")

CONSULT_3_ID = uuid.UUID("d0000000-0000-0000-0000-000000000003")
CONSULT_4_ID = uuid.UUID("d0000000-0000-0000-0000-000000000004")
CONSULT_5_ID = uuid.UUID("d0000000-0000-0000-0000-000000000005")

BRIEF_3_ID = uuid.UUID("e0000000-0000-0000-0000-000000000003")
BRIEF_4_ID = uuid.UUID("e0000000-0000-0000-0000-000000000004")

HANDOVER_3_ID = uuid.UUID("20000000-0000-0000-0000-000000000003")
HANDOVER_4_ID = uuid.UUID("20000000-0000-0000-0000-000000000004")

DOC_4_ID = uuid.UUID("10000000-0000-0000-0000-000000000004")
DOC_5_ID = uuid.UUID("10000000-0000-0000-0000-000000000005")
DOC_6_ID = uuid.UUID("10000000-0000-0000-0000-000000000006")
DOC_7_ID = uuid.UUID("10000000-0000-0000-0000-000000000007")

UPDATE_3_ID = uuid.UUID("30000000-0000-0000-0000-000000000003")
UPDATE_4_ID = uuid.UUID("30000000-0000-0000-0000-000000000004")


# ── Fixed (absolute) dates so gold answers are stable across runs ──────────────
JOSHI_NEXT_HEARING = date(2027, 1, 18)
JOSHI_LAST_HEARING = date(2026, 11, 20)
MEHTA_NEXT_HEARING = date(2027, 1, 27)
MEHTA_LAST_HEARING = date(2026, 11, 2)


def _build_pdf(pages: list[list[str]]) -> bytes:
    """Create a minimal valid multi-page PDF 1.4 with readable text on every page."""

    def esc(line: str) -> str:
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objs: list[bytes] = []
    n_pages = len(pages)
    # object ids: 1 catalog, 2 pages, 3 font, then per page: page obj, content obj
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n_pages))
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>\nendobj\n".encode("ascii"))
    objs.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    for i, lines in enumerate(pages):
        page_id = 4 + 2 * i
        content_id = page_id + 1
        ops = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
        for idx, line in enumerate(lines):
            ops.append(f"({esc(line)}) Tj" if idx == 0 else f"T* ({esc(line)}) Tj")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1", errors="replace")
        objs.append(
            (
                f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n"
            ).encode("ascii")
        )
        objs.append(
            f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        )
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)


# ═══════════════════════════════════════════════════════
#  CASE DATA
# ═══════════════════════════════════════════════════════

JOSHI_ROWS = [
    (0, "seg_01", "Client", "MR-EN",
     "Namaskar saheb, majhya Gangapur Road, Nashik yethil plot var Prakash Kulkarni ne September 2022 madhe compound wall padun shed bandhla aahe.",
     "Hello sir, in September 2022 Prakash Kulkarni demolished the compound wall on my plot at Gangapur Road, Nashik and built a shed.",
     0.0, 9.0, 0.94, 28.0),
    (1, "seg_02", "Advocate", "MR-EN",
     "Plot cha sale deed ani 7/12 utara tumchyakade aahe ka?",
     "Do you have the sale deed and the 7/12 extract for the plot?",
     9.5, 15.0, 0.97, 32.0),
    (2, "seg_03", "Client", "MR-EN",
     "Ho saheb, sale deed 2018 madhe registered zhale, Nashik Sub-Registrar office 2 madhe, number NSK2/2018/3321. Plot 4,000 square feet cha aahe, Survey No. 112/3. 7/12 utara 3 October 2026 la tehsildar kadun milala.",
     "Yes sir, the sale deed was registered in 2018 at Sub-Registrar office 2, Nashik, number NSK2/2018/3321. The plot is 4,000 square feet, Survey No. 112/3. We received the 7/12 extract from the tehsildar on 3 October 2026.",
     16.0, 30.0, 0.92, 26.0),
    (3, "seg_04", "Advocate", "EN",
     "How much of the plot has Kulkarni occupied with the shed?",
     "How much of the plot has Kulkarni occupied with the shed?",
     31.0, 36.0, 0.98, 35.0),
    (4, "seg_05", "Client", "MR-EN",
     "Jawal jawal 300 square feet. Gangapur police station madhe FIR number 118/2023 nondavli aahe, ani January 2023 madhe revenue officer ne panchnama kela.",
     "About 300 square feet. FIR number 118/2023 is registered at Gangapur police station, and a revenue officer prepared a panchnama in January 2023.",
     37.0, 50.0, 0.91, 24.0),
    (5, "seg_06", "Advocate", "EN",
     "Did you send a legal notice to Kulkarni? What was his response?",
     "Did you send a legal notice to Kulkarni? What was his response?",
     51.0, 56.0, 0.97, 33.0),
    (6, "seg_07", "Client", "MR-EN",
     "Ho, 12 November 2026 la RPAD ne legal notice pathavli, pan ajun reply aala nahi.",
     "Yes, a legal notice was sent by RPAD on 12 November 2026, but there has been no reply yet.",
     57.0, 66.0, 0.93, 27.0),
    (7, "seg_08", "Advocate", "EN",
     "We will seek a permanent injunction and removal of the shed, and claim damages of 2,50,000 rupees for loss of use. I will also request the court to appoint a commissioner to measure the plot, and we should engage a government-approved surveyor.",
     "We will seek a permanent injunction and removal of the shed, and claim damages of 2,50,000 rupees for loss of use. I will also request the court to appoint a commissioner to measure the plot, and we should engage a government-approved surveyor.",
     67.0, 84.0, 0.97, 34.0),
    (8, "seg_09", "Client", "MR-EN",
     "Mala dar mahinyala 8,000 rupaye bhade milale asate, te band zhale aahe.",
     "I used to receive 8,000 rupees rent every month from the plot, which has stopped.",
     85.0, 92.0, 0.9, 25.0),
]

MEHTA_ROWS_1 = [
    (0, "seg_01", "Client", "HI-EN",
     "Namaste sir, meri shaadi 12 February 2018 ko Mumbai mein Rohan Mehta se hui thi. Hamari beti Aanya 6 saal ki hai.",
     "Hello sir, I married Rohan Mehta in Mumbai on 12 February 2018. Our daughter Aanya is 6 years old.",
     0.0, 9.0, 0.94, 28.0),
    (1, "seg_02", "Advocate", "HI-EN",
     "Aap alag kab se rah rahi hain, aur kya wajah hai?",
     "Since when are you living separately, and what is the reason?",
     9.5, 14.0, 0.97, 32.0),
    (2, "seg_03", "Client", "HI-EN",
     "3 August 2024 ko main Thane ka ghar chhodkar Andheri aa gayi. Rohan roz gaali-galoch karta tha aur mere parents se 5 lakh rupaye maangta tha apne business ke liye.",
     "On 3 August 2024 I left the Thane home and moved to Andheri. Rohan used to abuse me daily and demanded 5 lakh rupees from my parents for his business.",
     15.0, 30.0, 0.91, 26.0),
    (3, "seg_04", "Advocate", "EN",
     "We will file for divorce on the ground of cruelty under Section 13(1)(ia) of the Hindu Marriage Act. Do you want maintenance?",
     "We will file for divorce on the ground of cruelty under Section 13(1)(ia) of the Hindu Marriage Act. Do you want maintenance?",
     31.0, 40.0, 0.98, 35.0),
    (4, "seg_05", "Client", "HI-EN",
     "Haan sir. Main Andheri mein 25,000 rupaye kiraya deti hoon. Rohan ki salary lagbhag 1,20,000 rupaye mahina hai. Mujhe 40,000 rupaye mahina maintenance chahiye aur Aanya ki custody.",
     "Yes sir. I pay 25,000 rupees rent in Andheri. Rohan's salary is about 1,20,000 rupees a month. I want 40,000 rupees monthly maintenance and custody of Aanya.",
     41.0, 58.0, 0.92, 25.0),
    (5, "seg_06", "Advocate", "HI-EN",
     "Thane flat ke baare mein batayiye.",
     "Tell me about the Thane flat.",
     59.0, 62.0, 0.96, 31.0),
    (6, "seg_07", "Client", "HI-EN",
     "Flat 402, Sai Heights, Thane 2020 mein 78 lakh mein kharida tha, dono ke naam pe hai. Rohan use bechne ki dhamki de raha hai.",
     "Flat 402, Sai Heights, Thane was bought in 2020 for 78 lakhs, in both our names. Rohan is threatening to sell it.",
     63.0, 76.0, 0.9, 24.0),
    (7, "seg_08", "Advocate", "EN",
     "We will also apply for an injunction restraining him from selling or transferring the flat, and send a legal notice first.",
     "We will also apply for an injunction restraining him from selling or transferring the flat, and send a legal notice first.",
     77.0, 88.0, 0.97, 34.0),
]

MEHTA_ROWS_2 = [
    (0, "seg_01", "Client", "HI-EN",
     "Sir, notice 5 October 2026 ko bheja tha. Rohan ke vakil ne 28 October 2026 ko reply diya, usme likha hai ki meri salary 85,000 hai aur main khud ghar chhodkar gayi.",
     "Sir, the notice was sent on 5 October 2026. Rohan's advocate replied on 28 October 2026, stating that his salary is 85,000 and that I left home on my own.",
     0.0, 12.0, 0.93, 27.0),
    (1, "seg_02", "Advocate", "EN",
     "Understood. At the hearing on 2 November 2026 the court issued notice and referred the parties to mediation. The mediation date is 14 December 2026.",
     "Understood. At the hearing on 2 November 2026 the court issued notice and referred the parties to mediation. The mediation date is 14 December 2026.",
     12.5, 24.0, 0.98, 34.0),
    (2, "seg_03", "Client", "HI-EN",
     "Mediation mein Rohan ke saath jaana mushkil hai, par main aaungi. Aanya ka school fee 18,000 rupaye har quarter hai.",
     "It is difficult to attend mediation with Rohan, but I will come. Aanya's school fee is 18,000 rupees every quarter.",
     24.5, 36.0, 0.9, 25.0),
    (3, "seg_04", "Advocate", "EN",
     "Please bring the marriage certificate, bank statements for the last 12 months, and Aanya's school fee receipts to the next meeting.",
     "Please bring the marriage certificate, bank statements for the last 12 months, and Aanya's school fee receipts to the next meeting.",
     36.5, 47.0, 0.97, 33.0),
]

JOSHI_SNAPSHOT = {
    "summary_sections": {
        "narrative_summary": (
            "Client Sunita Joshi owns a 4,000 sq ft plot (Survey No. 112/3) at Gangapur Road, Nashik under a registered 2018 "
            "sale deed (NSK2/2018/3321). In September 2022 Prakash Kulkarni demolished the compound wall and built a shed "
            "over about 300 sq ft. FIR No. 118/2023 was registered at Gangapur police station and a revenue panchnama was "
            "prepared in January 2023. A legal notice was sent by RPAD on 12 November 2026 and no reply has been received. "
            "The advocate will seek a permanent injunction, removal of the shed and damages of Rs. 2,50,000, and will ask the "
            "court to appoint a commissioner for measurement. The 7/12 extract was received on 3 October 2026; a "
            "government-approved surveyor has not yet been engaged."
        ),
        "background": "Civil suit RCS/2026/233 before Nashik District Court concerning encroachment on a plot at Gangapur Road, Nashik.",
        "parties_overview": [
            "Sunita Joshi (Plaintiff / Registered Plot Owner)",
            "Prakash Kulkarni (Defendant / Alleged Encroacher)",
        ],
        "nature_of_dispute": "Civil — Plot Encroachment, Permanent Injunction and Damages",
        "sequence_of_events": [
            "2018: Sunita Joshi buys a 4,000 sq ft plot at Gangapur Road, Nashik (Sale Deed NSK2/2018/3321).",
            "September 2022: Prakash Kulkarni demolishes the compound wall and builds a shed over about 300 sq ft.",
            "January 2023: Revenue panchnama records the encroachment; FIR No. 118/2023 registered at Gangapur police station.",
            "3 October 2026: Certified 7/12 extract received from the tehsildar.",
            "12 November 2026: Legal notice sent to Kulkarni by RPAD; no reply received.",
            "20 November 2026: Court issues notice and appoints a Court Commissioner.",
        ],
        "key_allegations_and_claims": [
            "Demolition of the compound wall and construction of a shed over about 300 sq ft.",
            "Relief sought: permanent injunction, removal of the shed and damages of Rs. 2,50,000.",
        ],
        "arguments_and_defenses": ["No reply has been received from Kulkarni to the legal notice."],
        "evidence_mentioned": [
            "Registered Sale Deed 2018 (NSK2/2018/3321)",
            "7/12 extract dated 3 October 2026",
            "Revenue panchnama of 18 January 2023",
            "FIR No. 118/2023 (Gangapur police station)",
        ],
        "current_stage": "Court Commissioner measurement pending; next hearing on 18 January 2027.",
    },
    "snapshot": {
        "case_title": "Joshi vs. Kulkarni — Plot Encroachment, Nashik",
        "case_type": "Civil — Plot Encroachment and Injunction",
        "parties_involved": [
            "Sunita Joshi (Plaintiff / Plot Owner)",
            "Prakash Kulkarni (Defendant / Alleged Encroacher)",
        ],
        "important_people_and_roles": [
            "Sunita Joshi — Plaintiff and registered owner of Survey No. 112/3",
            "Prakash Kulkarni — Defendant who built the shed",
            "Mr. Gaikwad — Neighbour and panchnama witness",
            "Adv. S. Phadke — Court Commissioner for measurement",
        ],
        "important_dates_and_timeline": [
            {"date_text": "2018", "event_date": "2018-01-01", "description": "Registered sale deed NSK2/2018/3321 in favour of Sunita Joshi", "is_approximate": True, "source_segment_id": "seg_03"},
            {"date_text": "September 2022", "event_date": "2022-09-01", "description": "Kulkarni demolished the compound wall and built a shed", "is_approximate": True, "source_segment_id": "seg_01"},
            {"date_text": "January 2023", "event_date": "2023-01-18", "description": "Revenue panchnama; FIR 118/2023 registered at Gangapur police station", "is_approximate": False, "source_segment_id": "seg_05"},
            {"date_text": "12 November 2026", "event_date": "2026-11-12", "description": "Legal notice sent to Kulkarni by RPAD", "is_approximate": False, "source_segment_id": "seg_07"},
        ],
        "key_facts": [
            {"statement": "Sunita Joshi owns a 4,000 sq ft plot, Survey No. 112/3, Gangapur Road, Nashik.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_03", "start_time": 16.0, "end_time": 30.0},
            {"statement": "Kulkarni built a shed over about 300 sq ft after demolishing the compound wall in September 2022.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_01", "start_time": 0.0, "end_time": 9.0},
        ],
        "main_allegations_and_claims": [
            {"statement": "Permanent injunction, removal of the shed and damages of Rs. 2,50,000 for loss of use.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_08", "start_time": 67.0, "end_time": 84.0},
        ],
        "important_evidence_and_documents": [
            {"statement": "Registered Sale Deed 2018, No. NSK2/2018/3321 (Available)", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_03", "start_time": 16.0, "end_time": 30.0},
            {"statement": "Certified 7/12 extract dated 3 October 2026 (Available)", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_03", "start_time": 16.0, "end_time": 30.0},
            {"statement": "Government-approved surveyor report (Needed / Missing)", "source_basis": "missing_needs_confirmation", "source_segment_id": "seg_08", "start_time": 67.0, "end_time": 84.0},
        ],
        "key_legal_issues": [
            {"statement": "Extent of the encroachment as measured by the Court Commissioner.", "source_basis": "ai_inferred", "source_segment_id": "seg_08", "start_time": 67.0, "end_time": 84.0},
        ],
        "important_highlights": [
            "No reply received to the legal notice of 12 November 2026.",
            "Court Commissioner appointed on 20 November 2026 to measure the plot.",
        ],
        "current_case_status": "Pending before Nashik District Court (RCS/2026/233); next hearing 18 January 2027.",
        "missing_information": [
            "Government-approved surveyor report",
            "Reply of Kulkarni to the legal notice",
        ],
        "follow_up_questions": [
            "Has the Court Commissioner submitted the measurement report?",
            "Is the shed still being used by Kulkarni?",
        ],
        "suggested_tasks": [
            "Pay Court Commissioner fees",
            "Engage a government-approved surveyor",
        ],
    },
}

MEHTA_SNAPSHOT = {
    "summary_sections": {
        "narrative_summary": (
            "Client Pooja Mehta married Rohan Mehta on 12 February 2018 in Mumbai; they have a daughter, Aanya, aged 6. "
            "On 3 August 2024 the client left the matrimonial home in Thane and moved to a rented flat in Andheri (rent "
            "Rs. 25,000 per month), alleging daily verbal abuse and a demand for Rs. 5 lakh from her parents for the husband's "
            "business. The advocate will file for divorce on the ground of cruelty under Section 13(1)(ia) of the Hindu "
            "Marriage Act, with interim maintenance of Rs. 40,000 per month and custody of Aanya. Flat 402, Sai Heights, Thane "
            "(bought in 2020 for Rs. 78 lakh) is in both names and the client says the husband threatens to sell it; an "
            "injunction against sale will be sought after a legal notice."
        ),
        "background": "Matrimonial proceedings FC/2026/771 before the Family Court, Bandra, Mumbai.",
        "parties_overview": [
            "Pooja Mehta (Petitioner / Wife)",
            "Rohan Mehta (Respondent / Husband)",
            "Aanya Mehta (Minor daughter, age 6)",
        ],
        "nature_of_dispute": "Matrimonial — Divorce on ground of cruelty, interim maintenance and child custody",
        "sequence_of_events": [
            "12 February 2018: Marriage solemnised in Mumbai.",
            "2020: Flat 402, Sai Heights, Thane purchased for Rs. 78 lakh in joint names.",
            "3 August 2024: Client leaves the Thane home and moves to Andheri.",
            "5 October 2026: Legal notice sent to the husband.",
            "28 October 2026: Husband's advocate replies, denying the allegations.",
            "2 November 2026: Court issues notice and refers the parties to mediation.",
        ],
        "key_allegations_and_claims": [
            "Cruelty: daily verbal abuse and a demand for Rs. 5 lakh from the wife's parents.",
            "Interim maintenance of Rs. 40,000 per month and custody of the daughter.",
        ],
        "arguments_and_defenses": [
            "Husband's reply denies cruelty, states his gross salary is Rs. 85,000 and that the wife left voluntarily.",
        ],
        "evidence_mentioned": [
            "Marriage certificate MUM/MC/2018/04471",
            "Husband's reply dated 28 October 2026",
        ],
        "current_stage": "Mediation on 14 December 2026; next hearing on 27 January 2027.",
    },
    "snapshot": {
        "case_title": "Mehta vs. Mehta — Divorce and Maintenance",
        "case_type": "Matrimonial — Divorce, Maintenance and Custody",
        "parties_involved": [
            "Pooja Mehta (Petitioner / Wife)",
            "Rohan Mehta (Respondent / Husband)",
        ],
        "important_people_and_roles": [
            "Pooja Mehta — Petitioner",
            "Rohan Mehta — Respondent",
            "Aanya — Minor daughter, aged 6",
            "Adv. Vikram Rane — Counsel for the husband",
        ],
        "important_dates_and_timeline": [
            {"date_text": "12 February 2018", "event_date": "2018-02-12", "description": "Marriage solemnised in Mumbai", "is_approximate": False, "source_segment_id": "seg_01"},
            {"date_text": "3 August 2024", "event_date": "2024-08-03", "description": "Client left the Thane home and moved to Andheri", "is_approximate": False, "source_segment_id": "seg_03"},
            {"date_text": "5 October 2026", "event_date": "2026-10-05", "description": "Legal notice sent to the husband", "is_approximate": False, "source_segment_id": "seg_01"},
        ],
        "key_facts": [
            {"statement": "The marriage took place on 12 February 2018 in Mumbai; the daughter Aanya is 6 years old.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_01", "start_time": 0.0, "end_time": 9.0},
            {"statement": "The client pays rent of Rs. 25,000 per month for the flat in Andheri.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_05", "start_time": 41.0, "end_time": 58.0},
        ],
        "main_allegations_and_claims": [
            {"statement": "Divorce on the ground of cruelty under Section 13(1)(ia) of the Hindu Marriage Act.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_04", "start_time": 31.0, "end_time": 40.0},
            {"statement": "Interim maintenance of Rs. 40,000 per month and custody of Aanya.", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_05", "start_time": 41.0, "end_time": 58.0},
        ],
        "important_evidence_and_documents": [
            {"statement": "Marriage certificate MUM/MC/2018/04471 (Available)", "source_basis": "explicitly_mentioned", "source_segment_id": "seg_01", "start_time": 0.0, "end_time": 9.0},
            {"statement": "Salary slips of the husband (Needed / Missing)", "source_basis": "missing_needs_confirmation", "source_segment_id": "seg_05", "start_time": 41.0, "end_time": 58.0},
        ],
        "key_legal_issues": [
            {"statement": "Whether the husband's actual income is Rs. 1,20,000 (client) or Rs. 85,000 (husband's reply).", "source_basis": "ai_inferred", "source_segment_id": "seg_05", "start_time": 41.0, "end_time": 58.0},
        ],
        "important_highlights": [
            "Husband's reply of 28 October 2026 states a salary of Rs. 85,000 against the client's estimate of Rs. 1,20,000.",
            "Mediation scheduled for 14 December 2026.",
        ],
        "current_case_status": "Pending before the Family Court, Bandra (FC/2026/771); next hearing 27 January 2027.",
        "missing_information": [
            "Salary slips of the husband",
            "Bank statements for the last 12 months",
        ],
        "follow_up_questions": [
            "Has the husband actually listed the Thane flat for sale?",
            "Are there witnesses to the alleged abuse?",
        ],
        "suggested_tasks": [
            "Prepare the client's income affidavit",
            "Draft the injunction application against sale of the Thane flat",
        ],
    },
}


def _pdf_pages_text(pages: list[list[str]]) -> str:
    """Mirror the upload path: '[Page N] <text>' joined by blank lines."""
    return "\n\n".join(f"[Page {i + 1}] " + "\n".join(lines) for i, lines in enumerate(pages))


async def seed_extra_cases(session: AsyncSession) -> None:
    """Idempotently insert the Joshi (Nashik) and Mehta (Mumbai) demo cases."""
    now_utc = datetime.now(timezone.utc)
    today = date.today()

    # ───────────────────────── JOSHI (Nashik plot encroachment) ─────────────────────────
    if (await session.execute(select(Case.id).where(Case.id == CASE_JOSHI_ID))).first() is None:
        session.add(
            Client(
                id=CLIENT_JOSHI_ID,
                name="Sunita Joshi",
                language="mr",
                phone="+91-9822012345",
                email="sunita.joshi@example.com",
                address="Plot 14, Gangapur Road, Nashik 422013",
            )
        )
        await session.flush()
        session.add(
            Case(
                id=CASE_JOSHI_ID,
                case_number="RCS/2026/233",
                title="Joshi vs. Kulkarni — Plot Boundary Encroachment, Nashik",
                court="Nashik District Court, 2nd Civil Judge Senior Division",
                judge="Hon'ble Judge A.P. Gokhale",
                case_type="Civil — Plot Encroachment & Permanent Injunction",
                status=CaseStatus.ACTIVE,
                language="mr",
                client_id=CLIENT_JOSHI_ID,
                next_hearing_date=JOSHI_NEXT_HEARING,
            )
        )
        await session.flush()
        for uid, role in (
            (USER_SHARMA_ID, "lead_advocate"),
            (USER_VERMA_ID, "assisting_advocate"),
            (USER_NAIR_ID, "paralegal"),
        ):
            session.add(CaseParticipant(case_id=CASE_JOSHI_ID, user_id=uid, role=role))

        started = now_utc - timedelta(days=24)
        session.add(
            Consultation(
                id=CONSULT_3_ID,
                case_id=CASE_JOSHI_ID,
                advocate_id=USER_SHARMA_ID,
                session_type=ConsultationType.FULL_RECORDING,
                consent_status=ConsentStatus.GRANTED,
                consent_language="mr",
                consent_timestamp_utc=started,
                status=ConsultationStatus.COMPLETED,
                started_at=started,
                ended_at=started + timedelta(minutes=10),
            )
        )
        await session.flush()
        for idx, sid, spk, lang, orig, trans, st, et, conf, snr in JOSHI_ROWS:
            session.add(
                TranscriptSegment(
                    consultation_id=CONSULT_3_ID, segment_index=idx, source_segment_id=sid,
                    speaker=spk, language=lang, original_text=orig, translated_text=trans,
                    start_time=st, end_time=et, confidence=conf, snr_db=snr,
                    embedding=deterministic_embedding(trans),
                )
            )
        session.add(
            Brief(
                id=BRIEF_3_ID,
                case_id=CASE_JOSHI_ID,
                consultation_id=CONSULT_3_ID,
                summary=JOSHI_SNAPSHOT["summary_sections"]["narrative_summary"],
                summary_status="confirmed",
                confirmed_by=USER_SHARMA_ID,
                confirmed_at=started + timedelta(minutes=30),
                structured_snapshot=JOSHI_SNAPSHOT,
                parties=JOSHI_SNAPSHOT["snapshot"]["parties_involved"],
                missing_documents=["Government-approved surveyor report", "Certified copy of FIR 118/2023"],
                missing_information=JOSHI_SNAPSHOT["snapshot"]["missing_information"],
                follow_up_questions=JOSHI_SNAPSHOT["snapshot"]["follow_up_questions"],
                suggested_tasks=JOSHI_SNAPSHOT["snapshot"]["suggested_tasks"],
            )
        )
        await session.flush()

        def fact(cat, stmt, seg, st, et, conf, status):
            kwargs = {}
            if status == VerificationStatus.VERIFIED:
                kwargs = {"verified_by": USER_SHARMA_ID, "verified_at": started + timedelta(hours=1)}
            return CaseFact(
                case_id=CASE_JOSHI_ID, brief_id=BRIEF_3_ID, category=cat, statement=stmt,
                source_segment_id=seg, start_time=st, end_time=et, confidence=conf,
                needs_verification=True, verification_status=status, **kwargs,
            )

        V, U = VerificationStatus.VERIFIED, VerificationStatus.UNVERIFIED
        session.add_all([
            fact(FactCategory.PARTY, "Sunita Joshi is the plaintiff and registered owner of a 4,000 sq ft plot at Gangapur Road, Nashik (Survey No. 112/3)", "seg_03", 16.0, 30.0, ConfidenceLevel.HIGH, V),
            fact(FactCategory.PARTY, "Prakash Kulkarni is the defendant who built a shed on the plot", "seg_01", 0.0, 9.0, ConfidenceLevel.HIGH, V),
            fact(FactCategory.FACT, "In September 2022 Kulkarni demolished the compound wall and built a shed over about 300 sq ft", "seg_01", 0.0, 9.0, ConfidenceLevel.HIGH, V),
            fact(FactCategory.EVIDENCE, "Sale deed registered in 2018 at Sub-Registrar office 2, Nashik, number NSK2/2018/3321", "seg_03", 16.0, 30.0, ConfidenceLevel.HIGH, V),
            fact(FactCategory.EVIDENCE, "FIR No. 118/2023 registered at Gangapur police station", "seg_05", 37.0, 50.0, ConfidenceLevel.MEDIUM, U),
            fact(FactCategory.EVIDENCE, "Revenue officer prepared a panchnama in January 2023", "seg_05", 37.0, 50.0, ConfidenceLevel.HIGH, V),
            fact(FactCategory.EVIDENCE, "Certified 7/12 extract received from the tehsildar on 3 October 2026", "seg_03", 16.0, 30.0, ConfidenceLevel.HIGH, V),
            fact(FactCategory.FACT, "Legal notice sent by RPAD on 12 November 2026; no reply received yet", "seg_07", 57.0, 66.0, ConfidenceLevel.MEDIUM, U),
            fact(FactCategory.CLAIM, "Permanent injunction, removal of the shed and damages of Rs. 2,50,000 for loss of use", "seg_08", 67.0, 84.0, ConfidenceLevel.HIGH, U),
            fact(FactCategory.FACT, "Client used to earn rent of Rs. 8,000 per month from the plot; it stopped after the encroachment", "seg_09", 85.0, 92.0, ConfidenceLevel.MEDIUM, U),
        ])
        for d_text, d_date, desc, approx, seg, src in [
            ("2018", date(2018, 1, 1), "Sale deed registered for the Gangapur Road plot in the name of Sunita Joshi", True, "seg_03", "consultation"),
            ("September 2022", date(2022, 9, 1), "Kulkarni demolished the compound wall and built a shed over about 300 sq ft", True, "seg_01", "consultation"),
            ("January 2023", date(2023, 1, 18), "Revenue panchnama recorded the shed; FIR 118/2023 registered at Gangapur police station", False, "seg_05", "consultation"),
            ("3 October 2026", date(2026, 10, 3), "Certified 7/12 extract received from the tehsildar", False, "seg_03", "consultation"),
            ("12 November 2026", date(2026, 11, 12), "Legal notice sent to Kulkarni by RPAD; no reply received", False, "seg_07", "consultation"),
            ("2026-11-20", JOSHI_LAST_HEARING, "Hearing: court issued notice to Kulkarni and appointed a Court Commissioner for measurement", False, None, "hearing"),
        ]:
            session.add(
                TimelineEvent(
                    case_id=CASE_JOSHI_ID, date_text=d_text, event_date=d_date, description=desc,
                    is_approximate=approx, source_segment_id=seg, source_type=src,
                )
            )
        session.add_all([
            Hearing(
                case_id=CASE_JOSHI_ID,
                hearing_date=JOSHI_LAST_HEARING,
                court_directions=[
                    "Issue notice to defendant Kulkarni returnable on the next date",
                    "Court Commissioner Adv. S. Phadke to measure the plot and file a report",
                ],
                next_hearing_date=JOSHI_NEXT_HEARING,
                orders_passed="Notice issued to the defendant; Court Commissioner appointed for measurement; no interim stay granted at this stage",
                arguments_made=["Plaintiff pressed for an urgent interim injunction against further construction"],
                pending_tasks=["Pay Court Commissioner fees of Rs. 5,000", "Serve notice on the defendant"],
                status=HearingStatus.COMPLETED,
                notes="Commissioner to visit the plot on 5 December 2026.",
            ),
            Hearing(
                case_id=CASE_JOSHI_ID,
                hearing_date=JOSHI_NEXT_HEARING,
                status=HearingStatus.SCHEDULED,
                notes="Commissioner's report and defendant's appearance.",
            ),
            Task(
                case_id=CASE_JOSHI_ID,
                title="Pay Court Commissioner fees of Rs. 5,000",
                description="Deposit the fees so the Court Commissioner can measure the plot.",
                assigned_to=USER_VERMA_ID, due_date=date(2026, 12, 12),
                status=TaskStatus.PENDING, priority=TaskPriority.HIGH,
                source=TaskSource.MANUAL, ai_confirmed=True,
            ),
            Task(
                case_id=CASE_JOSHI_ID,
                title="Engage a government-approved surveyor for the Gangapur Road plot",
                description="Appointment to be confirmed with the client before the next hearing.",
                assigned_to=USER_NAIR_ID, due_date=date(2026, 12, 30),
                status=TaskStatus.PENDING, priority=TaskPriority.MEDIUM,
                source=TaskSource.AI_SUGGESTED, ai_confirmed=False,
            ),
            Task(
                case_id=CASE_JOSHI_ID,
                title="Collect certified copy of FIR 118/2023 from Gangapur police station",
                description="Needed as an exhibit for the injunction application.",
                assigned_to=USER_NAIR_ID, due_date=date(2026, 12, 18),
                status=TaskStatus.IN_PROGRESS, priority=TaskPriority.MEDIUM,
                source=TaskSource.MANUAL, ai_confirmed=True,
            ),
        ])

        joshi_docs = [
            (
                DOC_4_ID, "Sale_Deed_2018_Nashik.pdf",
                [[
                    "REGISTERED SALE DEED - Gangapur Road, Nashik (Survey No. 112/3)",
                    "Executed in 2018 in favour of Purchaser: Sunita Joshi.",
                    "Plot area: 4,000 sq ft (371.6 sq meters), bounded on the North by 30 ft Gangapur Road.",
                    "Sub-Registrar Office Nashik-2, Registration No. NSK2/2018/3321.",
                    "Consideration paid: INR 36,00,000 by bank transfer.",
                ]],
            ),
            (
                DOC_5_ID, "Revenue_Panchnama_Jan2023.pdf",
                [
                    [
                        "SPOT PANCHNAMA - Revenue Department, Nashik Tehsil",
                        "Date of panchnama: 18 January 2023. Place: Gangapur Road plot, Survey No. 112/3.",
                        "Prepared by: Circle Officer R. Pawar in the presence of two witnesses.",
                        "Observation: the compound wall on the south side of the complainant's plot was found demolished.",
                    ],
                    [
                        "MEASUREMENT OF ENCROACHMENT",
                        "A tin shed measuring 20 ft x 15 ft (300 sq ft) was found erected by Prakash Kulkarni inside Survey No. 112/3.",
                        "Witnesses: Mr. Gaikwad (neighbour) and Mr. Shaikh (shopkeeper).",
                        "Photographs annexed: 6 (Annexure A).",
                    ],
                ],
            ),
        ]
        for doc_id, fname, pages in joshi_docs:
            pdf = _build_pdf(pages)
            rel = await storage.save_document(pdf, str(CASE_JOSHI_ID), fname)
            full = _pdf_pages_text(pages)
            session.add(
                Document(
                    id=doc_id, case_id=CASE_JOSHI_ID, filename=fname, file_path=rel,
                    file_type="application/pdf", file_size=len(pdf), uploaded_by=USER_SHARMA_ID,
                    extracted_text=full,
                )
            )
            await session.flush()
            for i, lines in enumerate(pages):
                txt = f"[Page {i + 1}] " + "\n".join(lines)
                session.add(
                    DocumentChunk(
                        document_id=doc_id, chunk_index=i, chunk_text=txt,
                        embedding=deterministic_embedding(txt),
                    )
                )

        session.add(
            Handover(
                id=HANDOVER_3_ID,
                case_id=CASE_JOSHI_ID,
                senior_id=USER_SHARMA_ID,
                junior_id=USER_VERMA_ID,
                senior_instructions=(
                    "Rahul, make sure the Court Commissioner fees of Rs. 5,000 are paid before 12 December 2026 and that the "
                    "commissioner's report is ready for the hearing on 18 January 2027. Do not accept any compromise from "
                    "Kulkarni without my approval."
                ),
                case_background=(
                    "Suit RCS/2026/233 for permanent injunction and damages against Prakash Kulkarni for a shed over about "
                    "300 sq ft of Sunita Joshi's plot at Gangapur Road, Nashik. Sale deed 2018, FIR 118/2023 at Gangapur "
                    "police station, panchnama of January 2023, legal notice of 12 November 2026 unanswered."
                ),
                status=HandoverStatus.RELEASED,
                released_at=now_utc - timedelta(days=5),
            )
        )
        session.add(
            ClientUpdate(
                id=UPDATE_3_ID,
                case_id=CASE_JOSHI_ID,
                language="mr",
                content=(
                    "नमस्कार सुनीता जी,\n\nतुमच्या प्रकरणाची (RCS/2026/233, नाशिक जिल्हा न्यायालय) सद्यस्थिती:\n"
                    "• न्यायालयाने कुलकर्णी यांना नोटीस काढली आणि मोजणीसाठी कोर्ट कमिशनर नेमला आहे.\n"
                    f"पुढील सुनावणी: {JOSHI_NEXT_HEARING.isoformat()}.\n\n— CaseSaathi Advocate Office"
                ),
                status=UpdateStatus.APPROVED,
                approved_by=USER_SHARMA_ID,
                approved_at=now_utc - timedelta(days=3),
            )
        )
        await session.flush()

    # ───────────────────────── MEHTA (matrimonial) ─────────────────────────
    if (await session.execute(select(Case.id).where(Case.id == CASE_MEHTA_ID))).first() is None:
        session.add(
            Client(
                id=CLIENT_MEHTA_ID,
                name="Pooja Mehta",
                language="hi",
                phone="+91-9967012345",
                email="pooja.mehta@example.com",
                address="Flat 7, Lokhandwala, Andheri West, Mumbai 400053",
            )
        )
        await session.flush()
        session.add(
            Case(
                id=CASE_MEHTA_ID,
                case_number="FC/2026/771",
                title="Mehta vs. Mehta — Divorce, Maintenance and Custody",
                court="Family Court, Bandra, Mumbai",
                judge="Hon'ble Judge N.R. Deshpande",
                case_type="Matrimonial — Divorce, Maintenance & Child Custody",
                status=CaseStatus.ACTIVE,
                language="hi",
                client_id=CLIENT_MEHTA_ID,
                next_hearing_date=MEHTA_NEXT_HEARING,
            )
        )
        await session.flush()
        for uid, role in (
            (USER_SHARMA_ID, "lead_advocate"),
            (USER_VERMA_ID, "assisting_advocate"),
            (USER_NAIR_ID, "paralegal"),
        ):
            session.add(CaseParticipant(case_id=CASE_MEHTA_ID, user_id=uid, role=role))

        started1 = now_utc - timedelta(days=70)
        started2 = now_utc - timedelta(days=7)
        for cid, started, mins in ((CONSULT_4_ID, started1, 12), (CONSULT_5_ID, started2, 8)):
            session.add(
                Consultation(
                    id=cid, case_id=CASE_MEHTA_ID, advocate_id=USER_SHARMA_ID,
                    session_type=ConsultationType.FULL_RECORDING,
                    consent_status=ConsentStatus.GRANTED, consent_language="hi",
                    consent_timestamp_utc=started, status=ConsultationStatus.COMPLETED,
                    started_at=started, ended_at=started + timedelta(minutes=mins),
                )
            )
        await session.flush()
        for cid, rows in ((CONSULT_4_ID, MEHTA_ROWS_1), (CONSULT_5_ID, MEHTA_ROWS_2)):
            for idx, sid, spk, lang, orig, trans, st, et, conf, snr in rows:
                session.add(
                    TranscriptSegment(
                        consultation_id=cid, segment_index=idx, source_segment_id=sid,
                        speaker=spk, language=lang, original_text=orig, translated_text=trans,
                        start_time=st, end_time=et, confidence=conf, snr_db=snr,
                        embedding=deterministic_embedding(trans),
                    )
                )
        session.add(
            Brief(
                id=BRIEF_4_ID,
                case_id=CASE_MEHTA_ID,
                consultation_id=CONSULT_4_ID,
                summary=MEHTA_SNAPSHOT["summary_sections"]["narrative_summary"],
                summary_status="confirmed",
                confirmed_by=USER_SHARMA_ID,
                confirmed_at=started1 + timedelta(minutes=40),
                structured_snapshot=MEHTA_SNAPSHOT,
                parties=MEHTA_SNAPSHOT["snapshot"]["parties_involved"],
                missing_documents=["Salary slips of the husband", "Bank statements for the last 12 months"],
                missing_information=MEHTA_SNAPSHOT["snapshot"]["missing_information"],
                follow_up_questions=MEHTA_SNAPSHOT["snapshot"]["follow_up_questions"],
                suggested_tasks=MEHTA_SNAPSHOT["snapshot"]["suggested_tasks"],
            )
        )
        await session.flush()

        def mfact(cat, stmt, seg, st, et, conf, status):
            kwargs = {}
            if status == VerificationStatus.VERIFIED:
                kwargs = {"verified_by": USER_SHARMA_ID, "verified_at": started1 + timedelta(hours=1)}
            return CaseFact(
                case_id=CASE_MEHTA_ID, brief_id=BRIEF_4_ID, category=cat, statement=stmt,
                source_segment_id=seg, start_time=st, end_time=et, confidence=conf,
                needs_verification=True, verification_status=status, **kwargs,
            )

        session.add_all([
            mfact(FactCategory.PARTY, "Pooja Mehta is the petitioner wife; Rohan Mehta is the respondent husband", "seg_01", 0.0, 9.0, ConfidenceLevel.HIGH, V),
            mfact(FactCategory.FACT, "The marriage was solemnised on 12 February 2018 in Mumbai; daughter Aanya is 6 years old", "seg_01", 0.0, 9.0, ConfidenceLevel.HIGH, V),
            mfact(FactCategory.FACT, "On 3 August 2024 the client left the Thane home and moved to Andheri, where she pays rent of Rs. 25,000 per month", "seg_03", 15.0, 30.0, ConfidenceLevel.HIGH, V),
            mfact(FactCategory.CLAIM, "Divorce on the ground of cruelty under Section 13(1)(ia) of the Hindu Marriage Act", "seg_04", 31.0, 40.0, ConfidenceLevel.HIGH, V),
            mfact(FactCategory.CLAIM, "Interim maintenance of Rs. 40,000 per month and custody of Aanya", "seg_05", 41.0, 58.0, ConfidenceLevel.MEDIUM, U),
            mfact(FactCategory.FACT, "Client says the husband demanded Rs. 5 lakh from her parents for his business", "seg_03", 15.0, 30.0, ConfidenceLevel.MEDIUM, U),
            mfact(FactCategory.EVIDENCE, "Flat 402, Sai Heights, Thane bought in 2020 for Rs. 78 lakh in joint names", "seg_07", 63.0, 76.0, ConfidenceLevel.HIGH, V),
            mfact(FactCategory.OPPOSING_CLAIM, "Husband's reply of 28 October 2026 states his gross salary is Rs. 85,000 per month and that the wife left voluntarily", "seg_01", 0.0, 12.0, ConfidenceLevel.HIGH, U),
        ])
        for d_text, d_date, desc, approx, seg, src in [
            ("12 February 2018", date(2018, 2, 12), "Marriage of Pooja and Rohan Mehta solemnised in Mumbai", False, "seg_01", "consultation"),
            ("2020", date(2020, 1, 1), "Flat 402, Sai Heights, Thane purchased for Rs. 78 lakh in joint names", True, "seg_07", "consultation"),
            ("3 August 2024", date(2024, 8, 3), "Client left the Thane home and moved to Andheri", False, "seg_03", "consultation"),
            ("5 October 2026", date(2026, 10, 5), "Legal notice sent to the husband", False, "seg_01", "consultation"),
            ("28 October 2026", date(2026, 10, 28), "Husband's advocate replied to the legal notice denying the allegations", False, "seg_01", "consultation"),
            ("2026-11-02", MEHTA_LAST_HEARING, "Hearing: court issued notice and referred the parties to mediation", False, None, "hearing"),
        ]:
            session.add(
                TimelineEvent(
                    case_id=CASE_MEHTA_ID, date_text=d_text, event_date=d_date, description=desc,
                    is_approximate=approx, source_segment_id=seg, source_type=src,
                )
            )
        session.add_all([
            Hearing(
                case_id=CASE_MEHTA_ID,
                hearing_date=MEHTA_LAST_HEARING,
                court_directions=[
                    "Notice issued to respondent Rohan Mehta",
                    "Parties referred to mediation",
                    "Both parties to file income affidavits within four weeks",
                ],
                next_hearing_date=MEHTA_NEXT_HEARING,
                orders_passed="Notice issued to the respondent; matter referred to mediation; interim maintenance application kept pending",
                arguments_made=["Petitioner sought interim maintenance of Rs. 40,000 per month and an order restraining sale of the Thane flat"],
                pending_tasks=["File income affidavit", "Attend mediation"],
                status=HearingStatus.COMPLETED,
                notes="Mediation scheduled for 14 December 2026.",
            ),
            Hearing(
                case_id=CASE_MEHTA_ID,
                hearing_date=MEHTA_NEXT_HEARING,
                status=HearingStatus.SCHEDULED,
                notes="Mediation report and arguments on interim maintenance.",
            ),
            Task(
                case_id=CASE_MEHTA_ID,
                title="Prepare the client's income affidavit",
                description="Required by the order of 2 November 2026.",
                assigned_to=USER_VERMA_ID, due_date=date(2026, 12, 20),
                status=TaskStatus.PENDING, priority=TaskPriority.HIGH,
                source=TaskSource.MANUAL, ai_confirmed=True,
            ),
            Task(
                case_id=CASE_MEHTA_ID,
                title="Collect Aanya's school fee receipts",
                description="To support the child maintenance claim.",
                assigned_to=USER_NAIR_ID, due_date=date(2026, 12, 15),
                status=TaskStatus.PENDING, priority=TaskPriority.MEDIUM,
                source=TaskSource.MANUAL, ai_confirmed=True,
            ),
            Task(
                case_id=CASE_MEHTA_ID,
                title="Draft application restraining sale of the Thane flat",
                description="For the advocate's review before it is filed.",
                assigned_to=USER_VERMA_ID, due_date=date(2027, 1, 10),
                status=TaskStatus.PENDING, priority=TaskPriority.MEDIUM,
                source=TaskSource.AI_SUGGESTED, ai_confirmed=False,
            ),
        ])

        mehta_docs = [
            (
                DOC_6_ID, "Marriage_Certificate_2018.pdf",
                [[
                    "MARRIAGE CERTIFICATE - Registrar of Marriages, Mumbai",
                    "Marriage solemnised on 12 February 2018 at Mumbai under the Hindu Marriage Act, 1955.",
                    "Husband: Rohan Mehta | Wife: Pooja Mehta.",
                    "Certificate No. MUM/MC/2018/04471.",
                ]],
            ),
            (
                DOC_7_ID, "Reply_to_Notice_28Oct2026.pdf",
                [
                    [
                        "REPLY TO LEGAL NOTICE dated 5 October 2026 - on behalf of Rohan Mehta by Adv. Vikram Rane",
                        "The allegations of cruelty and dowry demand are denied as false and baseless.",
                        "My client states that the noticee left the matrimonial home voluntarily on 3 August 2024.",
                    ],
                    [
                        "My client's gross monthly salary is Rs. 85,000.",
                        "My client is willing to contribute Rs. 15,000 per month towards the child's expenses.",
                        "The Thane flat is jointly owned and my client has no intention to sell it.",
                    ],
                ],
            ),
        ]
        for doc_id, fname, pages in mehta_docs:
            pdf = _build_pdf(pages)
            rel = await storage.save_document(pdf, str(CASE_MEHTA_ID), fname)
            full = _pdf_pages_text(pages)
            session.add(
                Document(
                    id=doc_id, case_id=CASE_MEHTA_ID, filename=fname, file_path=rel,
                    file_type="application/pdf", file_size=len(pdf), uploaded_by=USER_SHARMA_ID,
                    extracted_text=full,
                )
            )
            await session.flush()
            for i, lines in enumerate(pages):
                txt = f"[Page {i + 1}] " + "\n".join(lines)
                session.add(
                    DocumentChunk(
                        document_id=doc_id, chunk_index=i, chunk_text=txt,
                        embedding=deterministic_embedding(txt),
                    )
                )

        # Draft handover: visible to the senior advocate only until it is released.
        session.add(
            Handover(
                id=HANDOVER_4_ID,
                case_id=CASE_MEHTA_ID,
                senior_id=USER_SHARMA_ID,
                junior_id=USER_VERMA_ID,
                senior_instructions=(
                    "Rahul, do not agree to any settlement below Rs. 35,000 per month as interim maintenance without my "
                    "approval, and keep the mediation of 14 December 2026 on the calendar."
                ),
                case_background=(
                    "Matrimonial matter FC/2026/771 at the Family Court, Bandra: divorce on the ground of cruelty, interim "
                    "maintenance and custody of the daughter Aanya. Reply of the husband dated 28 October 2026 on record."
                ),
                status=HandoverStatus.DRAFT,
            )
        )
        session.add(
            ClientUpdate(
                id=UPDATE_4_ID,
                case_id=CASE_MEHTA_ID,
                language="hi",
                content=(
                    "नमस्ते पूजा जी,\n\nआपके मामले (FC/2026/771, फैमिली कोर्ट बांद्रा) की स्थिति:\n"
                    "• अदालत ने पति को नोटिस जारी किया और मामला मध्यस्थता के लिए भेजा है।\n"
                    "• मध्यस्थता की तारीख 14 दिसंबर 2026 है।\n"
                    f"अगली सुनवाई: {MEHTA_NEXT_HEARING.isoformat()}।\n\n— CaseSaathi Advocate Office"
                ),
                status=UpdateStatus.DRAFT,
            )
        )
        await session.flush()

    await session.commit()
