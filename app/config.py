from pathlib import Path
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
        env_file=".env",
        extra="ignore",
    )


settings = Settings()
