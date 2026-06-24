"""趋势数据模型"""
import uuid
from datetime import datetime, timezone, date
from sqlalchemy import String, Text, Integer, Float, Date, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class TrendData(Base):
    __tablename__ = "trend_data"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    keyword: Mapped[str] = mapped_column(String(500), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    data_date: Mapped[date] = mapped_column(Date, name="date", nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=True)
    raw_value: Mapped[str] = mapped_column(Text, nullable=True)  # JSON string
    category: Mapped[str] = mapped_column(String(255), nullable=True)
    region: Mapped[str] = mapped_column(String(10), default="US")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))