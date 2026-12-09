"""
Composed blocks: everything in a court document that CODE writes from the case record and
the document type, never the model. Court header, cause title, document heading, the
opening / competence paragraphs, standard plaint paragraphs, verification clause, signature
block, annexure index, vakalatnama text, notice letterhead and closing, info tables and the
chronology table.

Inputs live in `Document.fields` (court_name, case_number, deponent_name, place, ...), so a
composed block that the advocate has not touched can be re-composed whenever a field is
edited or paragraphs are added (`recompose`).

Unknown details are visible placeholders such as [Deponent's age]; they block Finalise.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Optional

from . import labels as lb
from .doctypes import DocTypeSpec
from .ir import (
    AnnexureItem,
    AnnexureList,
    CauseTitle,
    CourtHeader,
    Document,
    Heading,
    NumberedPara,
    Para,
    Party,
    PrayerItem,
    PrayerList,
    Run,
    Signatory,
    SignatureBlock,
    Table,
    TableCell,
    VerificationClause,
    new_id,
    numbered_para_count,
    placeholder,
    runs_from_text,
)
from .record import CaseRecord, PartyInfo

_CASE_PREFIXES = {
    "RCS": "Regular Civil Suit", "OS": "Original Suit", "CS": "Civil Suit", "FC": "Family Court Petition",
    "WP": "Writ Petition", "CRL": "Criminal Case", "CR": "Criminal Case", "MA": "Miscellaneous Application",
    "MACP": "Motor Accident Claim Petition", "SCC": "Small Causes Case", "CC": "Complaint Case",
    "SA": "Second Appeal", "FA": "First Appeal", "CA": "Civil Appeal", "AS": "Appeal Suit",
}

_COURT_LINE: dict[str, str] = {
    "hi": "{court} के न्यायालय में",
    "mr": "{court} यांच्या न्यायालयासमोर",
    "te": "{court} న్యాయస్థానంలో",
    "ta": "{court} நீதிமன்றத்தில்",
}

_DESIGNATION_RE = re.compile(r"(judge|magistrate|munsif|commissioner|tribunal|bench|division|additional|joint|registrar)", re.I)


# ─────────────────────────────── small helpers ───────────────────────────────


def fmt_date(d: Optional[date]) -> str:
    return d.strftime("%d %B %Y").lstrip("0") if d else ""


# Case-type names and the word for "No." in the core court languages (other languages keep English).
_CASE_PREFIXES_L10N: dict[str, dict[str, str]] = {
    "hi": {"RCS": "नियमित दीवानी वाद", "OS": "मूल वाद", "CS": "दीवानी वाद", "FC": "पारिवारिक न्यायालय याचिका",
           "WP": "रिट याचिका", "CRL": "आपराधिक प्रकरण", "CR": "आपराधिक प्रकरण", "MA": "विविध आवेदन",
           "MACP": "मोटर दुर्घटना दावा याचिका", "SCC": "लघुवाद प्रकरण", "CC": "परिवाद प्रकरण",
           "SA": "द्वितीय अपील", "FA": "प्रथम अपील", "CA": "दीवानी अपील", "AS": "अपील वाद"},
    "mr": {"RCS": "नियमित दिवाणी दावा", "OS": "मूळ दावा", "CS": "दिवाणी दावा", "FC": "कौटुंबिक न्यायालय अर्ज",
           "WP": "रिट याचिका", "CRL": "फौजदारी प्रकरण", "CR": "फौजदारी प्रकरण", "MA": "विविध अर्ज",
           "MACP": "मोटार अपघात दावा याचिका", "SCC": "लघुवाद प्रकरण", "CC": "फौजदारी तक्रार प्रकरण",
           "SA": "द्वितीय अपील", "FA": "प्रथम अपील", "CA": "दिवाणी अपील", "AS": "अपील दावा"},
    "te": {"RCS": "రెగ్యులర్ సివిల్ దావా", "OS": "ఒరిజినల్ దావా", "CS": "సివిల్ దావా", "FC": "కుటుంబ న్యాయస్థాన పిటిషన్",
           "WP": "రిట్ పిటిషన్", "CRL": "క్రిమినల్ కేసు", "CR": "క్రిమినల్ కేసు", "MA": "ఇతర దరఖాస్తు",
           "MACP": "మోటార్ ప్రమాద క్లెయిమ్ పిటిషన్", "SCC": "చిన్న వ్యాజ్యాల కేసు", "CC": "ఫిర్యాదు కేసు",
           "SA": "రెండవ అప్పీల్", "FA": "మొదటి అప్పీల్", "CA": "సివిల్ అప్పీల్", "AS": "అప్పీల్ దావా"},
    "ta": {"RCS": "வழக்கமான உரிமையியல் வழக்கு", "OS": "அசல் வழக்கு", "CS": "உரிமையியல் வழக்கு",
           "FC": "குடும்ப நீதிமன்ற மனு", "WP": "ரிட் மனு", "CRL": "குற்றவியல் வழக்கு", "CR": "குற்றவியல் வழக்கு",
           "MA": "இதர விண்ணப்பம்", "MACP": "மோட்டார் விபத்து இழப்பீட்டு மனு", "SCC": "சிறு வழக்கு",
           "CC": "புகார் வழக்கு", "SA": "இரண்டாம் மேல்முறையீடு", "FA": "முதல் மேல்முறையீடு",
           "CA": "உரிமையியல் மேல்முறையீடு", "AS": "மேல்முறையீட்டு வழக்கு"},
}
_CASE_NO_WORD = {"hi": "क्र.", "mr": "क्र.", "te": "సంఖ్య", "ta": "எண்"}
_CASE_GENERIC = {"hi": "प्रकरण", "mr": "प्रकरण", "te": "కేసు", "ta": "வழக்கு"}


def case_line(case_number: str, case_type: str = "", lang: str = "en") -> str:
    m = re.match(r"^([A-Za-z]+)[/\-]", case_number or "")
    key = m.group(1).upper() if m else None
    if lang in _CASE_NO_WORD:
        word = _CASE_NO_WORD[lang]
        prefix = _CASE_PREFIXES_L10N[lang].get(key or "")
        return f"{prefix} {word} {case_number}" if prefix else f"{_CASE_GENERIC[lang]} {word} {case_number}"
    prefix = _CASE_PREFIXES.get(key) if key else None
    return f"{prefix} No. {case_number}" if prefix else f"Case No. {case_number}"


def court_lines(court: str, place: Optional[str], lang: str) -> list[str]:
    """'Pune Civil Court, 3rd Joint Civil Judge Senior Division' ->
    'IN THE COURT OF THE 3RD JOINT CIVIL JUDGE SENIOR DIVISION, PUNE CIVIL COURT'."""
    court = (court or "").strip()
    if lang in _COURT_LINE:
        return [_COURT_LINE[lang].format(court=court)]
    parts = [p.strip() for p in court.split(",") if p.strip()]
    desig_idx = next((i for i, p in enumerate(parts) if _DESIGNATION_RE.search(p)), None)
    if desig_idx is not None and len(parts) >= 2:
        designation = parts[desig_idx]
        rest = [p for i, p in enumerate(parts) if i != desig_idx]
        if designation.lower().startswith("the "):
            designation = designation[4:]
        tail = ", ".join(rest)
        line = f"IN THE COURT OF THE {designation.upper()}"
        if tail:
            line += f", {tail.upper()}"
        return [line]
    return [f"IN THE {court.upper()}" if court else "IN THE COURT OF [Name of the court]"]


def _role(p: Optional[PartyInfo], lang: str, default: str) -> str:
    return lb.role_label(p.role if p else default, lang)


def _names(parties: list[PartyInfo], fallback: str) -> str:
    return ", ".join(p.name for p in parties) if parties else fallback


# ─────────────────────────────── fields ───────────────────────────────


def person_label_for(spec: Any, record: CaseRecord) -> str:
    """Who the unknown personal details belong to: the deponent in an affidavit, otherwise the client's role."""
    if spec is None or getattr(spec, "kind", "") == "affidavit":
        return "Deponent"
    cp_ = record.client_party()
    return (cp_.role if cp_ else "") or "Client"


