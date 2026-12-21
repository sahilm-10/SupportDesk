from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    database_url: str = (
        "postgresql+psycopg://supportdesk:supportdesk@localhost:5432/supportdesk"
    )
    storage_dir: str = "storage"
    imap_poll_seconds: int = 60

    # Local LLM via Ollama (free, private, runs locally)
    ai_provider: str = "ollama"  # "ollama" | "mock" | "openai"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "qwen2.5:1.5b"

    # Optional OpenAI fallback
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
