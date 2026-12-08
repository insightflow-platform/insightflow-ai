"""Runtime settings, read from environment variables (see .env.example)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv_into_environ() -> None:
    """Some modules (reliability, notifications, ingestion) read os.environ directly. Make a local .env apply to them
    too, the same way pydantic reads it for Settings. Real environment variables always win."""
    import os
    for f in (Path.cwd() / ".env", Path.cwd().parent / ".env", BACKEND_DIR / ".env", BACKEND_DIR.parent / ".env"):
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv_into_environ()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), env_file_encoding="utf-8", extra="ignore")

    app_env: str = "production"        # fail closed: set APP_ENV=development locally for /docs
    # --- security
    api_key: str = Field("", description="Service key that n8n sends in X-API-Key")
    jwt_secret: str = Field("", description="HMAC secret for web-app login tokens")
    jwt_expire_minutes: int = 720
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    admin_username: str = "admin"
    admin_password: str = ""
    # --- database
    database_url: str = Field("", description="insightflow_app role: app tables + ML reads")
    readonly_database_url: str = Field("", description="insightflow_readonly role: agent SQL only")
    # --- SQL guard
    max_rows: int = 100
    sql_timeout_ms: int = 5000
    max_sql_attempts: int = 3          # first try + 2 retries per question
    max_sql_length: int = 4000
    # --- LLM (Groq) and embeddings (Gemini)
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_api_key: str = ""
    gemini_embed_model: str = "gemini-embedding-001"
    embed_dim: int = 768
    # --- agent engine
    agent_engine: str = "auto"         # auto | n8n | builtin
    n8n_chat_webhook_url: str = ""
    n8n_webhook_secret: str = ""
    n8n_api_url: str = ""              # e.g. https://yourname.app.n8n.cloud
    n8n_api_key: str = ""
    # --- charts
    quickchart_base_url: str = "https://quickchart.io"
    # --- ML
    model_dir: Path = BACKEND_DIR / "models"
    churn_horizon_days: int = 90
    churn_amber_threshold: float = 0.55
    churn_risk_threshold: float = 0.78
    anomaly_min_deviation_pct: float = 25.0
    anomaly_min_robust_z: float = 3.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
