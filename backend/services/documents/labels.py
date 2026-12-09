"""
Localised wording for the blocks that CODE composes (court header prefix, cause title,
verification clause, signature, vakalatnama text, standard notice paragraphs).

Full sentence templates exist for English, Hindi, Marathi, Telugu and Tamil. The other
registry languages get localised short labels (versus / place / date / deponent / ...) and
fall back to English for full sentences; the document response then carries a plain
"standard clauses are in English" note, and Translate converts them.

Proper nouns (court names, party names, case numbers) are never translated by code.
"""

from __future__ import annotations

import re

from typing import Any

# ──────────────────────────────── short labels ────────────────────────────────

_EN = {
    "versus": "Versus",
    "place": "Place",
    "date": "Date",
    "deponent": "DEPONENT",
    "verification": "VERIFICATION",
    "prayer": "PRAYER",
    "annexures": "LIST OF DOCUMENTS / ANNEXURES",
    "in_court_of": "IN THE COURT OF",
    "affidavit": "AFFIDAVIT",
    "affidavit_of": "AFFIDAVIT OF {name}",
    "plaint": "PLAINT",
    "petition": "PETITION",
    "written_statement": "WRITTEN STATEMENT",
    "vakalatnama": "VAKALATNAMA",
    "legal_notice": "LEGAL NOTICE",
    "bail_application": "APPLICATION FOR BAIL",
    "advocate_for": "ADVOCATE FOR THE {role}",
    "advocate": "ADVOCATE",
    "accepted": "ACCEPTED",
    "client_sign": "{role}",
    "notary": "NOTARY PUBLIC / OATH COMMISSIONER",
    "to": "To,",
    "subject": "Subject",
    "through": "THROUGH REGISTERED A.D. / SPEED POST / E-MAIL",
    "sir": "Sir / Madam,",
    "yours": "Yours faithfully,",
    "age_years": "aged about {age} years",
    "occupation": "Occupation",
    "resident_of": "resident of {address}",
    "document_label": "Document",
    "annexure": "Annexure",
    "date_event": "Date",
    "event": "Event",
    "source": "Source",
    "chronology": "CHRONOLOGY OF EVENTS",
    "case_brief": "CASE BRIEF",
    "case_summary": "CASE SUMMARY",
    "consultation_notes": "CONSULTATION NOTES",
    "preparation_notes": "HEARING PREPARATION NOTES",
}

