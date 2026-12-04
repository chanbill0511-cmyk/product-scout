"""Amazon 费用版本目录。

费用版本独立于计算代码保存，历史评估始终引用原版本；新增版本不会覆盖旧结果。
"""
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Optional

from app.schemas.common import now_iso
from app.core.selection_db import SelectionDB, SelectionDatabaseError, DEFAULT_SELECTION_DB_PATH


DEFAULT_FEE_PATH = DEFAULT_SELECTION_DB_PATH
BUILTIN_VERSION = {
    "fee_version": "US-FBA-2024-reference-v1",
    "effective_date": "2024-01-01",
    "marketplace": "US",
    "currency": "USD",
    "category": "*",
    "size_tier": "*",
    "source": "内置参考费率，正式下单前需按 Amazon 最新费率核验",
    "last_verified_at": None,
    "verification": "reference_only",
    "active": True,
    "fba_fees": {
        "standard_small": {"pick_pack": 2.16, "weight_per_lb": 0.15, "storage_per_cuft": 0.87},
        "standard_large": {"pick_pack": 2.88, "weight_per_lb": 0.22, "storage_per_cuft": 0.87},
        "oversize": {"pick_pack": 5.26, "weight_per_lb": 0.38, "storage_per_cuft": 0.56},
    },
    "referral_rates": {
        "general": 0.15,
        "electronics": 0.08,
        "beauty": 0.15,
        "clothing": 0.17,
        "home": 0.15,
        "sports": 0.15,
        "baby": 0.15,
        "health": 0.15,
        "kitchen": 0.15,
        "pet": 0.15,
        "food": 0.15,
        "office": 0.15,
        "tools": 0.12,
        "automotive": 0.12,
        "toys": 0.15,
        "jewelry": 0.20,
        "shoes": 0.15,
    },
}


class FeeVersionStore:
    """Immutable fee contents with transactionally exclusive activation."""

    NAMESPACE = "fee_versions"

    def __init__(self, path: Optional[Path] = None):
        self.db = SelectionDB(path)
        self.path = self.db.path

    @staticmethod
    def _record(document):
        payload = deepcopy(document.payload)
        if payload.get("fee_version") != document.id:
            raise SelectionDatabaseError("费用版本标识与数据库记录不一致")
        payload.update(revision=document.revision, created_at=document.created_at, updated_at=document.updated_at)
        return payload

    def _records(self, tx):
        records = [self._record(item) for item in tx.list(self.NAMESPACE)]
        if not any(item["fee_version"] == BUILTIN_VERSION["fee_version"] for item in records):
            reference = deepcopy(BUILTIN_VERSION)
            reference.update(revision=0, active=not any(item.get("active") for item in records))
            records.append(reference)
        return records

    def list_versions(self) -> list[dict]:
        with self.db.read() as tx:
            records = self._records(tx)
        return sorted(records, key=lambda item: (str(item.get("effective_date") or ""), item.get("created_at", "")), reverse=True)

    def get(self, version: str) -> Optional[dict]:
        with self.db.read() as tx:
            return next((item for item in self._records(tx) if item["fee_version"] == version), None)

    @staticmethod
    def _resolve(records, version, marketplace, currency):
        if marketplace != "US" or currency != "USD":
            raise ValueError("当前费用计算仅支持Amazon美国站和USD")
        if version:
            matched = next((item for item in records if item["fee_version"] == version), None)
            if not matched:
                raise ValueError(f"Unknown fee version: {version}")
            if matched.get("marketplace") != marketplace or matched.get("currency", "USD") != currency:
                raise ValueError("费用版本的站点或币种不匹配")
            return deepcopy(matched)
        matched = next((item for item in records if item.get("active") and item.get("marketplace") == marketplace
                        and item.get("currency", "USD") == currency), BUILTIN_VERSION)
        return deepcopy(matched)

    def resolve(self, version: Optional[str] = None, *, marketplace: str = "US", currency: str = "USD") -> dict:
        with self.db.read() as tx:
            return self._resolve(self._records(tx), version, marketplace, currency)

    def create(self, payload: dict) -> dict:
        with self.db.write() as tx:
            records = self._records(tx)
            name = str(payload.get("fee_version") or f"fee-{uuid.uuid4().hex[:8]}").strip()
            if any(item["fee_version"] == name for item in records):
                raise ValueError("Fee version already exists")
            base = self._resolve(records, payload.get("base_version"), payload.get("marketplace", "US"), payload.get("currency", "USD"))
            now = now_iso()
            record = {**base, **deepcopy(payload), "fee_version": name,
                      "active": bool(payload.get("active", False)), "created_at": now}
            record["verification"] = "user_confirmed_inputs" if payload.get("confirmed_fees") else "reference_only"
            if not payload.get("confirmed_fees"):
                record.pop("confirmed_fees", None)
            for key in ("base_version", "revision", "updated_at"):
                record.pop(key, None)
            if record["active"]:
                for document in tx.list(self.NAMESPACE):
                    if document.payload.get("active"):
                        updated = {**document.payload, "active": False}
                        tx.replace(self.NAMESPACE, document.id, updated, expected_revision=document.revision, updated_at=now)
            document = tx.insert(self.NAMESPACE, name, record, created_at=now)
            return self._record(document)

    def activate(self, version: str) -> Optional[dict]:
        with self.db.write() as tx:
            records = self._records(tx)
            target = next((item for item in records if item["fee_version"] == version), None)
            if target is None:
                return None
            if target.get("marketplace") != "US" or target.get("currency", "USD") != "USD":
                raise ValueError("当前仅支持激活美国站USD费用版本")
            now = now_iso()
            for document in tx.list(self.NAMESPACE):
                active = document.id == version
                if bool(document.payload.get("active")) != active:
                    tx.replace(self.NAMESPACE, document.id, {**document.payload, "active": active},
                               expected_revision=document.revision, updated_at=now)
            selected = tx.get(self.NAMESPACE, version)
            if selected is None:  # The built-in reference is normally virtual.
                record = deepcopy(BUILTIN_VERSION)
                selected = tx.insert(self.NAMESPACE, version, record, created_at=now)
            return self._record(selected)


fee_version_store = FeeVersionStore()
