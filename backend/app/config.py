"""应用配置管理"""
import os
from pathlib import Path
from pydantic_settings import BaseSettings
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
    # 数据库 (默认 SQLite，生产环境通过 .env 覆盖为 PostgreSQL)
    DATABASE_URL: str = "sqlite+aiosqlite:///./product_scout.db"
    REDIS_URL: str = "redis://localhost:6379/0"
    ELASTICSEARCH_URL: str = "http://localhost:9200"

    # JWT
    JWT_SECRET: str = "dev-secret-key-change-in-production-min-32-chars!!"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440

    # Amazon SP-API
    SP_API_REFRESH_TOKEN: Optional[str] = None
    SP_API_CLIENT_ID: Optional[str] = None
    SP_API_CLIENT_SECRET: Optional[str] = None

    # Claude API
    CLAUDE_API_KEY: Optional[str] = None

    # OpenAI Embedding
    OPENAI_API_KEY: Optional[str] = None

    # Jungle Scout (Phase 2)
    JS_API_KEY: Optional[str] = None

    # Keepa (Phase 2)
    KEEPA_API_KEY: Optional[str] = None

    # Bright Data
    BRIGHTDATA_API_KEY: Optional[str] = None

    # App
    APP_NAME: str = "ProductScout API"
    APP_VERSION: str = _read_version()
    DEBUG: bool = True
    CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()