_LABELS: dict[str, dict[str, str]] = {
    "en": _EN,
    "hi": {
        "versus": "बनाम", "place": "स्थान", "date": "दिनांक", "deponent": "शपथकर्ता",
        "verification": "सत्यापन", "prayer": "प्रार्थना", "annexures": "संलग्न दस्तावेजों की सूची",
        "in_court_of": "न्यायालय में", "affidavit": "शपथ-पत्र", "affidavit_of": "{name} का शपथ-पत्र",
        "plaint": "वाद-पत्र", "petition": "याचिका", "written_statement": "लिखित कथन",
        "vakalatnama": "वकालतनामा", "legal_notice": "विधिक नोटिस", "bail_application": "जमानत आवेदन",
        "advocate_for": "{role} के अधिवक्ता", "advocate": "अधिवक्ता", "accepted": "स्वीकृत",
        "notary": "नोटरी पब्लिक / शपथ आयुक्त", "to": "प्रति,", "subject": "विषय",
        "through": "रजिस्टर्ड ए.डी. / स्पीड पोस्ट / ई-मेल द्वारा", "sir": "महोदय / महोदया,",
        "yours": "भवदीय,", "annexure": "संलग्नक", "date_event": "दिनांक", "event": "घटना", "source": "स्रोत",
        "chronology": "घटनाक्रम", "case_brief": "प्रकरण संक्षेप", "case_summary": "प्रकरण सारांश",
        "consultation_notes": "परामर्श टिप्पणियाँ", "preparation_notes": "सुनवाई की तैयारी के नोट्स",
    },
    "mr": {
        "versus": "विरुद्ध", "place": "ठिकाण", "date": "दिनांक", "deponent": "प्रतिज्ञापत्रकर्ता",
        "verification": "पडताळणी", "prayer": "प्रार्थना", "annexures": "सोबत जोडलेल्या कागदपत्रांची यादी",
        "in_court_of": "न्यायालयात", "affidavit": "प्रतिज्ञापत्र", "affidavit_of": "{name} यांचे प्रतिज्ञापत्र",
        "plaint": "दावा अर्ज", "petition": "याचिका", "written_statement": "लेखी निवेदन",
        "vakalatnama": "वकालतनामा", "legal_notice": "कायदेशीर नोटीस", "bail_application": "जामीन अर्ज",
        "advocate_for": "{role} यांचे वकील", "advocate": "वकील", "accepted": "मान्य",
        "notary": "नोटरी / शपथ आयुक्त", "to": "प्रति,", "subject": "विषय",
        "through": "रजिस्टर्ड ए.डी. / स्पीड पोस्ट / ई-मेलद्वारे", "sir": "महोदय / महोदया,",
        "yours": "आपला विश्वासू,", "annexure": "सोबत", "date_event": "दिनांक", "event": "घटना", "source": "स्रोत",
        "chronology": "घटनाक्रम", "case_brief": "प्रकरण संक्षेप", "case_summary": "प्रकरण सारांश",
        "consultation_notes": "सल्लामसलत टिपा", "preparation_notes": "सुनावणीच्या तयारीच्या टिपा",
    },
    "te": {
        "versus": "వర్సెస్", "place": "స్థలం", "date": "తేదీ", "deponent": "ప్రమాణకర్త",
        "verification": "ధృవీకరణ", "prayer": "ప్రార్థన", "annexures": "జతపరిచిన పత్రాల జాబితా",
        "in_court_of": "న్యాయస్థానంలో", "affidavit": "ప్రమాణ పత్రం (అఫిడవిట్)", "affidavit_of": "{name} ప్రమాణ పత్రం",
        "plaint": "దావా పిటిషన్", "petition": "పిటిషన్", "written_statement": "వ్రాతపూర్వక ప్రకటన",
        "vakalatnama": "వకాలత్‌నామా", "legal_notice": "న్యాయపరమైన నోటీసు", "bail_application": "బెయిల్ దరఖాస్తు",
        "advocate_for": "{role} తరఫు న్యాయవాది", "advocate": "న్యాయవాది", "accepted": "అంగీకరించబడినది",
        "notary": "నోటరీ పబ్లిక్ / ప్రమాణ కమిషనర్", "to": "వారికి,", "subject": "విషయం",
        "through": "రిజిస్టర్డ్ ఏ.డి. / స్పీడ్ పోస్ట్ / ఈ-మెయిల్ ద్వారా", "sir": "అయ్యా / అమ్మా,",
        "yours": "భవదీయులు,", "annexure": "జత పత్రం", "date_event": "తేదీ", "event": "సంఘటన", "source": "ఆధారం",
        "chronology": "సంఘటనల క్రమం", "case_brief": "కేసు సంక్షిప్తం", "case_summary": "కేసు సారాంశం",
        "consultation_notes": "సంప్రదింపు గమనికలు", "preparation_notes": "విచారణ సన్నాహక గమనికలు",
    },
    "ta": {
        "versus": "எதிர்", "place": "இடம்", "date": "தேதி", "deponent": "உறுதிமொழியாளர்",
        "verification": "சரிபார்ப்பு", "prayer": "கோரிக்கை", "annexures": "இணைப்பு ஆவணங்களின் பட்டியல்",
        "in_court_of": "நீதிமன்றத்தில்", "affidavit": "பிரமாணப் பத்திரம்", "affidavit_of": "{name} அவர்களின் பிரமாணப் பத்திரம்",
        "plaint": "வாதுரை மனு", "petition": "மனு", "written_statement": "எழுத்துப்பூர்வ பதில்",
        "vakalatnama": "வக்காலத்து", "legal_notice": "சட்டப்பூர்வ அறிவிப்பு", "bail_application": "ஜாமீன் மனு",
        "advocate_for": "{role} சார்பில் வழக்கறிஞர்", "advocate": "வழக்கறிஞர்", "accepted": "ஏற்கப்பட்டது",
        "notary": "நோட்டரி பப்ளிக் / பிரமாண ஆணையர்", "to": "பெறுநர்,", "subject": "பொருள்",
        "through": "பதிவு அஞ்சல் / விரைவு அஞ்சல் / மின்னஞ்சல் மூலம்", "sir": "ஐயா / அம்மா,",
        "yours": "தங்கள் உண்மையுள்ள,", "annexure": "இணைப்பு", "date_event": "தேதி", "event": "நிகழ்வு", "source": "ஆதாரம்",
        "chronology": "நிகழ்வுகளின் காலவரிசை", "case_brief": "வழக்குச் சுருக்கம்", "case_summary": "வழக்கு சாரம்",
        "consultation_notes": "ஆலோசனைக் குறிப்புகள்", "preparation_notes": "விசாரணைத் தயாரிப்புக் குறிப்புகள்",
    },
    # Short labels only (full sentences fall back to English).
    "kn": {"versus": "ವಿರುದ್ಧ", "place": "ಸ್ಥಳ", "date": "ದಿನಾಂಕ", "deponent": "ಪ್ರಮಾಣ ಮಾಡಿದವರು", "verification": "ಪರಿಶೀಲನೆ", "prayer": "ಪ್ರಾರ್ಥನೆ", "annexures": "ಲಗತ್ತಿಸಿದ ದಾಖಲೆಗಳ ಪಟ್ಟಿ", "affidavit": "ಪ್ರಮಾಣ ಪತ್ರ", "vakalatnama": "ವಕಾಲತ್ತು"},
    "ml": {"versus": "എതിരെ", "place": "സ്ഥലം", "date": "തീയതി", "deponent": "സത്യവാങ്മൂലം നൽകുന്നയാൾ", "verification": "സ്ഥിരീകരണം", "prayer": "അപേക്ഷ", "annexures": "ഉള്ളടക്ക രേഖകളുടെ പട്ടിക", "affidavit": "സത്യവാങ്മൂലം", "vakalatnama": "വക്കാലത്ത്"},
    "gu": {"versus": "વિરુદ્ધ", "place": "સ્થળ", "date": "તારીખ", "deponent": "સોગંદનામું કરનાર", "verification": "ખરાઈ", "prayer": "પ્રાર્થના", "annexures": "સામેલ દસ્તાવેજોની યાદી", "affidavit": "સોગંદનામું", "vakalatnama": "વકાલતનામું"},
    "bn": {"versus": "বনাম", "place": "স্থান", "date": "তারিখ", "deponent": "হলফনামাকারী", "verification": "সত্যাপন", "prayer": "প্রার্থনা", "annexures": "সংযুক্ত নথির তালিকা", "affidavit": "হলফনামা", "vakalatnama": "ওকালতনামা"},
    "pa": {"versus": "ਬਨਾਮ", "place": "ਸਥਾਨ", "date": "ਮਿਤੀ", "deponent": "ਹਲਫ਼ਨਾਮਾ ਕਰਤਾ", "verification": "ਤਸਦੀਕ", "prayer": "ਬੇਨਤੀ", "annexures": "ਨੱਥੀ ਦਸਤਾਵੇਜ਼ਾਂ ਦੀ ਸੂਚੀ", "affidavit": "ਹਲਫ਼ਨਾਮਾ", "vakalatnama": "ਵਕਾਲਤਨਾਮਾ"},
    "od": {"versus": "ବିରୁଦ୍ଧରେ", "place": "ସ୍ଥାନ", "date": "ତାରିଖ", "deponent": "ଶପଥକାରୀ", "verification": "ଯାଞ୍ଚ", "prayer": "ପ୍ରାର୍ଥନା", "annexures": "ସଂଲଗ୍ନ ଦସ୍ତାବିଜ ତାଲିକା", "affidavit": "ଶପଥପତ୍ର", "vakalatnama": "ଓକିଲାତନାମା"},
    # Other scheduled languages: short labels (Bodo, Manipuri and Santali fall back to English labels).
    "ur": {"versus": "بنام", "place": "مقام", "date": "تاریخ", "deponent": "حلف دہندہ", "verification": "تصدیق", "prayer": "استدعا", "annexures": "منسلکہ دستاویزات کی فہرست", "affidavit": "حلف نامہ", "vakalatnama": "وکالت نامہ"},
    "as": {"versus": "বনাম", "place": "স্থান", "date": "তাৰিখ", "deponent": "শপতকাৰী", "verification": "সত্যাপন", "prayer": "প্ৰাৰ্থনা", "annexures": "সংলগ্ন নথিৰ তালিকা", "affidavit": "শপতপত্ৰ", "vakalatnama": "ওকালতনামা"},
    "ne": {"versus": "विरुद्ध", "place": "स्थान", "date": "मिति", "deponent": "शपथकर्ता", "verification": "प्रमाणीकरण", "prayer": "प्रार्थना", "annexures": "संलग्न कागजातको सूची", "affidavit": "शपथपत्र", "vakalatnama": "वकालतनामा"},
    "kok": {"versus": "विरुद्ध", "place": "सुवात", "date": "तारीख", "deponent": "प्रतिज्ञापत्रकार", "verification": "पडताळणी", "prayer": "विनंती", "annexures": "जोडिल्ल्या दस्तावेजांची वळेरी", "affidavit": "प्रतिज्ञापत्र", "vakalatnama": "वकालतनामो"},
    "mai": {"versus": "बनाम", "place": "स्थान", "date": "तिथि", "deponent": "शपथकर्ता", "verification": "सत्यापन", "prayer": "प्रार्थना", "annexures": "संलग्न दस्तावेजक सूची", "affidavit": "शपथ-पत्र", "vakalatnama": "वकालतनामा"},
    "doi": {"versus": "बनाम", "place": "थाहर", "date": "तरीक", "deponent": "शपथकर्ता", "verification": "तस्दीक", "prayer": "अर्ज़", "annexures": "नत्थी दस्तावेज़ें दी सूची", "affidavit": "हलफ़नामा", "vakalatnama": "वकालतनामा"},
    "sa": {"versus": "विरुद्धम्", "place": "स्थानम्", "date": "दिनाङ्कः", "deponent": "शपथकर्ता", "verification": "सत्यापनम्", "prayer": "प्रार्थना", "annexures": "संलग्नप्रलेखानां सूची", "affidavit": "शपथपत्रम्", "vakalatnama": "वकालतनामा"},
    "sd": {"versus": "بنام", "place": "هنڌ", "date": "تاريخ", "deponent": "حلف ڏيندڙ", "verification": "تصديق", "prayer": "گذارش", "annexures": "شامل دستاويزن جي فهرست", "affidavit": "حلف نامو", "vakalatnama": "وڪالت نامو"},
    "ks": {"versus": "بنام", "place": "جاے", "date": "تاریخ", "deponent": "حلف دہندہ", "verification": "تصدیق", "prayer": "استدعا", "annexures": "منسلکہ دستاویزات", "affidavit": "حلف نامہ", "vakalatnama": "وکالت نامہ"},
}

# ──────────────────────────────── party roles ────────────────────────────────

