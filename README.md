# ⚖️ K Saathi (CaseSaathi) — Multilingual Voice-First Legal Workspace

> Every lawyer conversation becomes structured, searchable, source-linked case knowledge.

CaseSaathi is a multilingual, voice-first legal workspace for Indian advocates supporting **Hindi, Marathi, Telugu, Tamil, and English** (including natural mid-sentence code-switching). It transforms client consultations, post-hearing updates, and voice commands into coherent case summaries, 12-part structured legal snapshots, verified facts, and formatted Indian legal drafts — while keeping legal review and confirmation strictly with the advocate.

---

## 🚀 Quick Start (One Command)

```bash
docker compose up --build
```

Then open **[http://localhost:3000](http://localhost:3000)** in your browser.

### Demo Login Credentials

| Role            | Email                    | Mobile         | Password |
|-----------------|--------------------------|----------------|----------|
| Senior Advocate | adv.sharma@casesaathi.in | +919820000001  | demo123  |
| Junior Advocate | jr.verma@casesaathi.in   | +919820000002  | demo123  |
| Paralegal       | clerk.nair@casesaathi.in | +919820000003  | demo123  |

---

## 🎭 Demo Mode (Zero API Keys Required)

CaseSaathi boots fully functional **without any API keys or `.env` file**.

When `GEMINI_API_KEY` and `SARVAM_API_KEY` are not set, the application automatically activates **Built-In Demo Mode**:

- **What Demo Mode means:** All database, auth, consent, summary confirmation, fact verification, timelines, documents, closed/trash lifecycle, handovers, and UI workflows run **for real** against PostgreSQL, while external AI calls are handled locally by **deterministic mock providers** (`MockSpeechProvider` and `MockLLMProvider`).
- **What happens without API keys:**
  - The header displays **`Demo Mode — Live API keys not set`**.
  - Clicking **"Simulate Live Consultation"** streams scripted HI-EN / MR-EN / TE-EN / TA-EN / EN legal dialogues and quality alerts.
  - Using **Capture Mic** or **Dictate** buttons in Demo Mode runs local audio checks and returns sample legal transcripts/snippets without calling external APIs.
  - Coherent summaries, 12-part snapshots, legal document drafts, Case Q&A, handovers, and regional client updates return deterministic schema-validated JSON.

### Enabling Live APIs (Optional)

Create a `.env` file from the example:

```bash
cp .env.example .env
```

Fill in your keys (injected into containers at runtime via `docker-compose.yml`, while `.env` remains excluded from image layers by `.dockerignore`):

| Key              | Purpose                                             | Source                                         |
|------------------|-----------------------------------------------------|------------------------------------------------|
| `GEMINI_API_KEY` | Structured legal extraction, Q&A, drafting, failover | [Google AI Studio](https://aistudio.google.com) |
| `SARVAM_API_KEY` | Indian multilingual STT (`saaras:v4`)               | [Sarvam AI](https://www.sarvam.ai)             |
| `JWT_SECRET`     | Token signing (has a safe demo default)             | Any random string                              |

---

## 🧭 Core 5-Step Lawyer Workflow

1. **Voice-Based Case Input:** Capture live consultations (consent-gated for client audio) or dictate directly across **Facts Edit & Approve**, **Post-Hearing Updates**, **Case Q&A**, **Tasks**, and the **Global Voice Command Bar** using Sarvam AI (`saaras:v4`) with automatic Gemini Native Audio failover.
2. **Coherent Case Summary First:** Stopping a consultation generates **one cohesive narrative summary** (background, parties, sequence of events, allegations/claims, arguments, evidence, procedural stage) instead of fragmented line-by-line dumps.
3. **Lawyer Review & Confirmation Gate:** Advocates edit, add missing context, optionally regenerate with guidance notes, inspect the preserved original transcript, and **Confirm Summary**.
4. **12-Part Structured Case Snapshot & Verification:** Only after summary confirmation, AI populates the 12-section Legal Snapshot (distinguishing **Explicitly Mentioned**, **AI-Inferred**, and **Needs Confirmation**) alongside `CaseFact`s, candidate `TimelineEvent`s, and suggested `Task`s.
5. **Legal Document Drafting & Export:** Generate editable Indian legal drafts (`Case Brief`, `Case Summary`, `Consultation Notes`, `Legal Notice`, `Affidavit`, `Petition / Plaint`, `Chronology of Events`, `Preparation Notes`), finalize them, and export as **PDF**, **Word (`.doc`)**, or **`.txt`**.

---

## 🏗️ Architecture

```
┌─────────────┐     ┌─────────────┐     ┌──────────────────┐
│  Frontend   │────▶│  Backend    │────▶│  PostgreSQL 16   │
│  Next.js 14 │     │  FastAPI    │     │  + pgvector      │
│  Port 3000  │◀────│  Port 8000  │◀────│  Port 5432       │
└─────────────┘     └──────┬──────┘     └──────────────────┘
                           │
                    ┌──────▼──────┐
                    │   Storage   │
                    │  (Volume)   │
                    └─────────────┘
```

### AI & Speech Pipeline

1. **Stage 1 — Speech-to-Text (`providers/speech.py`):** Sarvam AI `saaras:v4` (dual `codemix` + `translate` with Indian legal vocabulary biasing, pooled HTTP connections, and a 90s circuit breaker) → automatic Gemini Native Audio failover → `MockSpeechProvider` in Demo Mode.
2. **Stage 2 — Structured Legal Intelligence (`providers/llm.py`):** Gemini (`gemini-3.8-flash` + `gemini-embedding-001`) with Pydantic Structured Outputs or `MockLLMProvider` in Demo Mode.
3. **Stage 3 — Verification & Persistence (`services/categorizer.py`):** Two-phase summary-first routing into PostgreSQL with `verification_status="unverified"` and `"AI-assisted: advocate to verify"` labels.

---

## 📂 Project Structure

```
scalerXwispr/
├── docker-compose.yml
├── .env.example
├── README.md
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── init_db.py           # DB bootstrap + idempotent migrations + seed
│   ├── main.py              # FastAPI application
│   ├── config.py            # Settings with safe Demo Mode defaults
│   ├── database.py          # Async SQLAlchemy engine
│   ├── models.py            # SQLAlchemy models + pgvector
│   ├── auth.py              # JWT + password hashing
│   ├── storage.py           # File storage abstraction
│   ├── seed.py              # Demo cases, 12-part snapshots & legal drafts
│   ├── schemas/
│   │   └── ai_schemas.py    # Pydantic v2 AI pipeline schemas
│   ├── providers/
│   │   ├── speech.py        # Sarvam + Gemini Native Audio + Mock STT
│   │   └── llm.py           # Gemini + Mock LLM providers
│   ├── services/
│   │   ├── access.py        # Case scoping & audit helpers
│   │   └── categorizer.py   # Two-phase summary & 12-part snapshot pipeline
│   └── routers/
│       ├── auth.py          # Login, 10-digit mobile + unique email signup
│       ├── cases.py         # Case CRUD, voice commands, close/trash lifecycle
│       ├── consultations.py # Consent-gated WS/REST capture & /api/speech/transcribe
│       ├── facts.py         # Fact verification & timeline
│       ├── legal_docs.py    # Step 5 drafting & PDF/DOC/TXT export
│       ├── hearings.py      # Post-hearing dictation extraction
│       ├── tasks.py         # Case tasks & AI suggestions
│       ├── qa.py            # Grounded case-scoped Q&A
│       ├── handover.py      # Senior-to-junior handover packages
│       ├── documents.py     # Uploaded PDF/image indexing
│       ├── client_updates.py# Regional client updates (EN/HI/MR/TE/TA)
│       └── audit.py         # Audit log trail
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── next.config.mjs
    ├── tailwind.config.ts
    └── src/
        ├── app/             # Next.js App Router pages (/, /login, /cases/[id], /audit)
        └── components/      # VoiceDictateButton, AudioConsultationPanel, tabs, modals
```

---

## 🔐 Seeded Demo Data

The app auto-seeds **2 complete Indian legal cases** on first boot (and backfills missing snapshot/draft records on existing DBs):

1. **Patil vs. Deshmukh** — Land Encroachment Dispute (`RCS/2026/412`, Pune Civil Court, Hindi-English)
   - Pre-seeded consultation, confirmed 12-part Case Snapshot, verified & unverified facts, sample finalized Legal Notice draft, upcoming hearing, pending tasks, and Hindi client update.
2. **Reddy vs. Rao** — Commercial Lease Suit (`OS/2026/189`, Hyderabad City Civil Court, Telugu-English)
   - Pre-seeded consultation, confirmed 12-part Case Snapshot, lease dispute facts, Section 106 TPA notice draft, and Telugu client update.

---

## 🛡️ Key Design Principles

- **Human-in-the-Loop:** Every AI-generated summary, fact, snapshot item, and draft carries `"AI-assisted: advocate to verify"` — nothing is auto-approved.
- **Consent-First:** Client audio recording is locked behind localized consent disclosures (`EN` / `HI` / `MR` / `TE` / `TA`).
- **Case Lifecycle & Safety:** Supports **Active**, **Closed Cases**, and **Trash Bin** (with restore or permanent cascading deletion of DB records and stored files).
- **Zero Cross-Case Leakage:** Case Q&A is strictly scoped by `case_id` with pgvector cosine similarity search (`>= 0.72`).
- **Audit Trail:** Every case access, consent decision, summary edit/confirmation, legal draft export, and lifecycle action is logged.

---

## 📋 Tech Stack

| Layer     | Technology                                              |
|-----------|---------------------------------------------------------|
| Frontend  | Next.js 14, TypeScript, Tailwind CSS, Lucide Icons      |
| Backend   | FastAPI, Python 3.11+, SQLAlchemy 2.0 (async)           |
| Database  | PostgreSQL 16, pgvector                                 |
| Auth      | JWT (`python-jose`), bcrypt (`passlib`), 10-digit mobile |
| AI — STT  | Sarvam AI `saaras:v4` / Gemini Native Audio / Mock      |
| AI — LLM  | Google Gemini (`gemini-3.8-flash`) / Mock               |
| Container | Docker Compose (`db`, `backend`, `frontend` + 2 volumes)|