def build_fields(record: CaseRecord, lang: str, *, deponent_name: Optional[str] = None, person_label: str = "Deponent") -> dict[str, str]:
    cp = record.client_party()
    a_side = [p for p in record.parties if p.side == "A"]
    b_side = [p for p in record.parties if p.side == "B"]
    a_role = a_side[0].role if a_side else "Plaintiff"
    b_role = b_side[0].role if b_side else "Defendant"
    name = deponent_name or record.client_name
    is_client = name.strip().lower() == record.client_name.strip().lower()
    place = record.place
    f: dict[str, str] = {
        "court_name": record.court,
        "court_line": " ".join(court_lines(record.court, place, lang)),
        "case_number": record.case_number,
        "case_line": case_line(record.case_number, record.case_type, lang),
        "case_title": record.title,
        "case_type": record.case_type,
        "judge": record.judge or "",
        "place": place or placeholder("Place"),
        "year": str(record.year),
        "date": fmt_date(date.today()),
        "client_name": record.client_name,
        "client_address": record.client_address or placeholder("Client's address"),
        "deponent_name": name,
        "deponent_role": (cp.role if (cp and is_client) else "Deponent"),
        "deponent_age": placeholder(f"{person_label}'s age"),
        "deponent_occupation": placeholder(f"{person_label}'s occupation"),
        "deponent_address": (record.client_address if is_client and record.client_address else placeholder(f"{person_label}'s address")),
        "advocate_name": record.advocate_name,
        "plaintiff": _names(a_side, placeholder(f"{a_role} name")),
        "defendant": _names(b_side, placeholder(f"{b_role} name")),
        "plaintiff_role": a_role,
        "defendant_role": b_role,
        "next_hearing_date": fmt_date(record.next_hearing) if record.next_hearing else "",
        "language": lang,
    }
    return f


