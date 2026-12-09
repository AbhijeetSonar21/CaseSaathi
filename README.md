# CaseSaathi

A multilingual, voice-first workspace for Indian advocates. Client consultations, hearing notes and dictation become a
structured case file: a confirmed summary, a case brief, verified facts, a timeline, tasks, court-formatted drafts,
handovers and client updates. Every record links back to its source, and every change is kept in the case history.

Built for the way a chamber works: the **senior advocate** decides, the **junior advocate** prepares and appears, the
**paralegal** collects papers and keeps the file in order, and the **client** is kept informed in their own language.

---

## Quick start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/). Then, in this folder:

```bash
docker compose up -d --build
```

Open <http://localhost:3000> and pick a demo account on the sign-in page, or sign in with a password:

| Role            | Email                    | Password |
|-----------------|--------------------------|----------|
| Senior advocate | adv.sharma@casesaathi.in | demo123  |
| Junior advocate | jr.verma@casesaathi.in   | demo123  |
| Paralegal       | clerk.nair@casesaathi.in | demo123  |

Four sample cases (Marathi, Hindi, Telugu and English matters) are seeded on first start. The first build takes a
few minutes. Ports: web app 3000, API 8000 (the database is not published on the host).

### Choose where the assistant runs

Signed in as the senior advocate, click the status row at the bottom of the sidebar and pick one:

| Choice | What it means | Needs |
|--------|---------------|-------|
| **Cloud** | Fastest drafting and the best voice recognition. If this computer is set up too, it takes over whenever the cloud is busy or out of quota. | Keys in `.env` (below) |
| **This computer** | Voice, search, drafting, translation and page reading all run on this machine. Case records never leave it. | Docker Model Runner turned on (Docker Desktop → Settings → AI). The first time, the app downloads its engines (about 6 GB) with a progress bar; you can keep working meanwhile and it switches over when done. |
| **Demo** | Sample answers on the sample cases. Everything else (sign-in, consent, verification, history, documents, exports) is real. | Nothing |

The choice is saved, outlives restarts and is recorded in the audit trail; search is re-indexed for the engine in
use. Until a choice is made, the app starts on the cloud when keys are set, else on this computer when it is set up,
else in Demo Mode. Other roles see the current setting.

### Keys for the cloud

Copy `.env.example` to `.env` and set:

| Variable            | Used for                                                                 |
|---------------------|--------------------------------------------------------------------------|
| `GEMINI_API_KEY`    | Summaries, case brief, answers, drafting, rewriting, translation fallback, speech fallback |
| `SARVAM_API_KEY`    | Speech to text (Indian languages, code-mixed speech) and translation     |
| `JWT_SECRET`        | Signing sign-in tokens. Set a long random value outside a demo.          |
| `GEMINI_MODEL`      | Optional. First model to try (default `gemini-3.1-flash-lite`).          |
| `GEMINI_FALLBACK_MODELS` | Optional. Comma-separated models tried in order when one is overloaded, slow or out of quota. |

Either key may be missing: speech falls back to Gemini audio, translation falls back to Gemini, and anything that
cannot run says so in plain words instead of failing silently. Run `docker compose up -d` again after editing `.env`.

### What runs on this computer

Free, open models, chosen for Indian-language quality:

