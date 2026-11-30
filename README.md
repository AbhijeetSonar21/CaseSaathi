# ⚖️ CaseSaathi — Multilingual Voice-First Legal Workspace

> Every lawyer conversation becomes structured, searchable, source-linked case knowledge.

CaseSaathi is a multilingual, voice-first legal workspace for Indian advocates supporting **Hindi, Telugu, English**, and natural mid-sentence code-switching. It transforms client consultations, post-hearing dictations, and voice commands into organized, source-linked case knowledge — while ensuring legal decisions and final verification always remain with the advocate.

---

## 🚀 Quick Start (One Command)

```bash
docker compose up --build
```

Then open **[http://localhost:3000](http://localhost:3000)** in your browser.

### Demo Login Credentials

| Role             | Email                        | Password |
|------------------|------------------------------|----------|
| Senior Advocate  | adv.sharma@casesaathi.in     | demo123  |
| Junior Advocate  | jr.verma@casesaathi.in       | demo123  |
| Paralegal        | clerk.nair@casesaathi.in     | demo123  |

---

## 🎭 Demo Mode (Zero API Keys Required)

CaseSaathi boots fully functional **without any API keys or `.env` file**.

When `GEMINI_API_KEY` and `SARVAM_API_KEY` are not set, the application automatically activates **Built-In Demo Mode**:

- **What Demo Mode means:** All database, auth, consent, fact verification, timelines, documents, handovers, and UI workflows run **for real** against PostgreSQL, while external AI calls are replaced locally by **deterministic mock providers** (`MockSpeechProvider` and `MockLLMProvider`).
- **What happens if you don't include API keys:**
  - The header displays **`Demo Mode — Live API keys not set`**.
  - Clicking **"Simulate Live Consultation"** streams realistic Hindi-English / Telugu-English legal dialogues and noise alerts.
  - Using **Capture Mic** or uploading audio in Demo Mode measures audio duration/noise locally and returns **sample template transcripts** (it does **not** transcribe your real spoken words without a `SARVAM_API_KEY` or `GEMINI_API_KEY`).
  - Fact extraction, Case Q&A, handovers, and client updates return deterministic rule-based structured JSON matching the exact live Gemini schemas.

### Enabling Live APIs (Optional)

Create a `.env` file from the example:

```bash
cp .env.example .env
```

Fill in your keys:

| Key               | Purpose                                    | Source                                |
|--------------------|--------------------------------------------|---------------------------------------|
| `GEMINI_API_KEY`   | LLM structured extraction & embeddings     | [Google AI Studio](https://aistudio.google.com) |
| `SARVAM_API_KEY`   | Best-in-class Indian language STT          | [Sarvam AI](https://www.sarvam.ai)   |
| `JWT_SECRET`       | Token signing (has a safe default)         | Any random string                     |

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

### 3-Stage AI Pipeline

1. **Stage 1 — Speech-to-Text:** Sarvam AI `saaras:v4` (live) or MockSpeechProvider (demo) with auto language detection, code-mixing support, and Indian legal vocabulary biasing
2. **Stage 2 — Structured Extraction:** Gemini `gemini-2.5-flash` with Structured Outputs (live) or MockLLMProvider (demo) producing validated Pydantic JSON
3. **Stage 3 — Categorization & Persistence:** FastAPI routes extracted facts, dates, tasks, and documents into PostgreSQL with `verification_status="unverified"` and `"AI-assisted: advocate to verify"` labels

---

## 📂 Project Structure

```
casesaathi/
├── docker-compose.yml
├── .env.example
├── README.md
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── init_db.py           # DB bootstrap + seed
│   ├── main.py              # FastAPI application
│   ├── config.py            # Settings with safe defaults
│   ├── database.py          # Async SQLAlchemy engine
│   ├── models.py            # 16 SQLAlchemy models + pgvector
│   ├── auth.py              # JWT + password hashing
│   ├── storage.py           # File storage abstraction
│   ├── seed.py              # Rich Indian legal demo data
│   ├── schemas/
│   │   └── ai_schemas.py    # Pydantic v2 AI pipeline schemas
│   ├── providers/
│   │   ├── speech.py        # Sarvam + Mock speech providers
│   │   └── llm.py           # Gemini + Mock LLM providers
│   ├── services/
│   │   └── categorizer.py   # Stage 3 fact routing
│   └── routers/             # FastAPI route modules
│       ├── auth.py
│       ├── cases.py
│       ├── consultations.py
│       ├── facts.py
│       ├── hearings.py
│       ├── tasks.py
│       ├── qa.py
│       ├── handover.py
│       ├── documents.py
│       ├── client_updates.py
│       └── audit.py
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── next.config.mjs
    ├── tailwind.config.ts
    └── src/
        └── app/              # Next.js App Router pages
```

---

## 🔐 Seeded Demo Data

The app auto-seeds **2 complete Indian legal cases** on first boot:

1. **Patil vs. Deshmukh** — Land Encroachment Dispute (RCS/2026/412, Pune Civil Court, Hindi-English)
   - Pre-seeded consultation, extracted facts, missing 7/12 utara alert, upcoming hearing, pending tasks

2. **Reddy vs. Rao** — Commercial Lease Suit (OS/2026/189, Hyderabad City Civil Court, Telugu-English)
   - Pre-seeded consultation, lease dispute facts, rent recovery timeline

---

## 🛡️ Key Design Principles

- **Human-in-the-Loop:** Every AI-generated item carries `"AI-assisted: advocate to verify"` — nothing is auto-approved
- **Consent-First:** Audio capture is locked behind localized consent gates (EN/HI/TE)
- **Zero Cross-Case Leakage:** Case Q&A is strictly scoped by `case_id` with pgvector similarity search
- **Audit Trail:** Every case view, fact verification, and permission change is logged
- **Provider Pattern:** Speech and LLM backends are decoupled behind interfaces for easy swapping

---

## 📋 Tech Stack

| Layer     | Technology                                           |
|-----------|------------------------------------------------------|
| Frontend  | Next.js 14+, TypeScript, Tailwind CSS, Lucide Icons  |
| Backend   | FastAPI, Python 3.11+, SQLAlchemy 2.0 (async)        |
| Database  | PostgreSQL 16, pgvector                               |
| Auth      | JWT (python-jose), bcrypt (passlib)                   |
| AI — STT  | Sarvam AI saaras:v4 / Mock                            |
| AI — LLM  | Google Gemini 2.5 Flash / Mock                        |
| Container | Docker Compose (3 services + 1 volume)                |