_ROLES: dict[str, dict[str, str]] = {
    "hi": {"plaintiff": "वादी", "defendant": "प्रतिवादी", "petitioner": "याचिकाकर्ता", "respondent": "प्रत्यर्थी",
           "applicant": "आवेदक", "appellant": "अपीलकर्ता", "complainant": "परिवादी", "accused": "अभियुक्त",
           "deponent": "शपथकर्ता", "client": "मुवक्किल", "non-applicant": "अनावेदक"},
    "mr": {"plaintiff": "वादी", "defendant": "प्रतिवादी", "petitioner": "याचिकाकर्ता", "respondent": "प्रतिवादी",
           "applicant": "अर्जदार", "appellant": "अपीलकर्ता", "complainant": "फिर्यादी", "accused": "आरोपी",
           "deponent": "प्रतिज्ञापत्रकर्ता", "client": "अशील", "non-applicant": "गैरअर्जदार"},
    "te": {"plaintiff": "వాది", "defendant": "ప్రతివాది", "petitioner": "పిటిషనర్", "respondent": "ప్రతివాది",
           "applicant": "దరఖాస్తుదారు", "appellant": "అప్పీలుదారు", "complainant": "ఫిర్యాదుదారు", "accused": "నిందితుడు",
           "deponent": "ప్రమాణకర్త", "client": "క్లయింట్", "non-applicant": "ప్రతివాది"},
    "ta": {"plaintiff": "வாதி", "defendant": "பிரதிவாதி", "petitioner": "மனுதாரர்", "respondent": "எதிர்மனுதாரர்",
           "applicant": "விண்ணப்பதாரர்", "appellant": "மேல்முறையீட்டாளர்", "complainant": "புகார்தாரர்", "accused": "குற்றம்சாட்டப்பட்டவர்",
           "deponent": "உறுதிமொழியாளர்", "client": "கட்சிக்காரர்", "non-applicant": "எதிர்மனுதாரர்"},
}

# ──────────────────────────────── sentences ────────────────────────────────

_SENT_EN = {
    "affidavit.intro": "I, {name}, {age_part}, Occupation: {occupation}, {resident_part}, the {role} in the above matter, do hereby solemnly affirm and state on oath as under:",
    "affidavit.competence": "That I am the {role} in the above matter and, as such, I am well acquainted with the facts and circumstances of the case and am competent to swear this affidavit.",
    "affidavit.verification": "I, the above-named deponent, do hereby verify that the contents of paragraphs 1 to {n} of my above affidavit are true and correct to my knowledge and belief, that nothing material has been concealed therefrom, and that no part of it is false. Verified at {place} on this ____ day of ____________, {year}.",
    "affidavit.attestation": "Solemnly affirmed and signed before me on this ____ day of ____________, {year}, by the above-named deponent, who is identified to me by the advocate.",
    "plaint.intro": "The Plaintiff above named most respectfully submits as under:",
    "plaint.shewith": "MOST RESPECTFULLY SHEWETH:",
    "plaint.verification": "I, {name}, the {role} above named, do hereby verify that the contents of paragraphs 1 to {n} of the above plaint are true and correct to my knowledge and belief, and that nothing material has been concealed therefrom. Verified at {place} on this ____ day of ____________, {year}.",
    "petition.intro": "The Petitioner above named most respectfully submits as under:",
    "ws.intro": "The Defendant above named most respectfully submits his/her written statement as under:",
    "bail.intro": "The Applicant above named most respectfully submits as under:",
    "vakalatnama.body": "KNOW ALL PERSONS BY THESE PRESENTS that I/We, {name}, the {role} in the above matter, do hereby appoint and retain {advocate}, Advocate (hereinafter called \"the Advocate\"), to appear, act and plead for me/us in the above matter and in all proceedings arising from it; to sign, file and verify pleadings, applications, appeals, petitions and other documents; to produce and examine witnesses; to compromise, refer to arbitration or withdraw the matter with my/our written consent; to receive and give receipts for money, documents and process; to appoint another advocate with power to act under this Vakalatnama; and generally to do all lawful acts necessary for the conduct of the matter.",
    "vakalatnama.ratify": "I/We agree to ratify and abide by all acts done by the Advocate in pursuance of this authority.",
    "vakalatnama.witness": "IN WITNESS WHEREOF I/We have set my/our hand to this Vakalatnama at {place} on this ____ day of ____________, {year}.",
    "notice.opening": "Under instructions from and on behalf of my client, {client}, {resident_part}, I hereby serve upon you the following Legal Notice:",
    "notice.closing": "You are hereby called upon to comply with the above within {days} days of receipt of this notice, failing which my client shall be constrained to initiate appropriate legal proceedings against you at your risk as to costs and consequences.",
    "notice.copy": "A copy of this notice has been retained in my office for record.",
    "bail.verification": "I, {name}, the Applicant above named, do hereby verify that the contents of paragraphs 1 to {n} of the above application are true and correct to my knowledge and belief. Verified at {place} on this ____ day of ____________, {year}.",
}