# ─────────────────────────────── court-format blocks ───────────────────────────────


def compose_court_header(fields: dict[str, str], lang: str, record: Optional[CaseRecord] = None) -> CourtHeader:
    place = fields.get("place") or None
    lines = court_lines(fields.get("court_name", ""), place if place and not place.startswith("[") else None, lang)
    return CourtHeader(lines=lines, composed=True, kind="court_header")


def _party_detail(p: PartyInfo, record: CaseRecord, fields: dict[str, str], lang: str, full: bool) -> str:
    if not full:
        return ""
    if p.is_client and p.name.strip().lower() == fields.get("deponent_name", "").strip().lower():
        return f"{lb.age_part(lang, fields['deponent_age'])}, {lb.L(lang, 'occupation')}: {fields['deponent_occupation']}, {lb.resident_part(lang, fields['deponent_address'])}"
    if p.is_client:
        addr = record.client_address or placeholder(f"Address of {p.name}")
        return f"{lb.age_part(lang, placeholder('Age'))}, {lb.L(lang, 'occupation')}: {placeholder('Occupation')}, {lb.resident_part(lang, addr)}"
    return placeholder(f"Age, occupation and address of {p.name}")


def compose_cause_title(record: CaseRecord, fields: dict[str, str], lang: str, *, full: bool = False,
                        left_override: Optional[list[Party]] = None, right_override: Optional[list[Party]] = None) -> CauseTitle:
    a = [p for p in record.parties if p.side == "A"]
    b = [p for p in record.parties if p.side == "B"]
    a_role = fields.get("plaintiff_role", "Plaintiff")
    b_role = fields.get("defendant_role", "Defendant")
    left = left_override or [
        Party(name=p.name, role=lb.role_label(p.role, lang), detail=_party_detail(p, record, fields, lang, full)) for p in a
    ] or [Party(name=placeholder(f"{a_role} name"), role=lb.role_label(a_role, lang))]
    right = right_override or [
        Party(name=p.name, role=lb.role_label(p.role, lang), detail=_party_detail(p, record, fields, lang, full)) for p in b
    ] or [Party(name=placeholder(f"{b_role} name"), role=lb.role_label(b_role, lang))]
    return CauseTitle(
        case_line=fields.get("case_line", ""),
        left=left,
        right=right,
        versus=lb.L(lang, "versus"),
        composed=True,
        kind="cause_title",
    )


