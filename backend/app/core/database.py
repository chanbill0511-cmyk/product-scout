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
            from app.core.workspace import verify_account_scope
            await verify_account_scope(session)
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


async def _migrate_users(conn):
    if conn.dialect.name != "sqlite":
        return
    result = await conn.execute(text("PRAGMA table_info('users')"))
    columns = {row[1] for row in result.fetchall()}
    for name, statement in {
        'is_owner': "ALTER TABLE users ADD COLUMN is_owner BOOLEAN NOT NULL DEFAULT 0",
        'token_version': "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0",
    }.items():
        if name not in columns:
            await conn.execute(text(statement))
    # Existing installations designate one original owner without changing hashes.
    eligible = "NOT (id='local' AND email='legacy-local@productscout.invalid' AND is_active=0 AND is_owner=0)" if 'is_active' in columns else "1=1"
    await conn.execute(text(f"UPDATE users SET is_owner=1 WHERE id=(SELECT id FROM users WHERE {eligible} ORDER BY created_at,id LIMIT 1) AND NOT EXISTS(SELECT 1 FROM users WHERE is_owner=1)"))


async def _migrate_legacy_local_chats(conn):
    """Retain known pre-auth local history under a disabled archive principal.

    Never infer ownership for an arbitrary orphan, rewrite a chat, or promote
    this principal to owner. All changes share the startup schema transaction.
    """
    if conn.dialect.name != "sqlite":
        return
    table = await conn.execute(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_history'"))
    if not table.first():
        return
    orphan = await conn.execute(text("SELECT 1 FROM chat_history WHERE user_id='local' AND NOT EXISTS(SELECT 1 FROM users WHERE id='local') LIMIT 1"))
    if not orphan.first():
        return
    import secrets
    from app.models.user import User
    from app.core.security import hash_password
    await conn.execute(User.__table__.insert().values(
        id='local', email='legacy-local@productscout.invalid',
        display_name='Legacy local archive (disabled)',
        password_hash=hash_password(secrets.token_urlsafe(48)),
        is_active=False, is_owner=False, token_version=0,
    ))


async def init_db():
    """Initialize schema and owner metadata; never create a known-password user."""
    import app.models  # noqa: F401
    from app.core.security import get_jwt_secret
    get_jwt_secret()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _migrate_product_scores(conn)
        await _migrate_users(conn)
        await _migrate_legacy_local_chats(conn)
        from app.core.workspace import initialize_scope
        await initialize_scope(conn)
