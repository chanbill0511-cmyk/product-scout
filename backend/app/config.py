"""应用配置管理"""
import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


def _read_version() -> str:
    """从 VERSION 文件读取版本号，不存在则使用默认值"""
    try:
        # 查找 VERSION 文件：优先当前目录，再向上查找
        for base in [Path(__file__).resolve().parent.parent.parent, Path.cwd()]:
            version_file = base / "VERSION"
            if version_file.exists():
                return version_file.read_text().strip()
    except Exception:
        pass
    return "1.0.0"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")
    # 数据库 (默认 SQLite，生产环境通过 .env 覆盖为 PostgreSQL)
    DATABASE_URL: str = "sqlite+aiosqlite:///" + str(Path(__file__).resolve().parents[1] / "product_scout.db")
    REDIS_URL: str = "redis://localhost:6379/0"
    ELASTICSEARCH_URL: str = "http://localhost:9200"

    # JWT
    JWT_SECRET: Optional[str] = None
    JWT_SECRET_PATH: str = str(Path(__file__).resolve().parents[1] / "data/private/jwt_secret")
    CREDENTIAL_STORE_PATH: str = str(Path(__file__).resolve().parents[1] / "data/private/api_keys.json")
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440

    # Amazon SP-API
    SP_API_REFRESH_TOKEN: Optional[str] = None
    SP_API_CLIENT_ID: Optional[str] = None
    SP_API_CLIENT_SECRET: Optional[str] = None
    SP_API_SELLER_ID: Optional[str] = None

    # Claude API
    CLAUDE_API_KEY: Optional[str] = None

    DEEPSEEK_API_KEY: Optional[str] = None

    # OpenAI Embedding
    OPENAI_API_KEY: Optional[str] = None

    # Jungle Scout (Phase 2)
    JS_API_KEY: Optional[str] = None

    # Keepa (Phase 2)
    KEEPA_API_KEY: Optional[str] = None

    # First-wave external market intelligence sources
    EBAY_CLIENT_ID: Optional[str] = None
    EBAY_CLIENT_SECRET: Optional[str] = None
    ETSY_API_KEY: Optional[str] = None
    ETSY_CLIENT_SECRET: Optional[str] = None
    PRODUCT_HUNT_CLIENT_ID: Optional[str] = None
    PRODUCT_HUNT_CLIENT_SECRET: Optional[str] = None
    ENABLE_EXTERNAL_MARKET_SIGNALS: bool = True

    # Bright Data
    BRIGHTDATA_API_KEY: Optional[str] = None

    # Patent / design data sources
    PATENTSVIEW_API_KEY: Optional[str] = None
    EUIPO_API_KEY: Optional[str] = None
    WIPO_API_USERNAME: Optional[str] = None
    WIPO_API_PASSWORD: Optional[str] = None
    # Google Patents BigQuery
    GOOGLE_CLOUD_PROJECT: Optional[str] = None
    GOOGLE_PATENTS_BIGQUERY_ENABLED: bool = False
    GOOGLE_APPLICATION_CREDENTIALS: Optional[str] = None
    GOOGLE_BIGQUERY_MAX_BYTES_BILLED: int = 5_000_000_000
    THIRD_PARTY_PATENT_API_KEY: Optional[str] = None

    # 1688 Scraper 微服务
    S1688_SCRAPER_URL: str = "http://127.0.0.1:8002"

    # App
    APP_NAME: str = "ProductScout API"
    APP_VERSION: str = _read_version()
    DEBUG: bool = False
    CORS_ORIGINS: list[str] = ["http://127.0.0.1:3000", "http://localhost:3000"]

settings = Settings()