def compose_heading(spec: DocTypeSpec, fields: dict[str, str], lang: str) -> list[Any]:
    """Document title heading (+ the statutory sub-line where there is a standard one)."""
    kind = spec.kind
    if kind == "affidavit":
        text = lb.L(lang, "affidavit_of", name=fields["deponent_name"].upper() if lang == "en" else fields["deponent_name"])
    elif kind in ("plaint",):
        text = lb.L(lang, "plaint")
    elif kind == "petition":
        text = lb.L(lang, "petition")
    elif kind == "written_statement":
        text = lb.L(lang, "written_statement")
    elif kind == "vakalatnama":
        text = lb.L(lang, "vakalatnama")
    elif kind == "notice":
        text = lb.L(lang, "legal_notice")
    elif kind == "bail":
        text = lb.S(lang, "bail.heading")
    else:
        text = lb.L(lang, spec.heading_key or "case_summary")
    blocks: list[Any] = [Heading(level=1, align="center", underline=True, runs=runs_from_text(text, bold=True), composed=True, kind="title")]
    sub = {
        "plaint": "sub.plaint",
        "written_statement": "sub.ws",
        "affidavit": "sub.affidavit",
    }.get(kind)
    if sub:
        blocks.append(Para(align="center", runs=runs_from_text(lb.S(lang, sub, role=lb.role_label(fields.get("deponent_role", ""), lang))), composed=True, kind="subtitle"))
    return blocks


def compose_affidavit_intro(fields: dict[str, str], lang: str) -> Para:
    role = lb.role_label(fields.get("deponent_role", "Deponent"), lang)
    text = lb.S(
        lang, "affidavit.intro",
        name=fields["deponent_name"], age_part=lb.age_part(lang, fields["deponent_age"]), occupation=fields["deponent_occupation"],
        resident_part=lb.resident_part(lang, fields["deponent_address"]), role=role,
    )
    return Para(runs=runs_from_text(text), composed=True, kind="intro", align="justify")


def compose_affidavit_competence(fields: dict[str, str], lang: str) -> NumberedPara:
    role = lb.role_label(fields.get("deponent_role", "Deponent"), lang)
    return NumberedPara(runs=runs_from_text(lb.S(lang, "affidavit.competence", role=role)), composed=True, kind="competence")


def compose_verification(fields: dict[str, str], lang: str, kind: str, n_paras: int) -> VerificationClause:
    role = lb.role_label(fields.get("deponent_role", "Deponent"), lang)
    place = fields.get("place") or placeholder("Place")
    key = {"affidavit": "affidavit.verification", "bail": "bail.verification"}.get(kind, "plaint.verification")
    text = lb.S(lang, key, name=fields.get("deponent_name", ""), role=role, n=max(n_paras, 1), place=place, year=fields.get("year", ""))
    return VerificationClause(
        heading=lb.L(lang, "verification"),
        runs=runs_from_text(text),
        place=None if place.startswith("[") else place,
        date=None,
        composed=True,
        kind="verification",
    )


