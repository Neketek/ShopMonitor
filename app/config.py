from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    app_name: str = "ShopMonitor"
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: Path = BASE_DIR / "data" / "shopmonitor.db"
    reload: bool = False
    open_browser: bool = True

    model_config = SettingsConfigDict(
        env_prefix="SHOPMONITOR_",
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8-sig",
        extra="ignore",
    )

    @field_validator("db_path", mode="after")
    @classmethod
    def resolve_relative_db_path(cls, v: Path) -> Path:
        if not v.is_absolute():
            return (BASE_DIR / v).resolve()
        return v


settings = Settings()
