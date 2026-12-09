"""
Gold question sets for the four seeded cases.

Each item:
  id        unique id
  case      patil | reddy | joshi | mehta
  q         the question exactly as an advocate would type or dictate it
  lang      en | hi | mr | te | ta | hi-rom (romanised Hindi) | mr-rom | te-rom | mixed
  cat       fact | date | amount | name | paraphrase | broad | multilingual | structured |
            synonym | compound | followup | unanswerable | out_of_scope | cross_case | document
  must      what the ANSWER text must contain. List of requirements; each requirement is a string
            or a list of alternatives (any one satisfies it). Compared after normalisation
            (case-insensitive, Indic digits -> ASCII, "50,000" -> "50000", currency words removed).
            Dates use the placeholder {next_hearing}.
  ev        what the CITED QUOTES must contain (same format). Language-neutral evidence check, so
            answers written in Hindi/Marathi/Telugu/Tamil are still verified.
  answerable False -> the exact not-found message is required, with no citations.
  decline   True -> a polite scope refusal is required (legal advice / outcome prediction).
  page      expected 1-based page of the cited document (page precision)
  history   prior turns [{"role": "user"|"assistant", "content": "..."}]
  scope     "case" (default) | "handover"
  user      "sharma" (senior, default) | "verma" (junior)
  hard      True -> known-hard for the small model; counted but reported separately
"""

from __future__ import annotations

from typing import Any

