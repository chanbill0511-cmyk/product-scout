"""风险报告模型"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Text, Integer, Float, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class RiskReport(Base):
    __tablename__ = "risk_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id", ondelete="CASCADE"), nullable=False)

    risk_score: Mapped[float] = mapped_column(Float, nullable=True)
    patent_risk: Mapped[float] = mapped_column(Float, nullable=True)
    trademark_risk: Mapped[float] = mapped_column(Float, nullable=True)
    compliance_risk: Mapped[float] = mapped_column(Float, nullable=True)
    platform_risk: Mapped[float] = mapped_column(Float, nullable=True)
    supply_chain_risk: Mapped[float] = mapped_column(Float, nullable=True)

    patent_matches: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    patent_count: Mapped[int] = mapped_column(Integer, nullable=True)
    trademark_matches: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    missing_certs: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    complaint_history: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    tariff_info: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    warning_flags: Mapped[str] = mapped_column(Text, nullable=True)  # JSON array as string

    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    version: Mapped[int] = mapped_column(Integer, default=1)