def compose_signature(spec: DocTypeSpec, fields: dict[str, str], lang: str) -> SignatureBlock:
    kind = spec.kind
    place = fields.get("place") or ""
    place_v = None if (not place or place.startswith("[")) else place
    adv = fields.get("advocate_name", "")
    role_en = fields.get("deponent_role", "Plaintiff")
    role = lb.role_label(role_en, lang)
    if kind == "affidavit":
        return SignatureBlock(
            place=place_v, date=None,
            signatories=[Signatory(label=lb.L(lang, "deponent"), name=fields.get("deponent_name", ""))],
            attestation=[lb.S(lang, "affidavit.attestation", year=fields.get("year", "")), lb.L(lang, "notary")],
            composed=True, kind="signature",
        )
    if kind == "notice":
        return SignatureBlock(
            place=place_v, date=fields.get("date"),
            signatories=[Signatory(label=lb.L(lang, "advocate").upper() if lang == "en" else lb.L(lang, "advocate"), name=adv, detail=f"Enrolment No. {placeholder('Enrolment number')}")],
            composed=True, kind="signature",
        )
    if kind == "vakalatnama":
        return SignatureBlock(
            place=place_v, date=None,
            signatories=[
                Signatory(label=role.upper() if lang == "en" else role, name=fields.get("deponent_name", "")),
                Signatory(label=lb.L(lang, "accepted"), name=adv, detail=lb.L(lang, "advocate")),
            ],
            composed=True, kind="signature",
        )
    # plaint / petition / written statement / bail: party + advocate for the party
    return SignatureBlock(
        place=place_v, date=None,
        signatories=[
            Signatory(label=role.upper() if lang == "en" else role, name=fields.get("deponent_name", "")),
            Signatory(label=lb.L(lang, "advocate_for", role=role.upper() if lang == "en" else role), name=adv),
        ],
        composed=True, kind="signature",
    )


def compose_annexures(record: CaseRecord, lang: str) -> Optional[AnnexureList]:
    if not record.document_names:
        return None
    items = []
    for i, (doc_id, filename) in enumerate(record.document_names):
        letter = chr(ord("A") + i) if i < 26 else str(i + 1)
        desc = re.sub(r"\.[A-Za-z0-9]{2,4}$", "", filename).replace("_", " ").strip()
        items.append(AnnexureItem(label=f"{lb.L(lang, 'annexure')} {letter}", runs=runs_from_text(desc, [f"d:{doc_id}"]), document_id=doc_id))
    return AnnexureList(heading=lb.L(lang, "annexures"), items=items, composed=True, kind="annexures")


def compose_prayer_tail(fields: dict[str, str], lang: str) -> list[PrayerItem]:
    role = lb.role_label(fields.get("deponent_role", "Plaintiff"), lang)
    return [
        PrayerItem(runs=runs_from_text(lb.S(lang, "prayer.costs", role=role))),
        PrayerItem(runs=runs_from_text(lb.S(lang, "prayer.other"))),
    ]


# ─────────────────────────────── vakalatnama ───────────────────────────────


def compose_vakalatnama_body(fields: dict[str, str], lang: str) -> list[Any]:
    role = lb.role_label(fields.get("deponent_role", "Plaintiff"), lang)
    return [
        Para(runs=runs_from_text(lb.S(lang, "vakalatnama.body", name=fields["deponent_name"], role=role, advocate=fields["advocate_name"])), composed=True, kind="vakalatnama_body", align="justify"),
        Para(runs=runs_from_text(lb.S(lang, "vakalatnama.ratify")), composed=True, kind="vakalatnama_ratify", align="justify"),
        Para(runs=runs_from_text(lb.S(lang, "vakalatnama.witness", place=fields.get("place") or placeholder("Place"), year=fields.get("year", ""))), composed=True, kind="vakalatnama_witness", align="justify"),
    ]


# ─────────────────────────────── notice ───────────────────────────────


