"""数据库连接管理"""
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from app.config import settings

logger = logging.getLogger(__name__)

# SQLite 不支持 pool_size/max_overflow，按驱动类型区分配置
if "sqlite" in settings.DATABASE_URL:
    engine = create_async_engine(
        settings.DATABASE_URL,
        echo=settings.DEBUG,
        connect_args={"check_same_thread": False},
    )
else:
    engine = create_async_engine(
        settings.DATABASE_URL,
        echo=settings.DEBUG,
        pool_size=10,
        max_overflow=20,
    )

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def _migrate_product_scores(conn):
    """给已有的 product_scores 表补充新字段（create_all 不会修改已有表）"""
    if "sqlite" not in settings.DATABASE_URL:
        return  # 非 SQLite 用 Alembic 管理

    # 检查表是否存在
    result = await conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name='product_scores'")
    )
    if not result.fetchone():
        return  # 表不存在，create_all 会创建完整表

    # 获取现有列名
    result = await conn.execute(text("PRAGMA table_info('product_scores')"))
    existing_columns = {row[1] for row in result.fetchall()}

    migrations = {
        "overall_confidence": "ALTER TABLE product_scores ADD COLUMN overall_confidence FLOAT DEFAULT 0.0",
        "grade": "ALTER TABLE product_scores ADD COLUMN grade VARCHAR(10)",
        "recommendation": "ALTER TABLE product_scores ADD COLUMN recommendation VARCHAR(50)",
        "missing_fields": "ALTER TABLE product_scores ADD COLUMN missing_fields TEXT",
        "evidence": "ALTER TABLE product_scores ADD COLUMN evidence TEXT",
        # v2 新字段
        "risk_gate": "ALTER TABLE product_scores ADD COLUMN risk_gate VARCHAR(20)",
        "opportunity_score": "ALTER TABLE product_scores ADD COLUMN opportunity_score FLOAT",
        "execution_score": "ALTER TABLE product_scores ADD COLUMN execution_score FLOAT",
        "execution_detail_score": "ALTER TABLE product_scores ADD COLUMN execution_detail_score FLOAT",
    }

    for col, sql in migrations.items():
        if col not in existing_columns:
            await conn.execute(text(sql))
            logger.info(f"Migration: 已添加 product_scores.{col} 列")


async def init_db():
    """创建所有表，若无用户则自动创建默认管理员账号"""
    import app.models  # noqa: F401 — 确保所有模型已注册
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _migrate_product_scores(conn)

    # 自动创建默认管理员账号（仅当用户表为空时）
    from sqlalchemy import select
    from app.models.user import User
    from app.core.security import hash_password
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).limit(1))
        if not result.scalar_one_or_none():
            user = User(
                email="admin@productscout.com",
                password_hash=hash_password("admin123"),
                display_name="管理员",
            )
            session.add(user)
            await session.commit()