"""产品评分模型"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Text, Integer, Float, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ProductScore(Base):
    __tablename__ = "product_scores"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id", ondelete="CASCADE"), nullable=False)

    composite_score: Mapped[float] = mapped_column(Float, nullable=True)
    overall_confidence: Mapped[float] = mapped_column(Float, nullable=True, default=0.0)

    # v2 新字段
    risk_gate: Mapped[str] = mapped_column(String(20), nullable=True)
    opportunity_score: Mapped[float] = mapped_column(Float, nullable=True)
    execution_score: Mapped[float] = mapped_column(Float, nullable=True)

    market_score: Mapped[float] = mapped_column(Float, nullable=True)
    competition_score: Mapped[float] = mapped_column(Float, nullable=True)
    profit_score: Mapped[float] = mapped_column(Float, nullable=True)
    trend_score: Mapped[float] = mapped_column(Float, nullable=True)
    execution_detail_score: Mapped[float] = mapped_column(Float, nullable=True)  # 原 barrier_score

    grade: Mapped[str] = mapped_column(String(10), nullable=True)
    recommendation: Mapped[str] = mapped_column(String(50), nullable=True)
    missing_fields: Mapped[str] = mapped_column(Text, nullable=True)  # JSON array
    evidence: Mapped[str] = mapped_column(Text, nullable=True)  # JSON array

    demand_detail: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    competition_detail: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    profit_detail: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    trend_detail: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    barrier_detail: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string

    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    version: Mapped[int] = mapped_column(Integer, default=1)