def compose_notice_head(record: CaseRecord, fields: dict[str, str], lang: str, subject: str) -> list[Any]:
    adv = fields["advocate_name"]
    blocks: list[Any] = [
        Para(align="center", runs=runs_from_text(adv.upper() if lang == "en" else adv, bold=True), composed=True, kind="letterhead"),
        Para(align="center", runs=runs_from_text(lb.L(lang, "advocate")), composed=True, kind="letterhead"),
        Para(align="center", runs=runs_from_text(placeholder("Advocate's office address, e-mail and phone")), composed=True, kind="letterhead"),
        Para(align="left", runs=runs_from_text(lb.L(lang, "through"), bold=True), composed=True, kind="through"),
        Para(align="right", runs=runs_from_text(f"{lb.L(lang, 'date')}: {fields['date']}"), composed=True, kind="date_line"),
        Para(align="left", runs=runs_from_text(lb.L(lang, "to")), composed=True, kind="to"),
    ]
    targets = record.opposite_parties()
    if targets:
        for p in targets:
            blocks.append(Para(align="left", runs=runs_from_text(p.name, bold=True), composed=True, kind="addressee"))
            blocks.append(Para(align="left", runs=runs_from_text(placeholder(f"Address of {p.name}")), composed=True, kind="addressee"))
    else:
        blocks.append(Para(align="left", runs=runs_from_text(placeholder("Name and address of the person to whom the notice is addressed")), composed=True, kind="addressee"))
    blocks.append(Para(align="left", runs=[Run(text=f"{lb.L(lang, 'subject')}: ", bold=True), Run(text=subject, bold=True)], composed=False, kind="subject"))
    blocks.append(Para(align="left", runs=runs_from_text(lb.L(lang, "sir")), composed=True, kind="salutation"))
    cp = record.client_party()
    address = record.client_address or placeholder("Client's address")
    blocks.append(Para(runs=runs_from_text(lb.S(lang, "notice.opening", client=record.client_name, resident_part=lb.resident_part(lang, address))), composed=True, kind="intro", align="justify"))
    return blocks


def compose_notice_tail(fields: dict[str, str], lang: str, days: int = 15) -> list[Any]:
    return [
        NumberedPara(runs=runs_from_text(lb.S(lang, "notice.closing", days=days)), composed=True, kind="closing"),
        NumberedPara(runs=runs_from_text(lb.S(lang, "notice.copy")), composed=True, kind="copy"),
        Para(align="left", runs=runs_from_text(lb.L(lang, "yours")), composed=True, kind="yours"),
    ]


# ─────────────────────────────── plaint standard paragraphs ───────────────────────────────


def compose_plaint_parties(record: CaseRecord, fields: dict[str, str], lang: str) -> list[NumberedPara]:
    a = [p for p in record.parties if p.side == "A"]
    b = [p for p in record.parties if p.side == "B"]
    out: list[NumberedPara] = []
    ar = lb.role_label(fields.get("plaintiff_role", "Plaintiff"), lang)
    br = lb.role_label(fields.get("defendant_role", "Defendant"), lang)
    for p in a[:3]:
        detail = _party_detail(p, record, fields, lang, True) or placeholder(f"Age, occupation and address of {p.name}")
        out.append(NumberedPara(runs=runs_from_text(lb.S(lang, "plaint.parties_a", role=ar, name=p.name, detail=detail)), composed=True, kind="parties"))
    for p in b[:3]:
        out.append(NumberedPara(runs=runs_from_text(lb.S(lang, "plaint.parties_b", role=br, name=p.name, detail=placeholder(f"Age, occupation and address of {p.name}"))), composed=True, kind="parties"))
    return out


def compose_plaint_standard_tail(lang: str) -> list[NumberedPara]:
    return [
        NumberedPara(runs=runs_from_text(lb.S(lang, "plaint.jurisdiction")), composed=True, kind="jurisdiction"),
        NumberedPara(runs=runs_from_text(lb.S(lang, "plaint.valuation")), composed=True, kind="valuation"),
        NumberedPara(runs=runs_from_text(lb.S(lang, "plaint.limitation")), composed=True, kind="limitation"),
    ]


# ─────────────────────────────── internal documents ───────────────────────────────


def compose_info_table(record: CaseRecord, lang: str) -> Table:
    not_set = lb.S(lang, "info.not_set")
    rows = [
        (lb.S(lang, "info.case_number"), record.case_number),
        (lb.S(lang, "info.court"), record.court),
        (lb.S(lang, "info.judge"), record.judge or not_set),
        (lb.S(lang, "info.client"), record.client_name),
        (lb.S(lang, "info.parties"), "; ".join(f"{p.name} ({lb.role_label(p.role, lang)})" for p in record.parties) or not_set),
        (lb.S(lang, "info.next_hearing"), fmt_date(record.next_hearing) if record.next_hearing else not_set),
    ]
    return Table(
        header_rows=0, borders=True, col_widths_pct=[28, 72],
        rows=[[TableCell(runs=runs_from_text(k, bold=True), bold=True), TableCell(runs=runs_from_text(v, [f"case:{record.case_id}"]))] for k, v in rows],
        composed=True, kind="info_table",
    )


