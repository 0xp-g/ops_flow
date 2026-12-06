from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OF_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://postgres@localhost:5433/opsflow"
    redis_url: str = "redis://localhost:6379/3"
    jwt_secret: str = "dev-only-change-me-opsflow-jwt-secret"
    jwt_ttl_minutes: int = 60
    static_dir: str | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