| Job | On-device engine | Size |
|-----|------------------|------|
| Writing, answers, summaries, drafting, rewriting | Gemma 4 E4B (Google, Apache 2.0) on Docker Model Runner, GPU-accelerated (Apple GPU on a Mac) | 5 GB |
| Search across languages | EmbeddingGemma 300M (768-dimension vectors, same columns as the cloud ones) | 0.3 GB |
| Speech to text, 22 Indian languages | AI4Bharat IndicConformer (MIT), one pack per language; Hindi, Marathi, Telugu and English are fetched during set-up, the rest on first use | 0.14 GB per language |
| Speech to text, English | NVIDIA Parakeet TDT 0.6B v2 | 0.65 GB |
| Reading scanned pages and photos | Tesseract with Hindi, Marathi, Nepali, Sanskrit, Telugu, Tamil, Kannada, Malayalam, Bengali, Assamese, Gujarati, Punjabi, Odia, Urdu, Sindhi and English data (in the backend image); Konkani, Maithili, Dogri, Bodo, Kashmiri and Bengali-script Manipuri are read with the nearest of these. Ol Chiki (Santali) and Meitei Mayek pages need the cloud reader | 0.15 GB |
| Translation, any language to any other | the writing engine through the same checked pipeline (numbers, names and legal terms are protected and verified); optionally a dedicated model, see `LOCAL_TRANSLATE_MODEL` | — |

Recommended: an Apple Silicon Mac or a PC with an NVIDIA GPU, 16 GB of memory and 10 GB of free disk. Without a GPU
it works, but drafting is slow.

Another OpenAI-compatible runner (Ollama, llama.cpp server, LM Studio) works too: set `LOCAL_LLM_URL`,
`LOCAL_LLM_MODEL` and `LOCAL_EMBEDDING_MODEL` in `.env` (e.g. a native Ollama at
`http://host.docker.internal:11434/v1`) and install the models with that runner's own tools. On a Mac, run Ollama
natively: inside a container it cannot use the GPU.

`AI_MODE` in `.env` (`auto`, `cloud`, `local`, `demo`) sets the starting choice for a workspace where none has been
made in the app. Translation quality on this computer (chrF against reference translations, numbers kept, right
script) is measured with `docker compose exec -T -e AI_MODE=local backend python scripts/eval_local_translation.py`.

---

## What you can do

**Today.** The home page is shaped by role. A senior advocate sees the week's hearings, what is waiting for their
approval (drafts, client updates, summaries, facts to verify) and what the team did. A junior sees their tasks,
handovers to read and hearings to attend. A paralegal sees documents to collect, filings and tasks. "All matters" is
one click away.

**Case map.** An interactive map of the whole matter, with the case in the centre and these groups around it: people,
issues and reliefs, facts, evidence and documents, events and hearings, tasks, and risks and gaps. Hover over a
record to light up what it connects to; filter by group or search. Click a record to read it, open it where it
lives, or ask about it. "Organise issues" names the key issues and links facts to them.

**Insights.** Reading between the lines of a matter: contradictions between the client's account and the documents,
gaps, date and amount mismatches, points the other side may raise, and questions for the client. Each item cites
the case's own records. Next steps are tied to dates. **From your other matters** shows the advocate's similar
cases (same issues, statutes, court, judge or opposite party), what happened in them and what may carry over.
**Research on the web** (cloud only, on request) finds reported judgments and public sources, with links.

**Cases.** A case list with active, closed and trash views; create a case by typing or by speaking ("new land dispute
for Sunita Joshi in Nashik district court, next hearing 18 January"), and the form is filled for you to check.
Close, reopen, move to trash, restore, or erase permanently (typed confirmation).

**Consultations.** Record a consultation after taking the client's consent (shown in the client's language), dictate
notes, or upload audio. The transcript keeps speaker, language and time for every line and can be corrected; it reads
as one document and downloads as text or Word. Stopping a session prepares one coherent **summary**; the advocate
edits and confirms it, and only then is the **case brief** prepared.

**Case brief and facts.** The brief has parties, key facts, claims, evidence and documents, dates, legal issues,
points still to confirm, questions for the client and suggested next steps. Each item says whether the client stated
it, it was inferred, or it needs confirmation, and links to the transcript line it came from. Facts are verified or
rejected by an advocate; paralegals can suggest but not verify.

**Documents.** Upload PDFs, Word files, images and text; scanned pages are read so they are searchable. A viewer with
page navigation and search. The **still to collect** checklist (documents raised in consultations) can be ticked off as
received, linked to the uploaded file, received on paper, or not needed, and put back if needed.

