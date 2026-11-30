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
    GEMINI_MODEL: str = "gemini-3.8-flash"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIMENSION: int = 768

    # ── QA Settings ────────────────────────────────────
    QA_SIMILARITY_THRESHOLD: float = 0.72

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
    def is_demo_mode(self) -> bool:
        """True when neither Gemini nor Sarvam keys are configured."""
        return not self.has_gemini and not self.has_sarvam

    @property
    def has_gemini(self) -> bool:
        return bool(self.GEMINI_API_KEY and self.GEMINI_API_KEY.strip())

    @property
    def has_sarvam(self) -> bool:
        return bool(self.SARVAM_API_KEY and self.SARVAM_API_KEY.strip())

    @property
    def speech_provider_name(self) -> str:
        if self.has_sarvam:
            return "sarvam"
        if self.has_gemini:
            return "gemini"
        return "mock"

    @property
    def llm_provider_name(self) -> str:
        if self.has_gemini:
            return "gemini"
        return "mock"


settings = Settings()
