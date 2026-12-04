"""统一证据账本 API。"""
from fastapi import APIRouter, Query

from app.schemas.common import APIResponse
from app.services.evidence_service import (
    compact_evidence_record,
    evidence_summary,
    load_evidence_records,
)

router = APIRouter()


@router.get("/{entity_type}/{entity_id}")
async def list_evidence_records(
    entity_type: str,
    entity_id: str,
    source: str = Query(default="", description="可选：按 source 过滤"),
    limit: int = Query(default=50, ge=1, le=200),
):
    """查看某个实体的证据记录。

    例如 keyword/neck fan 可返回竞品 CSV、真实流量词、1688、AI 建议等记录。
    """
    records = await load_evidence_records(entity_type, entity_id, source=source, limit=limit)
    summary = await evidence_summary(entity_type, entity_id, limit=limit)
    return APIResponse(
        data={
            "summary": summary,
            "records": [compact_evidence_record(record) for record in records],
        },
        source="real" if records else "mock",
    )