**Drafting with court formats.** Upload a court's format as Word (.docx) or PDF; drafts (affidavit, legal notice,
plaint, petition, written statement, vakalatnama, bail application and more) follow it. Drafts are edited directly or by instruction, sources are
shown, blanks are flagged, and the final draft exports to Word and PDF.

**Ask about this case.** One assistant per case, in any supported language, by typing or speaking. Answers come only
from this case's records, each with numbered sources that open the exact transcript line, fact, document page or
record. When the records do not answer the question it says so instead of guessing. The assistant opens from
anywhere (⌘J); you can widen it or switch to full screen (⌘⇧E). A scope chip narrows a question to the whole case,
one document ("Ask about this document" in Documents) or the handover notes.

**Change by instruction.** Besides selection editing, every long text has **Change this…**: type or say what to
change ("shorter and more formal", "add that the next hearing is on 22 December"). The result is shown against the
original, with Accept, Retry and Discard.

**Selection editing.** In every long text (summary, drafts, handover instructions, client updates), select text to
rephrase, make it formal, shorter or longer, fix grammar, translate, or give your own instruction by typing or
speaking. The suggestion is shown against the original with Accept, Retry and Discard.

**Handover and client updates.** A senior hands a matter to a junior with instructions and a background compiled from
the verified record; the junior acknowledges it. Client updates are drafted in the client's language from verified
facts, approved by an advocate, and shared by copy or WhatsApp.

**Any language to any language.** Read a summary, brief, handover, client update or fact in another language: a
handover written in Marathi can be read in Telugu. 11 languages end to end (English, Hindi, Marathi, Telugu, Tamil,
Kannada, Malayalam, Gujarati, Bengali, Punjabi, Odia) and 12 more for translation.