_SENT: dict[str, dict[str, str]] = {
    "en": _SENT_EN,
    "hi": {
        "affidavit.intro": "मैं, {name}, {age_part}, व्यवसाय: {occupation}, {resident_part}, उपरोक्त मामले में {role}, सत्यनिष्ठा से शपथपूर्वक कथन करता/करती हूँ कि:",
        "affidavit.competence": "यह कि मैं उपरोक्त मामले में {role} हूँ और इस नाते मामले के तथ्यों एवं परिस्थितियों से भली-भाँति परिचित हूँ तथा यह शपथ-पत्र देने के लिए सक्षम हूँ।",
        "affidavit.verification": "मैं, उपरोक्त शपथकर्ता, सत्यापित करता/करती हूँ कि मेरे उपरोक्त शपथ-पत्र के पैरा 1 से {n} तक की अंतर्वस्तु मेरी जानकारी और विश्वास के अनुसार सत्य एवं सही है, इसमें कुछ भी महत्वपूर्ण छिपाया नहीं गया है और इसका कोई भाग असत्य नहीं है। {place} में आज दिनांक ____ / ____ / {year} को सत्यापित किया।",
        "affidavit.attestation": "उपरोक्त शपथकर्ता द्वारा मेरे समक्ष आज दिनांक ____ / ____ / {year} को शपथपूर्वक पुष्टि की गई एवं हस्ताक्षर किए गए, जिनकी पहचान अधिवक्ता द्वारा की गई।",
        "plaint.intro": "उपरोक्त वादी सविनय निवेदन करता/करती है कि:",
        "plaint.shewith": "सविनय निवेदन है कि:",
        "plaint.verification": "मैं, {name}, उपरोक्त {role}, सत्यापित करता/करती हूँ कि उपरोक्त वाद-पत्र के पैरा 1 से {n} तक की अंतर्वस्तु मेरी जानकारी और विश्वास के अनुसार सत्य एवं सही है और इसमें कुछ भी महत्वपूर्ण छिपाया नहीं गया है। {place} में आज दिनांक ____ / ____ / {year} को सत्यापित किया।",
        "petition.intro": "उपरोक्त याचिकाकर्ता सविनय निवेदन करता/करती है कि:",
        "ws.intro": "उपरोक्त प्रतिवादी अपना लिखित कथन सविनय निम्नानुसार प्रस्तुत करता/करती है:",
        "bail.intro": "उपरोक्त आवेदक सविनय निवेदन करता/करती है कि:",
        "vakalatnama.body": "सर्वसाधारण को सूचित किया जाता है कि मैं/हम, {name}, उपरोक्त मामले में {role}, एतद्द्वारा {advocate}, अधिवक्ता (जिन्हें आगे \"अधिवक्ता\" कहा गया है) को उपरोक्त मामले तथा उससे उत्पन्न समस्त कार्यवाहियों में मेरी/हमारी ओर से उपस्थित होने, कार्य करने और पैरवी करने; अभिवचन, आवेदन, अपील, याचिकाएँ एवं अन्य दस्तावेज हस्ताक्षरित करने, दाखिल करने और सत्यापित करने; गवाह पेश करने एवं उनकी परीक्षा कराने; मेरी/हमारी लिखित सहमति से समझौता करने, मध्यस्थता हेतु भेजने या मामला वापस लेने; धन, दस्तावेज एवं प्रक्रिया प्राप्त करने तथा उसकी रसीद देने; इस वकालतनामे के अंतर्गत कार्य करने हेतु किसी अन्य अधिवक्ता को नियुक्त करने; और सामान्यतः मामले के संचालन हेतु सभी विधिसम्मत कार्य करने के लिए नियुक्त एवं अभिनियोजित करता/करते हैं।",
        "vakalatnama.ratify": "मैं/हम इस प्राधिकार के अंतर्गत अधिवक्ता द्वारा किए गए सभी कार्यों का अनुमोदन करता/करते हैं और उनसे बाध्य रहूँगा/रहेंगे।",
        "vakalatnama.witness": "इसके साक्ष्य में मैंने/हमने {place} में आज दिनांक ____ / ____ / {year} को इस वकालतनामे पर हस्ताक्षर किए।",
        "notice.opening": "अपने मुवक्किल {client}, {resident_part}, के निर्देश पर एवं उनकी ओर से मैं आपको निम्नलिखित विधिक नोटिस देता/देती हूँ:",
        "notice.closing": "आपसे अपेक्षा है कि इस नोटिस की प्राप्ति से {days} दिनों के भीतर उपरोक्त का पालन करें, अन्यथा मेरे मुवक्किल को आपके विरुद्ध उचित विधिक कार्यवाही करने के लिए बाध्य होना पड़ेगा, जिसके खर्च और परिणामों की जिम्मेदारी आपकी होगी।",
        "notice.copy": "इस नोटिस की एक प्रति अभिलेख हेतु मेरे कार्यालय में रखी गई है।",
        "bail.verification": "मैं, {name}, उपरोक्त आवेदक, सत्यापित करता/करती हूँ कि उपरोक्त आवेदन के पैरा 1 से {n} तक की अंतर्वस्तु मेरी जानकारी और विश्वास के अनुसार सत्य एवं सही है। {place} में आज दिनांक ____ / ____ / {year} को सत्यापित किया।",
    },
    "mr": {
        "affidavit.intro": "मी, {name}, {age_part}, व्यवसाय: {occupation}, {resident_part}, वरील प्रकरणातील {role}, शपथेवर खालीलप्रमाणे कथन करतो/करते:",
        "affidavit.competence": "की, मी वरील प्रकरणात {role} आहे आणि त्या नात्याने प्रकरणातील तथ्ये व परिस्थितीची मला पूर्ण माहिती आहे, तसेच हे प्रतिज्ञापत्र करण्यास मी सक्षम आहे.",
        "affidavit.verification": "मी, वरील प्रतिज्ञापत्रकर्ता, पडताळणी करतो/करते की, माझ्या वरील प्रतिज्ञापत्रातील परिच्छेद क्र. 1 ते {n} मधील मजकूर माझ्या माहितीनुसार व विश्वासानुसार खरा व बरोबर आहे, त्यातून कोणतीही महत्त्वाची बाब लपवलेली नाही आणि त्यातील कोणताही भाग खोटा नाही. {place} येथे आज दिनांक ____ / ____ / {year} रोजी पडताळणी केली.",
        "affidavit.attestation": "वरील प्रतिज्ञापत्रकर्त्याने माझ्यासमक्ष आज दिनांक ____ / ____ / {year} रोजी शपथेवर पुष्टी करून स्वाक्षरी केली; त्यांची ओळख वकिलांनी पटवली.",
        "plaint.intro": "वरील वादी आदरपूर्वक निवेदन करतो/करते की:",
        "plaint.shewith": "आदरपूर्वक निवेदन आहे की:",
        "plaint.verification": "मी, {name}, वरील {role}, पडताळणी करतो/करते की, वरील दावा अर्जातील परिच्छेद क्र. 1 ते {n} मधील मजकूर माझ्या माहितीनुसार व विश्वासानुसार खरा व बरोबर आहे आणि त्यातून कोणतीही महत्त्वाची बाब लपवलेली नाही. {place} येथे आज दिनांक ____ / ____ / {year} रोजी पडताळणी केली.",
        "petition.intro": "वरील याचिकाकर्ता आदरपूर्वक निवेदन करतो/करते की:",
        "ws.intro": "वरील प्रतिवादी आपले लेखी निवेदन आदरपूर्वक खालीलप्रमाणे सादर करतो/करते:",
        "bail.intro": "वरील अर्जदार आदरपूर्वक निवेदन करतो/करते की:",
        "vakalatnama.body": "सर्वांना कळविण्यात येते की, मी/आम्ही, {name}, वरील प्रकरणातील {role}, याद्वारे {advocate}, वकील (यापुढे \"वकील\" म्हणून संबोधलेले) यांना वरील प्रकरणात व त्यातून उद्भवणाऱ्या सर्व कार्यवाहीत माझ्या/आमच्या वतीने हजर राहण्यासाठी, काम पाहण्यासाठी व बाजू मांडण्यासाठी; दावे, अर्ज, अपिले, याचिका व इतर कागदपत्रांवर स्वाक्षरी करणे, ती दाखल करणे व त्यांची पडताळणी करणे; साक्षीदार सादर करणे व त्यांची तपासणी करणे; माझ्या/आमच्या लेखी संमतीने तडजोड करणे, लवादाकडे पाठवणे किंवा प्रकरण मागे घेणे; पैसे, कागदपत्रे व बजावणी स्वीकारणे व त्यांच्या पावत्या देणे; या वकालतनाम्यानुसार काम करण्यासाठी दुसऱ्या वकिलाची नेमणूक करणे; आणि सर्वसाधारणपणे प्रकरणाच्या संचालनासाठी आवश्यक सर्व कायदेशीर कृत्ये करण्यासाठी नेमतो/नेमतात आणि अधिकृत करतो/करतात.",
        "vakalatnama.ratify": "या अधिकारान्वये वकिलांनी केलेल्या सर्व कृत्यांना मी/आम्ही मान्यता देतो/देतात आणि ती मला/आम्हाला बंधनकारक राहतील.",
        "vakalatnama.witness": "याचे साक्षीदाखल मी/आम्ही {place} येथे आज दिनांक ____ / ____ / {year} रोजी या वकालतनाम्यावर स्वाक्षरी केली.",
        "notice.opening": "माझे अशील {client}, {resident_part}, यांच्या सूचनेनुसार व त्यांच्या वतीने मी आपणास खालील कायदेशीर नोटीस देत आहे:",
        "notice.closing": "आपण या नोटीशीच्या प्राप्तीपासून {days} दिवसांच्या आत वरील गोष्टींचे पालन करावे, अन्यथा माझ्या अशिलास आपल्याविरुद्ध योग्य कायदेशीर कार्यवाही सुरू करणे भाग पडेल, ज्याचा खर्च व परिणामांची जबाबदारी आपली राहील.",
        "notice.copy": "या नोटीशीची एक प्रत नोंदीसाठी माझ्या कार्यालयात ठेवली आहे.",
        "bail.verification": "मी, {name}, वरील अर्जदार, पडताळणी करतो/करते की, वरील अर्जातील परिच्छेद क्र. 1 ते {n} मधील मजकूर माझ्या माहितीनुसार व विश्वासानुसार खरा व बरोबर आहे. {place} येथे आज दिनांक ____ / ____ / {year} रोजी पडताळणी केली.",
    },
    "te": {
        "affidavit.intro": "నేను, {name}, {age_part}, వృత్తి: {occupation}, {resident_part}, పై వ్యవహారంలో {role}ను, ఈ క్రింది విధంగా ప్రమాణపూర్వకంగా తెలియజేస్తున్నాను:",
        "affidavit.competence": "నేను పై వ్యవహారంలో {role}ను; ఆ హోదాలో కేసు యొక్క వాస్తవాలు మరియు పరిస్థితులు నాకు బాగా తెలుసు, ఈ ప్రమాణ పత్రం ఇవ్వడానికి నేను సమర్థుడను/సమర్థురాలను.",
        "affidavit.verification": "పై ప్రమాణకర్తనైన నేను, నా పై ప్రమాణ పత్రంలోని పేరా 1 నుండి {n} వరకు గల విషయాలు నాకు తెలిసినంత వరకు మరియు నమ్మకం మేరకు నిజమైనవి, సరైనవి అని, వాటిలో ఏ ముఖ్యమైన విషయమూ దాచబడలేదని, ఏ భాగమూ అసత్యం కాదని ధృవీకరిస్తున్నాను. {place}లో ఈ రోజు ____ / ____ / {year} తేదీన ధృవీకరించబడింది.",
        "affidavit.attestation": "పై ప్రమాణకర్త నా ఎదుట ఈ రోజు ____ / ____ / {year} తేదీన ప్రమాణపూర్వకంగా ధృవీకరించి సంతకం చేశారు; వారిని న్యాయవాది గుర్తించారు.",
        "plaint.intro": "పై వాది గౌరవపూర్వకంగా ఈ క్రింది విధంగా మనవి చేసుకుంటున్నారు:",
        "plaint.shewith": "గౌరవపూర్వకంగా మనవి:",
        "plaint.verification": "నేను, {name}, పై {role}ను, పై దావాలోని పేరా 1 నుండి {n} వరకు గల విషయాలు నాకు తెలిసినంత వరకు మరియు నమ్మకం మేరకు నిజమైనవి, సరైనవి అని, వాటిలో ఏ ముఖ్యమైన విషయమూ దాచబడలేదని ధృవీకరిస్తున్నాను. {place}లో ఈ రోజు ____ / ____ / {year} తేదీన ధృవీకరించబడింది.",
        "petition.intro": "పై పిటిషనర్ గౌరవపూర్వకంగా ఈ క్రింది విధంగా మనవి చేసుకుంటున్నారు:",
        "ws.intro": "పై ప్రతివాది తన వ్రాతపూర్వక ప్రకటనను గౌరవపూర్వకంగా ఈ క్రింది విధంగా సమర్పిస్తున్నారు:",
        "bail.intro": "పై దరఖాస్తుదారు గౌరవపూర్వకంగా ఈ క్రింది విధంగా మనవి చేసుకుంటున్నారు:",
        "vakalatnama.body": "అందరికీ తెలియజేయునది ఏమనగా, నేను/మేము, {name}, పై వ్యవహారంలో {role}ను/ము, పై వ్యవహారంలో మరియు దాని నుండి ఉత్పన్నమయ్యే అన్ని చర్యలలో నా/మా తరఫున హాజరై, వాదించుటకు, పిటిషన్లు, దరఖాస్తులు, అప్పీళ్లు మరియు ఇతర పత్రాలపై సంతకం చేసి దాఖలు చేయుటకు మరియు ధృవీకరించుటకు; సాక్షులను ప్రవేశపెట్టి విచారించుటకు; నా/మా లిఖితపూర్వక అనుమతితో రాజీ చేయుటకు, మధ్యవర్తిత్వానికి పంపుటకు లేదా వ్యవహారాన్ని ఉపసంహరించుటకు; డబ్బు, పత్రాలు మరియు ప్రక్రియలను స్వీకరించి రసీదులు ఇచ్చుటకు; ఈ వకాలత్‌నామా క్రింద వ్యవహరించుటకు మరొక న్యాయవాదిని నియమించుటకు; మరియు సాధారణంగా వ్యవహార నిర్వహణకు అవసరమైన అన్ని చట్టబద్ధమైన చర్యలు చేయుటకు {advocate}, న్యాయవాది (ఇకపై \"న్యాయవాది\" అని పిలువబడును) వారిని నియమించుచున్నాను/ము.",
        "vakalatnama.ratify": "ఈ అధికారం క్రింద న్యాయవాది చేసిన అన్ని చర్యలను నేను/మేము ఆమోదిస్తున్నాను/ము మరియు అవి నాకు/మాకు కట్టుబడి ఉంటాయి.",
        "vakalatnama.witness": "దీనికి సాక్ష్యంగా నేను/మేము {place}లో ఈ రోజు ____ / ____ / {year} తేదీన ఈ వకాలత్‌నామాపై సంతకం చేశాను/ము.",
        "notice.opening": "నా క్లయింట్ {client}, {resident_part}, గారి సూచనల మేరకు మరియు వారి తరఫున, నేను మీకు ఈ క్రింది న్యాయపరమైన నోటీసును జారీ చేస్తున్నాను:",
        "notice.closing": "ఈ నోటీసు అందిన {days} రోజులలోపు పై విషయాలను పాటించాలని మిమ్మల్ని కోరుతున్నాను; లేనిచో నా క్లయింట్ మీపై తగిన చట్టపరమైన చర్యలు ప్రారంభించవలసి వస్తుంది, దాని ఖర్చులు మరియు పర్యవసానాలకు మీరే బాధ్యులు.",
        "notice.copy": "ఈ నోటీసు ప్రతి రికార్డు కొరకు నా కార్యాలయంలో ఉంచబడింది.",
        "bail.verification": "నేను, {name}, పై దరఖాస్తుదారును, పై దరఖాస్తులోని పేరా 1 నుండి {n} వరకు గల విషయాలు నాకు తెలిసినంత వరకు మరియు నమ్మకం మేరకు నిజమైనవి, సరైనవి అని ధృవీకరిస్తున్నాను. {place}లో ఈ రోజు ____ / ____ / {year} తేదీన ధృవీకరించబడింది.",
    },
    "ta": {
        "affidavit.intro": "நான், {name}, {age_part}, தொழில்: {occupation}, {resident_part}, மேற்கண்ட விவகாரத்தில் {role}, உறுதிமொழியுடன் பின்வருமாறு தெரிவித்துக் கொள்கிறேன்:",
        "affidavit.competence": "நான் மேற்கண்ட விவகாரத்தில் {role} ஆவேன்; அந்த வகையில் வழக்கின் உண்மைகளையும் சூழ்நிலைகளையும் நன்கு அறிவேன்; இந்தப் பிரமாணப் பத்திரத்தை அளிக்க எனக்குத் தகுதி உண்டு.",
        "affidavit.verification": "மேற்கண்ட உறுதிமொழியாளராகிய நான், எனது மேற்கண்ட பிரமாணப் பத்திரத்தின் பத்தி 1 முதல் {n} வரையிலான உள்ளடக்கம் எனது அறிவுக்கும் நம்பிக்கைக்கும் உட்பட்டு உண்மையானது, சரியானது என்றும், அதில் எந்த முக்கிய விஷயமும் மறைக்கப்படவில்லை என்றும், அதன் எந்தப் பகுதியும் பொய்யானது அல்ல என்றும் சரிபார்க்கிறேன். {place} இல் இன்று ____ / ____ / {year} அன்று சரிபார்க்கப்பட்டது.",
        "affidavit.attestation": "மேற்கண்ட உறுதிமொழியாளர் என் முன்னிலையில் இன்று ____ / ____ / {year} அன்று உறுதிமொழி ஏற்று கையொப்பமிட்டார்; அவரை வழக்கறிஞர் அடையாளம் காட்டினார்.",
        "plaint.intro": "மேற்கண்ட வாதி பணிவுடன் பின்வருமாறு தெரிவித்துக் கொள்கிறார்:",
        "plaint.shewith": "பணிவுடன் தெரிவித்துக் கொள்வதாவது:",
        "plaint.verification": "நான், {name}, மேற்கண்ட {role}, மேற்கண்ட வாதுரையின் பத்தி 1 முதல் {n} வரையிலான உள்ளடக்கம் எனது அறிவுக்கும் நம்பிக்கைக்கும் உட்பட்டு உண்மையானது, சரியானது என்றும், அதில் எந்த முக்கிய விஷயமும் மறைக்கப்படவில்லை என்றும் சரிபார்க்கிறேன். {place} இல் இன்று ____ / ____ / {year} அன்று சரிபார்க்கப்பட்டது.",
        "petition.intro": "மேற்கண்ட மனுதாரர் பணிவுடன் பின்வருமாறு தெரிவித்துக் கொள்கிறார்:",
        "ws.intro": "மேற்கண்ட பிரதிவாதி தனது எழுத்துப்பூர்வ பதிலை பணிவுடன் பின்வருமாறு சமர்ப்பிக்கிறார்:",
        "bail.intro": "மேற்கண்ட விண்ணப்பதாரர் பணிவுடன் பின்வருமாறு தெரிவித்துக் கொள்கிறார்:",
        "vakalatnama.body": "அனைவருக்கும் தெரிவிப்பதாவது: நான்/நாங்கள், {name}, மேற்கண்ட விவகாரத்தில் {role}, மேற்கண்ட விவகாரத்திலும் அதிலிருந்து எழும் அனைத்து நடவடிக்கைகளிலும் எனக்காக/எங்களுக்காக ஆஜராகி, வாதாட; மனுக்கள், விண்ணப்பங்கள், மேல்முறையீடுகள் மற்றும் பிற ஆவணங்களில் கையொப்பமிட்டு தாக்கல் செய்யவும் சரிபார்க்கவும்; சாட்சிகளை முன்னிறுத்தி விசாரிக்க; எனது/எங்களது எழுத்துப்பூர்வ சம்மதத்துடன் சமரசம் செய்ய, நடுவர் மன்றத்திற்கு அனுப்ப அல்லது வழக்கைத் திரும்பப் பெற; பணம், ஆவணங்கள் மற்றும் அழைப்பாணைகளைப் பெற்று ரசீது அளிக்க; இந்த வக்காலத்தின் கீழ் செயல்பட மற்றொரு வழக்கறிஞரை நியமிக்க; பொதுவாக வழக்கை நடத்தத் தேவையான அனைத்து சட்டப்பூர்வ செயல்களையும் செய்ய {advocate}, வழக்கறிஞர் (இனி \"வழக்கறிஞர்\" எனப்படுவார்) அவர்களை நியமிக்கிறேன்/நியமிக்கிறோம்.",
        "vakalatnama.ratify": "இந்த அதிகாரத்தின் கீழ் வழக்கறிஞர் செய்யும் அனைத்து செயல்களையும் நான்/நாங்கள் ஏற்றுக்கொள்கிறேன்/ஏற்றுக்கொள்கிறோம்; அவை எங்களைக் கட்டுப்படுத்தும்.",
        "vakalatnama.witness": "இதற்குச் சாட்சியாக நான்/நாங்கள் {place} இல் இன்று ____ / ____ / {year} அன்று இந்த வக்காலத்தில் கையொப்பமிட்டேன்/கையொப்பமிட்டோம்.",
        "notice.opening": "எனது கட்சிக்காரர் {client}, {resident_part}, அவர்களின் அறிவுறுத்தலின்படி, அவர் சார்பாக, உங்களுக்கு பின்வரும் சட்டப்பூர்வ அறிவிப்பை அனுப்புகிறேன்:",
        "notice.closing": "இந்த அறிவிப்பு கிடைத்த {days} நாட்களுக்குள் மேற்கண்டவற்றை நிறைவேற்றுமாறு கேட்டுக்கொள்கிறேன்; தவறினால், எனது கட்சிக்காரர் உங்கள் மீது உரிய சட்ட நடவடிக்கை எடுக்க நேரிடும்; அதன் செலவுகளுக்கும் விளைவுகளுக்கும் நீங்களே பொறுப்பாவீர்கள்.",
        "notice.copy": "இந்த அறிவிப்பின் நகல் பதிவுக்காக என் அலுவலகத்தில் வைக்கப்பட்டுள்ளது.",
        "bail.verification": "நான், {name}, மேற்கண்ட விண்ணப்பதாரர், மேற்கண்ட விண்ணப்பத்தின் பத்தி 1 முதல் {n} வரையிலான உள்ளடக்கம் எனது அறிவுக்கும் நம்பிக்கைக்கும் உட்பட்டு உண்மையானது, சரியானது என்று சரிபார்க்கிறேன். {place} இல் இன்று ____ / ____ / {year} அன்று சரிபார்க்கப்பட்டது.",
    },
}

