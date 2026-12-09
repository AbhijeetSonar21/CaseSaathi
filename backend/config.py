"""
CaseSaathi Configuration — Pydantic Settings with safe code-level defaults.
Detects Demo Mode when API keys are absent.
"""

from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Database ───────────────────────────────────────
    DATABASE_URL: str = "postgresql+asyncpg://casesaathi:casesaathi@db:5432/casesaathi"

    # ── API Keys (empty string = Demo Mode) ────────────
    GEMINI_API_KEY: Optional[str] = ""
    SARVAM_API_KEY: Optional[str] = ""

    # ── Which engines may run ──────────────────────────
    # auto  : cloud services first (when keys are set), on-device models as the automatic backup.
    # cloud : cloud services only (on-device models are ignored).
    # local : on-device models only; nothing is sent to a cloud service, even when keys are set.
    # demo  : sample content only (no keys, no on-device models).
    AI_MODE: str = "auto"

    # ── On-device models (optional; any OpenAI-compatible runner) ──
    # Docker Model Runner (Docker Desktop) answers inside containers at
    # http://model-runner.docker.internal/engines/v1 ; an Ollama container at http://ollama:11434/v1 .
    LOCAL_LLM_URL: str = ""
    LOCAL_LLM_MODEL: str = ""
    # Embeddings default to the same runner. Leave the model empty to keep cloud (or offline keyword) search vectors.
    LOCAL_EMBEDDING_URL: str = ""
    LOCAL_EMBEDDING_MODEL: str = ""
    # Optional dedicated translation model on the same runner (tried before the general model for translation).
    LOCAL_TRANSLATE_MODEL: str = ""
    # Speech-to-text service with an OpenAI-compatible /v1/audio/transcriptions endpoint (the `speech` container).
    LOCAL_SPEECH_URL: str = ""
    LOCAL_SPEECH_MODEL: str = ""
    # Reading scanned pages and photos on this computer (Tesseract with Indian-language data, in the backend image).
    LOCAL_OCR: bool = False
    # Requests the runner works on at once (llama.cpp serves one or a few at a time; more only queue).
    LOCAL_LLM_CONCURRENCY: int = 2
    # On-device models are slower than cloud ones: per-purpose time limits are multiplied by this, up to the ceiling.
    LOCAL_TIMEOUT_FACTOR: float = 2.5
    LOCAL_TIMEOUT_SECONDS: float = 150.0
    # Longest reply the on-device model may write (tokens), unless a caller asks for less.
    LOCAL_MAX_OUTPUT_TOKENS: int = 3072
    # Let reasoning models think before answering (slower; off by default: the prompts already spell out the steps).
    LOCAL_LLM_THINKING: bool = False
    # Context window the app asks Docker Model Runner to load the writing model with (prompts with evidence need it).
    LOCAL_LLM_CONTEXT: int = 16384
    # Which search vectors to use when both are available: auto (on-device: unlimited and always consistent), local, cloud.
    EMBEDDING_PROVIDER: str = "auto"

    # ── JWT ────────────────────────────────────────────
    JWT_SECRET: str = "casesaathi-demo-secret-key-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRY_HOURS: int = 24

    # ── Storage ────────────────────────────────────────
    STORAGE_PATH: str = "/app/storage"

    # ── Application ────────────────────────────────────
    APP_NAME: str = "CaseSaathi"
    DEBUG: bool = False

    # ── Sarvam AI Settings ─────────────────────────────
    SARVAM_BASE_URL: str = "https://api.sarvam.ai"
    SARVAM_STT_MODEL: str = "saaras:v4"

    # ── Gemini Settings ────────────────────────────────
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    # Comma-separated models tried in order after GEMINI_MODEL when it is overloaded or times out.
    GEMINI_FALLBACK_MODELS: str = "gemini-3.1-flash-lite,gemini-3.5-flash-lite,gemini-3.5-flash"
    # Hard ceiling (seconds) on a single model call; the per-purpose timeouts in services/ai_gateway.py are clamped to it.
    GEMINI_TIMEOUT_SECONDS: float = 60.0
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIMENSION: int = 768

    # ── Translation (Sarvam first, Gemini fallback) ────
    # sarvam-translate:v1 handles all 22 scheduled languages + English (2000 chars/request, formal only);
    # mayura:v1 handles the 11 core languages, supports code-mixed mode and "auto" source (1000 chars).
    SARVAM_TRANSLATE_MODEL: str = "sarvam-translate:v1"
    SARVAM_TRANSLATE_FALLBACK_MODEL: str = "mayura:v1"
    TRANSLATION_SARVAM_TIMEOUT_S: float = 20.0
    TRANSLATION_ENGINE_VERSION: str = "v1"

    # ── Account & access policy ────────────────────────
    # One-click demo accounts (never password-less in a real deployment: set false there).
    DEMO_LOGIN_ENABLED: bool = True
    # Self-registration may pick junior/paralegal; senior accounts are created by an existing senior.
    ALLOW_SELF_REGISTER_SENIOR: bool = False
    LOGIN_MAX_FAILURES: int = 8
    LOGIN_LOCKOUT_SECONDS: int = 600

    # ── Upload limits (bytes read into memory are capped) ──
    MAX_DOCUMENT_UPLOAD_MB: int = 25
    MAX_AUDIO_UPLOAD_MB: int = 25

    # ── Audio quality alerts (PRD section 9 starting values, tune on real audio) ──
    QUALITY_MIN_SNR_DB: float = 10.0
    QUALITY_MAX_PEAK_DBFS: float = -1.0
    QUALITY_MIN_CONFIDENCE: float = 0.60
    QUALITY_MIN_RMS_DBFS: float = -45.0

    # ── Consultation processing (summary preparation after "Stop") ──
    # How long POST /stop waits for the summary before answering "still processing" (202).
    STOP_INLINE_WAIT_SECONDS: float = 20.0
    # Hard ceiling for preparing a summary; after this the session is marked failed (retry allowed).
    SUMMARY_DEADLINE_SECONDS: float = 150.0
    # Views (transcript, history, downloads) are logged at most once per user per record per this many seconds.
    AUDIT_VIEW_DEDUPE_SECONDS: int = 3600

    # ── QA Settings ────────────────────────────────────
    # Legacy cut-off. The search pipeline now ranks by fused relevance (services/retrieval.py) and uses the two
    # settings below; this value is kept so existing .env files and compose overrides still load.
    QA_SIMILARITY_THRESHOLD: float = 0.72
    # Candidates below this fused relevance never reach the answering step (calibrated on tests/gold.py).
    QA_CANDIDATE_FLOOR: float = 0.22
    # The best evidence must reach this relevance, or the answer is "Not found in the records".
    QA_REFUSAL_THRESHOLD: float = 0.34
    # How many evidence passages the answering step may see and cite.
    QA_MAX_EVIDENCE: int = 6
    # Embedding calls per rolling minute (Gemini free tier allows 100 texts per minute).
    EMBED_TEXTS_PER_MINUTE: int = 90

    # ── Indian Legal Vocabulary (Sarvam keyterms) ──────
    SARVAM_KEYTERMS: list[str] = [
        "vakalatnama", "7/12 utara", "FIR", "BNS", "BNSS", "CrPC",
        "stay order", "adjournment", "panchnama", "tehsildar", "caveat",
        "affidavit", "bail", "anticipatory bail", "chargesheet", "remand",
        "section", "sub-section", "High Court", "Supreme Court", "district court",
        "civil court", "criminal court", "writ petition", "habeas corpus",
    ]

    # ── Computed Properties ────────────────────────────
    @property
    def ai_mode(self) -> str:
        mode = (self.AI_MODE or "auto").strip().lower()
        return mode if mode in ("auto", "cloud", "local", "demo") else "auto"

    @property
    def _cloud_allowed(self) -> bool:
        return self.ai_mode in ("auto", "cloud")

    @property
    def _local_allowed(self) -> bool:
        return self.ai_mode in ("auto", "local")

    @property
    def is_demo_mode(self) -> bool:
        """True when no engine at all is available (no keys, no on-device models), or AI_MODE=demo."""
        return not (self.has_gemini or self.has_sarvam or self.has_local_llm or self.has_local_speech)

    @property
    def has_gemini(self) -> bool:
        return self._cloud_allowed and bool(self.GEMINI_API_KEY and self.GEMINI_API_KEY.strip())

    @property
    def has_sarvam(self) -> bool:
        return self._cloud_allowed and bool(self.SARVAM_API_KEY and self.SARVAM_API_KEY.strip())

    def _local_on(self, engine: str) -> bool:
        """On-device engine `engine` may be used. In `local` mode the user chose it, so it is always on (a runner that
        stopped answering then shows as "couldn't be prepared", never as sample content). In `auto` mode it is only the
        backup once it is installed: LOCAL_READY is kept current by the app's background check (None = not checked)."""
        if not self._local_allowed:
            return False
        return self.ai_mode == "local" or LOCAL_READY.get(engine) is not False

    @property
    def has_local_llm(self) -> bool:
        return self._local_on("writer") and bool(self.LOCAL_LLM_URL.strip() and self.LOCAL_LLM_MODEL.strip())

    @property
    def has_local_embedding(self) -> bool:
        url = (self.LOCAL_EMBEDDING_URL or self.LOCAL_LLM_URL).strip()
        return self._local_on("search") and bool(url and self.LOCAL_EMBEDDING_MODEL.strip())

    @property
    def has_local_translate(self) -> bool:
        return self.has_local_llm and bool(self.LOCAL_TRANSLATE_MODEL.strip())

    @property
    def has_local_speech(self) -> bool:
        # Counted once the on-device set is installed (the writer), so a fresh workspace without keys opens in Demo
        # Mode rather than half on this computer.
        return self._local_on("speech") and self._local_on("writer") and bool(self.LOCAL_SPEECH_URL.strip())

    @property
    def has_local_ocr(self) -> bool:
        return self._local_allowed and bool(self.LOCAL_OCR)

    @property
    def local_only(self) -> bool:
        """Every engine in use runs on this computer (no cloud engine is configured or allowed)."""
        return not (self.has_gemini or self.has_sarvam) and (self.has_local_llm or self.has_local_speech)

    @property
    def speech_provider_name(self) -> str:
        if self.has_sarvam:
            return "sarvam"
        if self.has_local_speech:
            return "local"
        if self.has_gemini:
            return "gemini"
        return "mock"

    @property
    def llm_provider_name(self) -> str:
        if self.has_gemini:
            return "gemini"
        if self.has_local_llm:
            return "local"
        return "mock"


# Which on-device engines are installed and answering: {"writer", "search", "speech"} -> True / False / None (not
# checked yet, e.g. in tests). Updated by providers.local_ai.probe(); read by Settings._local_on().
LOCAL_READY: dict[str, Optional[bool]] = {"writer": None, "search": None, "speech": None}

settings = Settings()