**Voice everywhere.** A microphone on every text field, a global **Speak** button for commands ("add a task to file
the reply by Friday", "open the Reddy case", "what is the next hearing in Patil?"), and a command palette (⌘K).

**Team & roles.** A senior advocate decides what each role may do: 27 permissions across cases, the case file, court,
team and client, and the workspace. Examples are verifying facts, finalising drafts, approving client updates and
managing court formats. The defaults match the standard practice; every change is recorded in the audit trail; the
server enforces it; and screens show an action as unavailable rather than failing.

**History and accountability.** Every record keeps its versions: who changed what, when, how (typed, spoken, by
selection edit or prepared by CaseSaathi) and why. Earlier versions can be compared and, for most records, restored. Each case has an
Activity feed with filters and CSV export, and the firm has an append-only audit trail.

All prepared content carries the label "AI-assisted · Advocate to verify"; nothing is treated as verified until an
advocate verifies it.

---

## How answers and summaries stay grounded

- **Case isolation.** Search, answers, summaries, handovers, drafts and voice commands only ever read the current
  case. This is enforced in the database queries and covered by tests that plant one case's details in another.
- **Search over the whole record.** Transcript lines, facts, the brief, hearings, tasks, documents and case details
  are indexed per case and found by both meaning and exact words (names, section numbers, dates, survey numbers), in
  the language of the question or of the record.
- **Understanding the question.** Questions are rewritten into searchable forms (including across languages and
  transliterations), follow-ups use the conversation, and a question about a date or amount looks for one. English
  words written in an Indian script ("बाउंड्री वॉल", "एग्रीमेंट") are matched by sound against the case's own words,
  so they are found even without the live service.
- **Answer, cite, or decline.** Only passages that actually answer the question are used and the answer cites them;
  each quoted citation is checked word for word against its passage, and dates, amounts and names in the answer are
  checked against the evidence. "Not found in this case's records" is a valid answer.
- **Resilience.** Each step has a deadline; when a model is overloaded or out of quota the next one is tried, and the
  app says plainly when something could not be prepared.

---

## Tests

The backend suite runs in-process against a throw-away database, so a running server is not needed. Demo Mode is the
default and needs no keys.

```bash
# whole suite (Demo Mode)
docker compose exec -T backend python -m pytest tests -q

# gold question-and-answer set per seeded case, incl. Hindi, Marathi and Telugu questions
docker compose exec -T backend python -m pytest tests/test_gold_qa.py -q

# the same against live Gemini (uses quota; responses are cached on disk)
docker compose exec -T -e CS_AI_MODE=live -e CS_TEST_DB=casesaathi_live backend python -m pytest tests/test_gold_qa.py -q

# the same on this computer's engines, plus checks of each on-device engine (needs 'This computer' set up)
docker compose exec -T -e CS_AI_MODE=local -e CS_TEST_DB=casesaathi_local backend python -m pytest tests/test_gold_qa.py -q
docker compose exec -T -e CS_AI_MODE=local backend python -m pytest tests/test_local_engines_live.py -q
docker compose exec -T speech python test_server.py
```

The on-device client, fallbacks and timings are also covered without any models by `tests/test_local_ai.py`, which
uses a fake runner and is part of the whole suite.

On this computer (Apple GPU, 9 Dec) the gold set answered 166 of 174 questions correctly (27 of 28 in Indian
languages) and refused all 19 that the records cannot answer. Most strict failures there are the time limit, which is
set for the cloud: an answer on this computer takes about 8 s (median; 90% within 13 s).

Covered: cross-case isolation (answers, summaries, snapshots, handovers, voice commands, drafts), gold answers and
citations per case, "not found" behaviour, provider failures and fallbacks, version history and restore, audit,
documents and court formats, translation, selection editing, speech, on-device engines and Demo Mode.

Live smoke checks against a running stack (a handful of calls): `scripts/smoke_features_live.py`,
`scripts/smoke_documents_live.py`.

For isolated development stacks (own database and ports, live-mounted backend code) see `docker-compose.dev.yml`.

---

## Architecture

```
Next.js 14 (TypeScript, Tailwind, Radix)  ──▶  FastAPI (async SQLAlchemy)  ──▶  PostgreSQL 16 + pgvector
        port 3000                                port 8000                       records, search index, history
                                                     │
                                                     ├── Sarvam: speech to text, translation
                                                     ├── Gemini: writing, answers, translation and speech fallback
                                                     └── on this computer (chosen in the app):
                                                         Docker Model Runner (Gemma 4 E4B, EmbeddingGemma),
                                                         speech container (IndicConformer, Parakeet), Tesseract
```

```
backend/
  main.py, init_db.py          app, start-up (tables, idempotent migrations, seed)
  models.py                    database models
  routers/                     auth, cases, consultations, facts, hearings, tasks, documents, document_viewer,
                               legal_docs, templates (court formats), handover, client_updates, qa, translate,
                               ai_tools (rewrite, voice), history (versions, restore, activity), audit,
                               workspace (cloud / this computer)
  services/
    retrieval.py, query_understanding.py, grounded_qa.py, grounding.py, answerability.py   search and answers
    ai_gateway.py              model chain, deadlines, quota handling
    local_ocr.py               reading scanned pages on this computer
    categorizer.py             summary → case brief → facts, timeline, tasks
    versioning.py, audit_trail.py, missing_documents.py
    translation.py, entity_translation.py, languages.py, legal_glossary.py
    voice_commands.py, voice_intake.py, rewrite.py, transcript.py
    documents/                 court formats, drafting, Word/PDF rendering, extraction
  providers/                   speech and writing providers (cloud, on-device and Demo Mode)
  tests/                       the suite above
speech/                        on-device speech service (Indian languages and English)
frontend/src/
  app/                         sign-in, cases, case workspace, tasks, court formats, audit trail
  components/case/             the case workspace and its sections
  components/editor/           the editor with selection editing
  components/history/          version history
  components/ui/               design system primitives
```
