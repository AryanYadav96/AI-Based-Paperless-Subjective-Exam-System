from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "AI Paperless Subjective Examination System"
    ENVIRONMENT: str = "development"
    SECRET_KEY: str = "dev-secret-key-change-in-production-min-32-chars"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 240

    DATABASE_URL: str = "sqlite:///./ai_exam.db"

    NLP_SERVICE_URL: str = "http://127.0.0.1:8001"
    NLP_USE_HTTP_MICROSERVICE: bool = False
    NLP_ENGINE_MODE: str = "auto"

    DEFAULT_AUTOSAVE_INTERVAL_SEC: int = 20
    AUTO_STOP_ON_CHEATING: bool = True
    MAX_CHEATING_WARNINGS: int = 3
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


settings = Settings()
