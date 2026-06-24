"""供应链模型"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Integer, Float, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class SupplyChain(Base):
    __tablename__ = "supply_chain"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="1688")
    wholesale_price: Mapped[float] = mapped_column(Float, nullable=True)
    moq: Mapped[int] = mapped_column(Integer, nullable=True)
    supplier_name: Mapped[str] = mapped_column(String(255), nullable=True)
    supplier_rating: Mapped[float] = mapped_column(Float, nullable=True)
    supplier_years: Mapped[int] = mapped_column(Integer, nullable=True)
    shipping_cost: Mapped[float] = mapped_column(Float, nullable=True)
    fba_fee: Mapped[float] = mapped_column(Float, nullable=True)
    tariff_cost: Mapped[float] = mapped_column(Float, nullable=True)
    total_cost: Mapped[float] = mapped_column(Float, nullable=True)
    estimated_margin: Mapped[float] = mapped_column(Float, nullable=True)
    hs_code: Mapped[str] = mapped_column(String(20), nullable=True)
    data_fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))