def compose_chronology(record: CaseRecord, lang: str) -> Table:
    """Dated events from the timeline and hearings, oldest first. Undated items come last."""
    rows: list[tuple[tuple, str, str, list[str]]] = []
    for t in record.timeline:
        d = t.get("event_date")
        rows.append(((0, d or "9999"), t["date_text"], t["description"], [t["id"]]))
    for h in record.hearings:
        m = re.search(r"Hearing on (\d{4}-\d{2}-\d{2})", h.text)
        d = m.group(1) if m else "9999"
        rows.append(((0, d), d if m else h.label, h.text.split(" | ", 1)[1] if " | " in h.text else h.text, [h.id]))
    rows.sort(key=lambda r: r[0])
    header = [TableCell(runs=runs_from_text(lb.L(lang, "date_event"), bold=True), bold=True),
              TableCell(runs=runs_from_text(lb.L(lang, "event"), bold=True), bold=True)]
    body = [[TableCell(runs=runs_from_text(dt)), TableCell(runs=runs_from_text(desc, ids))] for _k, dt, desc, ids in rows]
    return Table(header_rows=1, borders=True, col_widths_pct=[24, 76], rows=[header, *body], composed=True, kind="chronology")


def compose_documents_table(record: CaseRecord, lang: str) -> list[Any]:
    out: list[Any] = [Heading(level=2, align="left", runs=runs_from_text(lb.S(lang, "docs.heading"), bold=True), composed=True, kind="docs_heading")]
    if not record.document_names:
        out.append(Para(runs=runs_from_text(lb.S(lang, "docs.none")), composed=True, kind="docs_none"))
    else:
        out.append(Table(
            header_rows=0, borders=True, col_widths_pct=[10, 90],
            rows=[[TableCell(runs=runs_from_text(str(i + 1))), TableCell(runs=runs_from_text(fn, [f"d:{did}"]))] for i, (did, fn) in enumerate(record.document_names)],
            composed=True, kind="documents_table",
        ))
    return out


# ─────────────────────────────── recompose ───────────────────────────────


def recompose(doc: Document, record: Optional[CaseRecord] = None) -> list[str]:
    """Rebuild composed blocks that are still untouched, from `doc.fields`. Returns the ids
    of blocks that changed. A block the advocate edited has composed=False and is left alone."""
    changed: list[str] = []
    lang = doc.language
    f = doc.fields
    n_paras = numbered_para_count(doc)

    def replace(i: int, new: Any) -> None:
        old = doc.blocks[i]
        new.id = old.id
        if old.model_dump() != new.model_dump():
            doc.blocks[i] = new
            changed.append(new.id)

    from .doctypes import get_spec

    spec = get_spec(doc.doc_type)
    for i, b in enumerate(list(doc.blocks)):
        if not getattr(b, "composed", False) or not getattr(b, "kind", None):
            continue
        kind = b.kind
        try:
            if kind == "court_header":
                replace(i, compose_court_header(f, lang))
            elif kind == "intro" and spec and spec.kind == "affidavit":
                replace(i, compose_affidavit_intro(f, lang))
            elif kind == "competence":
                replace(i, compose_affidavit_competence(f, lang))
            elif kind == "verification" and spec:
                # n counts the paragraphs BEFORE the verification clause
                n = sum(1 for x in doc.blocks[:i] if x.type == "numbered_para")
                replace(i, compose_verification(f, lang, spec.kind, n))
            elif kind == "cause_title" and record is not None:
                full = spec is not None and spec.kind in ("plaint", "petition")
                replace(i, compose_cause_title(record, f, lang, full=full))
            elif kind == "signature" and spec:
                replace(i, compose_signature(spec, f, lang))
        except Exception:  # never let a recompose problem lose the document
            continue
    return changed
