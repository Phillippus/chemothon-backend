from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CHEMOTHON_", env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./chemothon.db"
    token_hash_secret: str = "change-me-in-production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
