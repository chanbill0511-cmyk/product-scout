"""产品快照模型 — 历史数据回测基础"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Text, Integer, Float, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ProductSnapshot(Base):
    """产品每日快照 — 用于回测评分有效性"""
    __tablename__ = "product_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    asin: Mapped[str] = mapped_column(String(20), nullable=False)

    # 产品快照数据
    price: Mapped[float] = mapped_column(Float, nullable=True)
    bsr_rank: Mapped[int] = mapped_column(Integer, nullable=True)
    bsr_category: Mapped[str] = mapped_column(String(255), nullable=True)
    review_count: Mapped[int] = mapped_column(Integer, nullable=True)
    rating: Mapped[float] = mapped_column(Float, nullable=True)
    is_available: Mapped[bool] = mapped_column(default=True)

    # 评分快照
    composite_score: Mapped[float] = mapped_column(Float, nullable=True)
    grade: Mapped[str] = mapped_column(String(10), nullable=True)
    overall_confidence: Mapped[float] = mapped_column(Float, nullable=True)

    # 数据源信息
    data_source: Mapped[str] = mapped_column(String(20), nullable=True)  # real/ai/mock
    note: Mapped[str] = mapped_column(Text, nullable=True)

    snapshot_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


class KeywordSnapshot(Base):
    """关键词快照 — 用于趋势回测"""
    __tablename__ = "keyword_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    keyword: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    search_volume: Mapped[int] = mapped_column(Integer, nullable=True)
    trend_value: Mapped[float] = mapped_column(Float, nullable=True)
    cpc: Mapped[float] = mapped_column(Float, nullable=True)
    competitor_count: Mapped[int] = mapped_column(Integer, nullable=True)
    data_source: Mapped[str] = mapped_column(String(20), nullable=True)
    snapshot_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )