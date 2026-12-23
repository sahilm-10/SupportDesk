from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    database_url: str = (
        "postgresql+psycopg://supportdesk:supportdesk@localhost:5432/supportdesk"
    )
    storage_dir: str = "storage"
    imap_poll_seconds: int = 60
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # AI provider: "ollama" (local) | "openai_compatible" (Groq/OpenAI) | "mock"
    ai_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "qwen2.5:1.5b"

    # Cloud OpenAI-compatible fallback (e.g. Groq free tier or OpenAI)
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_model: str = "llama-3.1-8b-instant"

    # Legacy alias kept for compatibility
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def normalized_database_url(self) -> str:
        """Ensure postgres:// or postgresql:// URLs use psycopg v3 driver."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url


settings = Settings()