# Languages whose composed full sentences are localised (everything else falls back to English).
SENTENCE_LANGS = tuple(_SENT.keys())


def has_localised_sentences(lang: str) -> bool:
    return lang in _SENT


def L(lang: str, key: str, **fmt: Any) -> str:
    """Short label / title in `lang` (English fallback)."""
    s = (_LABELS.get(lang) or {}).get(key) or _EN.get(key) or key
    try:
        return s.format(**fmt) if fmt else s
    except (KeyError, IndexError):
        return s


def S(lang: str, key: str, **fmt: Any) -> str:
    """Sentence template in `lang` (English fallback)."""
    s = (_SENT.get(lang) or {}).get(key) or _SENT_EN[key]
    try:
        return s.format(**fmt)
    except (KeyError, IndexError):
        return s


def role_label(role_en: str, lang: str) -> str:
    """'Plaintiff' -> 'वादी' in Hindi; unknown roles and unknown languages stay as given."""
    table = _ROLES.get(lang)
    if not table or not role_en:
        return role_en
    key = role_en.strip().lower()
    return table.get(key, role_en)


_AGE_NUM_RE = re.compile(r"^\s*(?:about|aged|age|aged about)?\s*(\d{1,3})\s*(?:years?|yrs?\.?|वर्ष\w*|వర్షాలు|సంవత్సర\w*|வயது|ஆண்டு\w*)?\s*$", re.I)