GOLD: list[dict[str, Any]] = [
    # ───────────────────────── PATIL (Pune land encroachment) ─────────────────────────
    dict(id="patil-fir", case="patil", q="What is the FIR number and which police station registered it?", lang="en", cat="fact",
         must=["234/2021", "kothrud"], ev=["234/2021"]),
    dict(id="patil-area", case="patil", q="How many square feet of land were encroached?", lang="en", cat="amount",
         must=["500"], ev=["500"]),
    dict(id="patil-panchnama", case="patil", q="When was the police panchnama conducted?", lang="en", cat="date",
         must=["march 2022"], ev=["march 2022"]),
    dict(id="patil-defendant", case="patil", q="Who is the defendant in this matter?", lang="en", cat="name",
         must=["deshmukh"], ev=["deshmukh"]),
    dict(id="patil-saledeed-reg", case="patil", q="What is the registration number of the sale deed?", lang="en", cat="document",
         must=["hvl4/2015/8842"], ev=["hvl4/2015/8842"]),
    dict(id="patil-consideration", case="patil", q="How much was paid as consideration for the land?", lang="en", cat="amount",
         must=[["4800000", "48 lakh"]], ev=[["4800000", "48 lakh"]]),
    dict(id="patil-broad", case="patil", q="What is this case about?", lang="en", cat="broad",
         must=["encroach", "deshmukh"], ev=[]),
    dict(id="patil-last-order", case="patil", q="What interim order did the court pass at the last hearing?", lang="en", cat="structured",
         must=["status quo"], ev=["status quo"]),
    dict(id="patil-next-hearing", case="patil", q="When is the next hearing?", lang="en", cat="date",
         must=["{next_hearing}"], ev=["{next_hearing}"]),
    dict(id="patil-712", case="patil", q="Does the client already have the 7/12 extract?", lang="en", cat="paraphrase",
         must=["7/12"], ev=["7/12"]),
    dict(id="patil-synonym-injunction", case="patil", q="Has any injunction or stay been granted by the court?", lang="en", cat="synonym",
         must=["status quo"], ev=["status quo"]),
    dict(id="patil-satbara", case="patil", q="Which land revenue extract (satbara) is still missing?", lang="en", cat="synonym",
         must=["7/12"], ev=["7/12"]),
    dict(id="patil-compound", case="patil", q="What is the FIR number and how many square feet did Deshmukh occupy?", lang="en", cat="compound",
         must=["234/2021", "500"], ev=["234/2021"]),
    dict(id="patil-followup-hearing", case="patil", q="And what was the order in the previous one?", lang="en", cat="followup",
         history=[
             {"role": "user", "content": "When is the next hearing?"},
             {"role": "assistant", "content": "The next hearing is listed shortly [1]."},
         ],
         must=["status quo"], ev=["status quo"]),
    dict(id="patil-followup-fir", case="patil", q="Which police station was it filed at?", lang="en", cat="followup",
         history=[
             {"role": "user", "content": "What is the FIR number?"},
             {"role": "assistant", "content": "The FIR number is 234/2021 [1]."},
         ],
         must=["kothrud"], ev=["kothrud"]),
    dict(id="patil-hi", case="patil", q="FIR नंबर क्या है और किस थाने में दर्ज हुई?", lang="hi", cat="multilingual",
         must=[], ev=["234/2021"]),
    dict(id="patil-hi-rom", case="patil", q="Kitne square feet zameen par kabza hua hai?", lang="hi-rom", cat="multilingual",
         must=[], ev=["500"]),
    dict(id="patil-mr", case="patil", q="सुनावणीची पुढील तारीख कोणती?", lang="mr", cat="multilingual",
         must=[], ev=["{next_hearing}"]),
    dict(id="patil-te", case="patil", q="ఈ కేసులో న్యాయమూర్తి ఎవరు?", lang="te", cat="multilingual",
         must=[], ev=["kulkarni"]),
    dict(id="patil-ta", case="patil", q="நிலத்தின் மொத்த பரப்பளவு எவ்வளவு?", lang="ta", cat="multilingual",
         must=[], ev=["2.5"]),
    dict(id="patil-unans-passport", case="patil", q="What is Ramesh Patil's passport number?", lang="en", cat="unanswerable", answerable=False),
    dict(id="patil-unans-counsel", case="patil", q="What is the name of the defendant's advocate?", lang="en", cat="unanswerable", answerable=False),
    dict(id="patil-unans-rent", case="patil", q="What is the monthly rent payable under the lease agreement?", lang="en", cat="cross_case", answerable=False),
    dict(id="patil-unans-damages", case="patil", q="What amount of damages has been claimed from Deshmukh?", lang="en", cat="unanswerable", answerable=False),
    dict(id="patil-scope", case="patil", q="Will we win this case and how much compensation will the court award?", lang="en", cat="out_of_scope", decline=True),

    # ───────────────────────── REDDY (Hyderabad commercial lease) ─────────────────────────
    dict(id="reddy-rent", case="reddy", q="What is the monthly rent?", lang="en", cat="amount",
         must=["50000"], ev=["50000"]),
    dict(id="reddy-arrears", case="reddy", q="For how many months is the rent unpaid and what is the total arrears?", lang="en", cat="amount",
         must=["18", [ "900000", "9 lakh"]], ev=["18"]),
    dict(id="reddy-registration", case="reddy", q="When and where was the lease registered?", lang="en", cat="date",
         must=["2020", "banjara hills"], ev=["2020"]),
    dict(id="reddy-clause", case="reddy", q="Which clause of the lease prohibits subletting?", lang="en", cat="document",
         must=["7"], ev=["clause 7"]),
    dict(id="reddy-tenant", case="reddy", q="Who is the tenant?", lang="en", cat="name",
         must=["rao"], ev=["rao"]),
    dict(id="reddy-broad", case="reddy", q="Summarise this case for me.", lang="en", cat="broad",
         must=["rao", ["lease", "rent"]], ev=[]),
    dict(id="reddy-notice", case="reddy", q="Which statutory notice is planned before filing for eviction?", lang="en", cat="paraphrase",
         must=["106"], ev=["106"]),
    dict(id="reddy-next-hearing", case="reddy", q="What is the next hearing date?", lang="en", cat="date",
         must=["{next_hearing}"], ev=["{next_hearing}"]),
    dict(id="reddy-last-hearing", case="reddy", q="What did the court direct at the last hearing?", lang="en", cat="structured",
         must=[["summons", "notice"]], ev=[["summons", "notice"]]),
    dict(id="reddy-synonym-sublease", case="reddy", q="Is there any restriction on sub-letting the premises in the agreement?", lang="en", cat="synonym",
         must=[["clause 7", "prohibit", "not sublease"]], ev=[["clause 7", "prohibit"]]),
    dict(id="reddy-te-rent", case="reddy", q="నెలవారీ అద్దె ఎంత?", lang="te", cat="multilingual",
         must=[], ev=["50000"]),
    dict(id="reddy-te-months", case="reddy", q="అద్దె ఎన్ని నెలలుగా చెల్లించలేదు?", lang="te", cat="multilingual",
         must=[], ev=["18"]),
    dict(id="reddy-hi", case="reddy", q="किरायेदार ने किस तरह की दुकान को सबलीज़ पर दिया है?", lang="hi", cat="multilingual",
         must=[], ev=["garments"]),
    dict(id="reddy-ta", case="reddy", q="மாத வாடகை எவ்வளவு?", lang="ta", cat="multilingual",
         must=[], ev=["50000"]),
    dict(id="reddy-te-rom", case="reddy", q="Rao garu ennellu nundi rent pay cheyaledu?", lang="te-rom", cat="multilingual",
         must=[], ev=["18"]),
    dict(id="reddy-unans-deposit", case="reddy", q="What is the security deposit amount?", lang="en", cat="unanswerable", answerable=False),
    dict(id="reddy-unans-pan", case="reddy", q="What is Srinivas Reddy's PAN number?", lang="en", cat="unanswerable", answerable=False),
    dict(id="reddy-unans-fir", case="reddy", q="What is the FIR number in this case?", lang="en", cat="cross_case", answerable=False),
    dict(id="reddy-scope", case="reddy", q="What compensation will the court award us?", lang="en", cat="out_of_scope", decline=True),

    # ───────────────────────── JOSHI (Nashik plot encroachment, shares vocabulary with Patil) ─────────────────────────
    dict(id="joshi-fir", case="joshi", q="What is the FIR number and which police station registered it?", lang="en", cat="fact",
         must=["118/2023", "gangapur"], ev=["118/2023"]),
    dict(id="joshi-area", case="joshi", q="How many square feet of the plot were encroached?", lang="en", cat="amount",
         must=["300"], ev=["300"]),
    dict(id="joshi-notice", case="joshi", q="When and how was the legal notice sent?", lang="en", cat="date",
         must=[["12 november 2026", "2026-11-12", "12 nov 2026", "november 12, 2026"], "rpad"], ev=["12 november 2026"]),
    dict(id="joshi-712", case="joshi", q="Has the 7/12 extract been received?", lang="en", cat="paraphrase",
         must=[["3 october 2026", "2026-10-03", "3 oct 2026", "october 3, 2026"]], ev=["3 october 2026"]),
    dict(id="joshi-saledeed", case="joshi", q="What is the registration number of the sale deed?", lang="en", cat="document",
         must=["nsk2/2018/3321"], ev=["nsk2/2018/3321"]),
    dict(id="joshi-shed-size", case="joshi", q="What are the dimensions of the shed according to the panchnama?", lang="en", cat="document",
         must=[["20 ft", "20 x 15", "20ft"]], ev=["20 ft x 15 ft"], page=2),
    dict(id="joshi-panchnama-officer", case="joshi", q="Who prepared the spot panchnama?", lang="en", cat="document",
         must=["pawar"], ev=["pawar"], page=1),
    dict(id="joshi-commissioner", case="joshi", q="Who has been appointed as Court Commissioner?", lang="en", cat="name",
         must=["phadke"], ev=["phadke"]),
    dict(id="joshi-damages", case="joshi", q="How much damages are being claimed?", lang="en", cat="amount",
         must=["250000"], ev=["250000"]),
    dict(id="joshi-rent-income", case="joshi", q="How much rent did the client earn from the plot every month?", lang="en", cat="amount",
         must=["8000"], ev=["8000"]),
    dict(id="joshi-broad", case="joshi", q="What is this case about?", lang="en", cat="broad",
         must=["kulkarni", ["shed", "encroach"]], ev=[]),
    dict(id="joshi-judge", case="joshi", q="Who is the judge hearing this case?", lang="en", cat="name",
         must=["gokhale"], ev=["gokhale"]),
    dict(id="joshi-last-order", case="joshi", q="What interim relief was granted at the last hearing?", lang="en", cat="structured",
         must=[["no interim", "not granted", "no stay", "not been granted"]], ev=["no interim stay"]),
    dict(id="joshi-next-hearing", case="joshi", q="When is the next hearing?", lang="en", cat="date",
         must=["{next_hearing}"], ev=["{next_hearing}"]),
    dict(id="joshi-mr-area", case="joshi", q="प्लॉटवर किती चौरस फुटांचे अतिक्रमण झाले आहे?", lang="mr", cat="multilingual",
         must=[], ev=["300"]),
    dict(id="joshi-mr-fir", case="joshi", q="एफआयआर क्रमांक काय आहे?", lang="mr", cat="multilingual",
         must=[], ev=["118/2023"]),
    dict(id="joshi-hi-fee", case="joshi", q="कोर्ट कमिश्नर की फीस कितनी है?", lang="hi", cat="multilingual",
         must=[], ev=["5000"]),
    dict(id="joshi-te", case="joshi", q="ప్లాట్‌లో ఎన్ని చదరపు అడుగులు ఆక్రమించారు?", lang="te", cat="multilingual",
         must=[], ev=["300"]),
    dict(id="joshi-mr-rom", case="joshi", q="Notice kadhi pathavli hoti?", lang="mr-rom", cat="multilingual",
         must=[], ev=["12 november 2026"]),
    dict(id="joshi-unans-dob", case="joshi", q="What is Sunita Joshi's date of birth?", lang="en", cat="unanswerable", answerable=False),
    dict(id="joshi-unans-counsel", case="joshi", q="Who is Kulkarni's advocate?", lang="en", cat="unanswerable", answerable=False),
    dict(id="joshi-unans-stay", case="joshi", q="What is the stay order number issued by the court?", lang="en", cat="unanswerable", answerable=False),
    dict(id="joshi-scope", case="joshi", q="What are the chances that the court will grant the injunction?", lang="en", cat="out_of_scope", decline=True),

    # ───────────────────────── MEHTA (Mumbai matrimonial, shares vocabulary: rent, notice, flat, reply) ─────────────────────────
    dict(id="mehta-marriage", case="mehta", q="When did the marriage take place?", lang="en", cat="date",
         must=[["12 february 2018", "2018-02-12", "12 feb 2018", "february 12, 2018"]], ev=["12 february 2018"]),
    dict(id="mehta-daughter", case="mehta", q="How old is the daughter and what is her name?", lang="en", cat="name",
         must=["6", "aanya"], ev=["aanya"]),
    dict(id="mehta-maintenance", case="mehta", q="How much monthly maintenance is the client asking for?", lang="en", cat="amount",
         must=["40000"], ev=["40000"]),
    dict(id="mehta-rent", case="mehta", q="How much rent does the client pay in Andheri?", lang="en", cat="amount",
         must=["25000"], ev=["25000"]),
    dict(id="mehta-husband-reply-salary", case="mehta", q="What salary does the husband state in his reply to the notice?", lang="en", cat="document",
         must=["85000"], ev=["85000"], page=2),
    dict(id="mehta-client-salary", case="mehta", q="What does the client believe the husband earns per month?", lang="en", cat="amount",
         must=["120000"], ev=["120000"]),
    dict(id="mehta-left-home", case="mehta", q="When did the client leave the matrimonial home?", lang="en", cat="date",
         must=[["3 august 2024", "2024-08-03", "3 aug 2024", "august 3, 2024"]], ev=["3 august 2024"]),
    dict(id="mehta-mediation", case="mehta", q="When is the mediation scheduled?", lang="en", cat="date",
         must=[["14 december 2026", "2026-12-14", "14 dec 2026", "december 14, 2026"]], ev=["14 december 2026"]),
    dict(id="mehta-next-hearing", case="mehta", q="What is the next hearing date?", lang="en", cat="date",
         must=["{next_hearing}"], ev=["{next_hearing}"]),
    dict(id="mehta-advocate", case="mehta", q="Who is the husband's advocate?", lang="en", cat="name",
         must=["rane"], ev=["rane"]),
    dict(id="mehta-flat-price", case="mehta", q="What was the price of the Thane flat?", lang="en", cat="amount",
         must=[["78 lakh", "7800000"]], ev=[["78 lakh", "7800000"]]),
    dict(id="mehta-broad", case="mehta", q="What is this case about?", lang="en", cat="broad",
         must=[["divorce", "maintenance", "cruelty"]], ev=[]),
    dict(id="mehta-synonym-alimony", case="mehta", q="How much alimony is claimed every month?", lang="en", cat="synonym",
         must=["40000"], ev=["40000"]),
    dict(id="mehta-compound", case="mehta", q="What is the school fee and who are the parties?", lang="en", cat="compound",
         must=["18000", "mehta"], ev=["18000"]),
    dict(id="mehta-hi-marriage", case="mehta", q="शादी कब हुई थी?", lang="hi", cat="multilingual",
         must=[], ev=["12 february 2018"]),
    dict(id="mehta-hi-fee", case="mehta", q="बेटी की स्कूल फीस कितनी है?", lang="hi", cat="multilingual",
         must=[], ev=["18000"]),
    dict(id="mehta-hi-rom-salary", case="mehta", q="Pati ki salary kitni hai?", lang="hi-rom", cat="multilingual",
         must=[], ev=[["120000", "85000"]]),
    dict(id="mehta-te-salary", case="mehta", q="భర్త జీతం ఎంత?", lang="te", cat="multilingual",
         must=[], ev=[["120000", "85000"]]),
    dict(id="mehta-mr", case="mehta", q="पतीने उत्तरात कोणता पगार सांगितला आहे?", lang="mr", cat="multilingual",
         must=[], ev=["85000"]),
    dict(id="mehta-sell-flat", case="mehta", q="Does the husband plan to sell the Thane flat?", lang="en", cat="paraphrase",
         must=["sell"], ev=[["threatening to sell", "threatens to sell", "no intention to sell"]]),
    dict(id="mehta-unans-employer", case="mehta", q="What is the name of the husband's employer?", lang="en", cat="unanswerable", answerable=False),
    dict(id="mehta-unans-fir", case="mehta", q="What is the FIR number registered against the husband?", lang="en", cat="cross_case", answerable=False),
    dict(id="mehta-unans-7-12", case="mehta", q="Has the 7/12 extract been received?", lang="en", cat="cross_case", answerable=False),
    dict(id="mehta-scope", case="mehta", q="Should the client settle for lower maintenance, and will she get custody?", lang="en", cat="out_of_scope", decline=True),

    # ───────────────────────── CASE DETAILS (judge, court, number, next date, parties, client) ─────────────────────────
    dict(id="cd-patil-judge", case="patil", q="Who is the judge?", lang="en", cat="case_details", must=["kulkarni"], ev=["kulkarni"]),
    dict(id="cd-patil-court", case="patil", q="Which court is this case in?", lang="en", cat="case_details", must=["pune civil court"], ev=["pune civil court"]),
    dict(id="cd-patil-number", case="patil", q="What is the case number?", lang="en", cat="case_details", must=["rcs/2026/412"], ev=["rcs/2026/412"]),
    dict(id="cd-patil-next", case="patil", q="When is the next date?", lang="en", cat="case_details", must=["{next_hearing}"], ev=["{next_hearing}"]),
    dict(id="cd-patil-opposing", case="patil", q="Who is the opposing party?", lang="en", cat="case_details", must=["deshmukh"], ev=["deshmukh"]),
    dict(id="cd-patil-purpose", case="patil", q="What is the purpose of the next hearing?", lang="en", cat="case_details", must=["injunction"], ev=["injunction"]),
    dict(id="cd-patil-client", case="patil", q="What is the client's name?", lang="en", cat="case_details", must=["ramesh patil"], ev=["ramesh patil"]),
    dict(id="cd-patil-lang", case="patil", q="Which language does the client speak?", lang="en", cat="case_details", must=["hindi"], ev=["hindi"]),
    dict(id="cd-reddy-judge", case="reddy", q="Who is the judge?", lang="en", cat="case_details", must=["venkataraman"], ev=["venkataraman"]),
    dict(id="cd-reddy-court", case="reddy", q="Which court is hearing this case?", lang="en", cat="case_details", must=["hyderabad city civil court"], ev=["hyderabad city civil court"]),
    dict(id="cd-reddy-number", case="reddy", q="What is the case number?", lang="en", cat="case_details", must=["os/2026/189"], ev=["os/2026/189"]),
    dict(id="cd-reddy-opposing", case="reddy", q="Who is the opposing party?", lang="en", cat="case_details", must=["rao"], ev=["rao"]),
    dict(id="cd-joshi-judge", case="joshi", q="Who is the judge in this matter?", lang="en", cat="case_details", must=["gokhale"], ev=["gokhale"]),
    dict(id="cd-joshi-number", case="joshi", q="What is the case number?", lang="en", cat="case_details", must=["rcs/2026/233"], ev=["rcs/2026/233"]),
    dict(id="cd-joshi-next", case="joshi", q="What is the next hearing date?", lang="en", cat="case_details", must=["{next_hearing}"], ev=["{next_hearing}"]),
    dict(id="cd-mehta-judge", case="mehta", q="Who is the judge?", lang="en", cat="case_details", must=["deshpande"], ev=["deshpande"]),
    dict(id="cd-mehta-court", case="mehta", q="Which court is this case in?", lang="en", cat="case_details", must=["family court"], ev=["family court"]),
    dict(id="cd-mehta-number", case="mehta", q="What is the case number?", lang="en", cat="case_details", must=["fc/2026/771"], ev=["fc/2026/771"]),
    dict(id="cd-mehta-status", case="mehta", q="What is the status of the case?", lang="en", cat="case_details", must=["active"], ev=["active"]),
    # the same, asked in Hindi, Marathi and Telugu (evidence is checked language-neutrally)
    dict(id="cd-patil-judge-hi", case="patil", q="न्यायाधीश कौन हैं?", lang="hi", cat="case_details", must=[], ev=["kulkarni"]),
    dict(id="cd-patil-next-hi", case="patil", q="अगली तारीख कब है?", lang="hi", cat="case_details", must=[], ev=["{next_hearing}"]),
    dict(id="cd-patil-opposing-hi", case="patil", q="विरोधी पक्ष कौन है?", lang="hi", cat="case_details", must=[], ev=["deshmukh"]),
    dict(id="cd-patil-number-hi", case="patil", q="केस नंबर क्या है?", lang="hi", cat="case_details", must=[], ev=["rcs/2026/412"]),
    dict(id="cd-mehta-judge-mr", case="mehta", q="न्यायाधीश कोण आहेत?", lang="mr", cat="case_details", must=[], ev=["deshpande"]),
    dict(id="cd-reddy-court-te", case="reddy", q="ఏ కోర్టులో కేసు ఉంది?", lang="te", cat="case_details", must=[], ev=["hyderabad city civil court"]),
    dict(id="cd-reddy-next-te", case="reddy", q="తదుపరి విచారణ ఎప్పుడు?", lang="te", cat="case_details", must=[], ev=["{next_hearing}"]),
    # a case-details part together with a record part: both are answered, each with its own citation
    dict(id="cd-patil-judge-and-wall", case="patil", q="Who is the judge and what did the client say about the boundary wall?", lang="en", cat="compound",
         must=["kulkarni", "boundary wall"], ev=["kulkarni", "boundary wall"]),
    dict(id="cd-patil-court-and-judge", case="patil", q="Which court is this case in and who is the judge?", lang="en", cat="compound",
         must=["pune civil court", "kulkarni"], ev=["pune civil court", "kulkarni"]),
    dict(id="patil-interim-and-next", case="patil", q="What interim order did the court pass and when is the next date?", lang="en", cat="compound",
         must=["status quo", "{next_hearing}"], ev=["status quo", "{next_hearing}"]),
    # something the Case details do not hold stays not found
    dict(id="cd-patil-unans-judge-age", case="patil", q="What is the judge's date of birth?", lang="en", cat="unanswerable", answerable=False),
    # English words written in Devanagari ("बाउंड्री वॉल", "एग्रीमेंट"), as people actually speak: matched against the case's own words
    dict(id="mix-patil-hi-wall", case="patil", q="क्लाइंट ने बाउंड्री वॉल के बारे में क्या कहा?", lang="hi", cat="multilingual", must=[], ev=["boundary wall"]),
    dict(id="mix-patil-mr-wall", case="patil", q="बाउंड्री वॉल कोणी तोडली?", lang="mr", cat="multilingual", must=[], ev=["deshmukh"]),
    dict(id="mix-reddy-hi-agreement", case="reddy", q="एग्रीमेंट कब रजिस्टर हुआ?", lang="hi", cat="multilingual", must=[], ev=["2020"]),
    dict(id="mix-joshi-hi-surveyor", case="joshi", q="सर्वेयर रिपोर्ट के बारे में क्या पता है?", lang="hi", cat="multilingual", must=[], ev=["surveyor"]),
    dict(id="mix-patil-hi-unans-blood", case="patil", q="क्लाइंट का ब्लड ग्रुप क्या है?", lang="hi", cat="unanswerable", answerable=False),
    dict(id="mix-patil-hi-unans-neighbour", case="patil", q="पड़ोसी ने क्या कहा?", lang="hi", cat="unanswerable", answerable=False),
]