def age_part(lang: str, age: str) -> str:
    m = _AGE_NUM_RE.match(age or "")
    if m:  # "52", "52 years" and "aged about 52" all read the same
        age = m.group(1)
    if lang == "hi":
        return f"आयु लगभग {age} वर्ष"
    if lang == "mr":
        return f"वय अंदाजे {age} वर्षे"
    if lang == "te":
        return f"వయస్సు సుమారు {age} సంవత్సరాలు"
    if lang == "ta":
        return f"வயது சுமார் {age}"
    return f"aged about {age} years"


def resident_part(lang: str, address: str) -> str:
    if lang == "hi":
        return f"निवासी {address}"
    if lang == "mr":
        return f"राहणार {address}"
    if lang == "te":
        return f"నివాసం: {address}"
    if lang == "ta":
        return f"முகவரி: {address}"
    return f"resident of {address}"


# ──────────────────────────────── more sentences (plaint standard paragraphs etc.) ────────────────────────────────

_SENT_EXTRA: dict[str, dict[str, str]] = {
    "en": {
        "plaint.parties_a": "That the {role}, {name}, {detail}, is the {role} in the above matter.",
        "plaint.parties_b": "That the {role}, {name}, {detail}, is the person against whom the relief is claimed in this matter.",
        "plaint.jurisdiction": "That this Hon'ble Court has territorial and pecuniary jurisdiction to try and entertain this matter, because [Basis of jurisdiction: where the property is situated, or where the defendant resides or the cause of action arose].",
        "plaint.valuation": "That the subject matter is valued at [Suit value] for the purposes of jurisdiction and court fees, and court fee of [Court fee paid] has been paid.",
        "plaint.limitation": "That this matter is within the period of limitation, because [Ground of limitation].",
        "ws.denial": "That the Defendant has read and understood the plaint and denies each and every allegation made therein unless specifically admitted in this written statement.",
        "ws.parawise": "That the paragraph-wise reply to the plaint is as follows: [Paragraph-wise reply to the plaint].",
        "bail.heading": "APPLICATION FOR REGULAR BAIL UNDER SECTION [Section and Act] ",
        "bail.state": "State of [State], through [Police Station]",
        "prayer.costs": "Award the costs of this proceeding to the {role}.",
        "prayer.other": "Grant such other and further relief as this Hon'ble Court may deem fit and proper in the facts and circumstances of the case.",
        "prayer.intro": "In view of the above, it is most respectfully prayed that this Hon'ble Court may be pleased to:",
        "notice.subject": "Legal notice regarding {matter}",
        "sub.plaint": "(Under Order VII Rule 1 of the Code of Civil Procedure, 1908)",
        "sub.ws": "(Under Order VIII Rule 1 of the Code of Civil Procedure, 1908)",
        "sub.affidavit": "(Affidavit of the {role})",
        "info.case_number": "Case number",
        "info.court": "Court",
        "info.client": "Client",
        "info.next_hearing": "Next hearing",
        "info.parties": "Parties",
        "info.judge": "Judge",
        "info.not_set": "Not set",
        "docs.heading": "Documents on file",
        "docs.missing": "Documents still needed",
        "docs.none": "No documents uploaded yet.",
    },
    "hi": {
        "plaint.parties_a": "यह कि {role} {name}, {detail}, उपरोक्त मामले में {role} है।",
        "plaint.parties_b": "यह कि {role} {name}, {detail}, वह व्यक्ति है जिसके विरुद्ध इस मामले में अनुतोष माँगा गया है।",
        "plaint.jurisdiction": "यह कि इस माननीय न्यायालय को इस मामले की सुनवाई का क्षेत्रीय एवं आर्थिक अधिकार-क्षेत्र प्राप्त है, क्योंकि [Basis of jurisdiction]।",
        "plaint.valuation": "यह कि विषय-वस्तु का मूल्यांकन अधिकार-क्षेत्र एवं न्यायालय शुल्क के प्रयोजन से [Suit value] किया गया है और [Court fee paid] का न्यायालय शुल्क अदा किया गया है।",
        "plaint.limitation": "यह कि यह मामला परिसीमा अवधि के भीतर है, क्योंकि [Ground of limitation]।",
        "ws.denial": "यह कि प्रतिवादी ने वाद-पत्र को पढ़ व समझ लिया है और इस लिखित कथन में विशेष रूप से स्वीकार किए गए कथनों के अतिरिक्त उसमें किए गए प्रत्येक आरोप से इनकार करता/करती है।",
        "ws.parawise": "यह कि वाद-पत्र का पैरावार उत्तर इस प्रकार है: [Paragraph-wise reply to the plaint]।",
        "bail.heading": "[Section and Act] के अंतर्गत नियमित जमानत हेतु आवेदन",
        "bail.state": "राज्य [State], द्वारा [Police Station]",
        "prayer.costs": "इस कार्यवाही का खर्च {role} को दिलाया जाए।",
        "prayer.other": "मामले के तथ्यों एवं परिस्थितियों में यह माननीय न्यायालय जो अन्य अनुतोष उचित समझे, वह प्रदान किया जाए।",
        "prayer.intro": "उपरोक्त के प्रकाश में सविनय प्रार्थना है कि यह माननीय न्यायालय कृपया:",
        "notice.subject": "{matter} के संबंध में विधिक नोटिस",
        "sub.plaint": "(सिविल प्रक्रिया संहिता, 1908 के आदेश 7 नियम 1 के अंतर्गत)",
        "sub.ws": "(सिविल प्रक्रिया संहिता, 1908 के आदेश 8 नियम 1 के अंतर्गत)",
        "sub.affidavit": "({role} का शपथ-पत्र)",
        "info.case_number": "प्रकरण क्रमांक", "info.court": "न्यायालय", "info.client": "मुवक्किल", "info.next_hearing": "अगली सुनवाई",
        "info.parties": "पक्षकार", "info.judge": "न्यायाधीश", "info.not_set": "निर्धारित नहीं",
        "docs.heading": "फाइल में दस्तावेज", "docs.missing": "अभी आवश्यक दस्तावेज", "docs.none": "अभी तक कोई दस्तावेज अपलोड नहीं हुआ।",
    },
    "mr": {
        "plaint.parties_a": "की, {role} {name}, {detail}, हे वरील प्रकरणातील {role} आहेत.",
        "plaint.parties_b": "की, {role} {name}, {detail}, हे असे व्यक्ती आहेत ज्यांच्याविरुद्ध या प्रकरणात दाद मागितली आहे.",
        "plaint.jurisdiction": "की, या माननीय न्यायालयास हे प्रकरण चालविण्याचे प्रादेशिक व आर्थिक अधिकारक्षेत्र आहे, कारण [Basis of jurisdiction].",
        "plaint.valuation": "की, विषयवस्तूचे मूल्यांकन अधिकारक्षेत्र व न्यायालयीन शुल्कासाठी [Suit value] इतके केले असून [Court fee paid] इतके न्यायालयीन शुल्क भरले आहे.",
        "plaint.limitation": "की, हे प्रकरण मुदतीच्या कालावधीत आहे, कारण [Ground of limitation].",
        "ws.denial": "की, प्रतिवादीने दावा अर्ज वाचून समजून घेतला असून या लेखी निवेदनात विशेषत्वाने मान्य केलेले वगळता त्यातील प्रत्येक आरोप नाकारतो/नाकारते.",
        "ws.parawise": "की, दावा अर्जाचे परिच्छेदनिहाय उत्तर पुढीलप्रमाणे आहे: [Paragraph-wise reply to the plaint].",
        "bail.heading": "[Section and Act] अन्वये नियमित जामिनासाठी अर्ज",
        "bail.state": "महाराष्ट्र राज्य / [State], द्वारा [Police Station]",
        "prayer.costs": "या कार्यवाहीचा खर्च {role} यांना देववावा.",
        "prayer.other": "प्रकरणाच्या तथ्यांनुसार व परिस्थितीनुसार हे माननीय न्यायालय योग्य व उचित समजेल असा इतर दिलासा द्यावा.",
        "prayer.intro": "वरील बाबी विचारात घेता आदरपूर्वक प्रार्थना आहे की, हे माननीय न्यायालय कृपया:",
        "notice.subject": "{matter} बाबत कायदेशीर नोटीस",
        "sub.plaint": "(दिवाणी प्रक्रिया संहिता, 1908 च्या आदेश 7 नियम 1 अन्वये)",
        "sub.ws": "(दिवाणी प्रक्रिया संहिता, 1908 च्या आदेश 8 नियम 1 अन्वये)",
        "sub.affidavit": "({role} यांचे प्रतिज्ञापत्र)",
        "info.case_number": "प्रकरण क्रमांक", "info.court": "न्यायालय", "info.client": "अशील", "info.next_hearing": "पुढील सुनावणी",
        "info.parties": "पक्षकार", "info.judge": "न्यायाधीश", "info.not_set": "निश्चित नाही",
        "docs.heading": "फाईलमधील कागदपत्रे", "docs.missing": "अजून आवश्यक कागदपत्रे", "docs.none": "अद्याप कोणतेही कागदपत्र अपलोड केलेले नाही.",
    },
    "te": {
        "plaint.parties_a": "{role} {name}, {detail}, పై వ్యవహారంలో {role}.",
        "plaint.parties_b": "{role} {name}, {detail}, ఈ వ్యవహారంలో ఎవరిపై ఉపశమనం కోరబడుతున్నదో ఆ వ్యక్తి.",
        "plaint.jurisdiction": "ఈ గౌరవనీయ న్యాయస్థానానికి ఈ వ్యవహారాన్ని విచారించే ప్రాదేశిక మరియు ఆర్థిక అధికార పరిధి ఉంది, ఎందుకంటే [Basis of jurisdiction].",
        "plaint.valuation": "విషయ వస్తువు విలువ అధికార పరిధి మరియు కోర్టు ఫీజు నిమిత్తం [Suit value]గా లెక్కించబడింది మరియు [Court fee paid] కోర్టు ఫీజు చెల్లించబడింది.",
        "plaint.limitation": "ఈ వ్యవహారం పరిమితి కాలంలోనే ఉంది, ఎందుకంటే [Ground of limitation].",
        "ws.denial": "ప్రతివాది దావాను చదివి అర్థం చేసుకున్నాడు; ఈ వ్రాతపూర్వక ప్రకటనలో ప్రత్యేకంగా అంగీకరించినవి తప్ప అందులోని ప్రతి ఆరోపణను ఖండిస్తున్నాడు.",
        "ws.parawise": "దావాకు పేరాల వారీ సమాధానం ఇలా ఉంది: [Paragraph-wise reply to the plaint].",
        "bail.heading": "[Section and Act] కింద రెగ్యులర్ బెయిల్ కోసం దరఖాస్తు",
        "bail.state": "[State] రాష్ట్రం, [Police Station] ద్వారా",
        "prayer.costs": "ఈ చర్యల ఖర్చులను {role}కు ఇప్పించవలసినదిగా.",
        "prayer.other": "కేసు వాస్తవాలు మరియు పరిస్థితులను బట్టి ఈ గౌరవనీయ న్యాయస్థానం తగినదిగా భావించే ఇతర ఉపశమనాన్ని మంజూరు చేయవలసినదిగా.",
        "prayer.intro": "పై వాటిని దృష్టిలో ఉంచుకొని, ఈ గౌరవనీయ న్యాయస్థానం దయతో ఈ క్రింది వాటిని మంజూరు చేయవలసినదిగా ప్రార్థిస్తున్నాను:",
        "notice.subject": "{matter} గురించి న్యాయపరమైన నోటీసు",
        "sub.plaint": "(సివిల్ ప్రొసీజర్ కోడ్, 1908 ఆర్డర్ 7 రూల్ 1 కింద)",
        "sub.ws": "(సివిల్ ప్రొసీజర్ కోడ్, 1908 ఆర్డర్ 8 రూల్ 1 కింద)",
        "sub.affidavit": "({role} ప్రమాణ పత్రం)",
        "info.case_number": "కేసు సంఖ్య", "info.court": "న్యాయస్థానం", "info.client": "క్లయింట్", "info.next_hearing": "తదుపరి విచారణ",
        "info.parties": "పక్షాలు", "info.judge": "న్యాయమూర్తి", "info.not_set": "నిర్ణయించబడలేదు",
        "docs.heading": "ఫైల్‌లోని పత్రాలు", "docs.missing": "ఇంకా అవసరమైన పత్రాలు", "docs.none": "ఇంకా ఏ పత్రమూ అప్‌లోడ్ చేయబడలేదు.",
    },
    "ta": {
        "plaint.parties_a": "{role} {name}, {detail}, மேற்கண்ட விவகாரத்தில் {role} ஆவார்.",
        "plaint.parties_b": "{role} {name}, {detail}, இந்த விவகாரத்தில் யாருக்கு எதிராக நிவாரணம் கோரப்படுகிறதோ அந்த நபர் ஆவார்.",
        "plaint.jurisdiction": "இந்த மாண்புமிகு நீதிமன்றத்திற்கு இந்த விவகாரத்தை விசாரிக்கும் இடவரம்பு மற்றும் பண வரம்பு அதிகாரம் உள்ளது, ஏனெனில் [Basis of jurisdiction].",
        "plaint.valuation": "வழக்குப் பொருளின் மதிப்பு அதிகார வரம்பு மற்றும் நீதிமன்றக் கட்டணத்திற்காக [Suit value] எனக் கணக்கிடப்பட்டு, [Court fee paid] நீதிமன்றக் கட்டணம் செலுத்தப்பட்டுள்ளது.",
        "plaint.limitation": "இந்த விவகாரம் வரம்புக் காலத்திற்குள் உள்ளது, ஏனெனில் [Ground of limitation].",
        "ws.denial": "பிரதிவாதி வாதுரையைப் படித்துப் புரிந்துகொண்டுள்ளார்; இந்த எழுத்துப்பூர்வ பதிலில் குறிப்பாக ஒப்புக்கொண்டவை தவிர, அதிலுள்ள ஒவ்வொரு குற்றச்சாட்டையும் மறுக்கிறார்.",
        "ws.parawise": "வாதுரைக்கான பத்தி வாரியான பதில் பின்வருமாறு: [Paragraph-wise reply to the plaint].",
        "bail.heading": "[Section and Act] பிரிவின் கீழ் வழக்கமான ஜாமீன் கோரும் மனு",
        "bail.state": "[State] மாநிலம், [Police Station] மூலம்",
        "prayer.costs": "இந்த நடவடிக்கையின் செலவுகளை {role}க்கு வழங்குமாறு.",
        "prayer.other": "வழக்கின் உண்மைகள் மற்றும் சூழ்நிலைகளுக்கேற்ப இந்த மாண்புமிகு நீதிமன்றம் பொருத்தமெனக் கருதும் பிற நிவாரணத்தை வழங்குமாறு.",
        "prayer.intro": "மேற்கண்டவற்றைக் கருத்தில் கொண்டு, இந்த மாண்புமிகு நீதிமன்றம் கருணையுடன் பின்வருவனவற்றை வழங்குமாறு பணிவுடன் வேண்டுகிறேன்:",
        "notice.subject": "{matter} தொடர்பான சட்டப்பூர்வ அறிவிப்பு",
        "sub.plaint": "(சிவில் நடைமுறைச் சட்டம், 1908 ஆணை 7 விதி 1-இன் கீழ்)",
        "sub.ws": "(சிவில் நடைமுறைச் சட்டம், 1908 ஆணை 8 விதி 1-இன் கீழ்)",
        "sub.affidavit": "({role} அவர்களின் பிரமாணப் பத்திரம்)",
        "info.case_number": "வழக்கு எண்", "info.court": "நீதிமன்றம்", "info.client": "கட்சிக்காரர்", "info.next_hearing": "அடுத்த விசாரணை",
        "info.parties": "தரப்பினர்", "info.judge": "நீதிபதி", "info.not_set": "நிர்ணயிக்கப்படவில்லை",
        "docs.heading": "கோப்பிலுள்ள ஆவணங்கள்", "docs.missing": "இன்னும் தேவையான ஆவணங்கள்", "docs.none": "இதுவரை ஆவணங்கள் பதிவேற்றப்படவில்லை.",
    },
}
for _lg, _d in _SENT_EXTRA.items():
    if _lg == "en":
        _SENT_EN.update(_d)
    else:
        _SENT[_lg].update(_d)