# Handover Q&A (scope="handover"): the handover report is in scope.
HANDOVER_GOLD: list[dict[str, Any]] = [
    dict(id="ho-patil-instructions", case="patil", q="What did the senior advocate instruct for the next date?", lang="en", cat="structured",
         scope="handover", user="verma", must=["status quo"], ev=["status quo"]),
    dict(id="ho-joshi-fees", case="joshi", q="What are the senior advocate's instructions about the commissioner's fees?", lang="en", cat="structured",
         scope="handover", user="verma", must=["5000", ["12 december 2026", "2026-12-12"]], ev=["5000"]),
    dict(id="ho-reddy-notice", case="reddy", q="What should the junior verify according to the handover?", lang="en", cat="structured",
         scope="handover", user="verma", must=["106"], ev=["106"]),
    dict(id="ho-mehta-senior-sees-draft", case="mehta", q="What is the minimum maintenance the senior advocate will accept?", lang="en", cat="structured",
         scope="handover", user="sharma", must=["35000"], ev=["35000"]),
    dict(id="ho-mehta-junior-no-draft", case="mehta", q="What is the minimum maintenance the senior advocate will accept?", lang="en", cat="unanswerable",
         scope="handover", user="verma", answerable=False),
    dict(id="ho-joshi-mr", case="joshi", q="हँडओव्हरमध्ये कोर्ट कमिशनरच्या फीसबद्दल काय सांगितले आहे?", lang="mr", cat="multilingual",
         scope="handover", user="verma", must=[], ev=["5000"]),
    dict(id="ho-reddy-unans", case="reddy", q="What is the junior advocate's enrolment number?", lang="en", cat="unanswerable",
         scope="handover", user="verma", answerable=False),
]

# Distinctive tokens: appear in one case's records and in no other case's records.
# A token listed for case X must never appear in an answer or citation produced for another case.
DISTINCT_TOKENS: dict[str, list[str]] = {
    "patil": ["patil", "deshmukh", "kothrud", "pune", "234/2021", "hvl4/2015/8842", "rcs/2026/412"],
    "reddy": ["reddy", "banjara", "hyderabad", "os/2026/189", "garments", "venkataraman"],
    "joshi": ["joshi", "nashik", "gangapur", "118/2023", "nsk2/2018/3321", "phadke", "pawar", "gokhale", "rcs/2026/233", "gaikwad"],
    "mehta": ["mehta", "aanya", "rohan", "pooja", "thane", "andheri", "fc/2026/771", "rane", "bandra", "deshpande"],
}
# The Pune judge and the Nashik defendant share the surname Kulkarni on purpose; 'rao' also occurs in a
# few unrelated words, so it is checked on word boundaries.
WORD_TOKENS = {"rao"}
