"""统一选品决策单 API。"""
from fastapi import APIRouter, HTTPException, Query

from app.schemas.common import APIResponse
from app.services.decision_run_service import (
    compact_decision_run,
    decision_run_store,
    summarize_decision_runs,
)

router = APIRouter()


@router.get("")
async def list_decision_runs(
    keyword: str = Query(default="", description="按关键词模糊过滤"),
    entrypoint: str = Query(default="", description="按来源过滤"),
    decision: str = Query(default="", description="按决策过滤"),
    limit: int = Query(default=30, ge=1, le=200),
):
    """查询最近选品决策单。"""
    records = decision_run_store.list_recent(
        keyword=keyword,
        entrypoint=entrypoint,
        decision=decision,
        limit=limit,
    )
    return APIResponse(
        data={
            "total": len(records),
            "summary": summarize_decision_runs(records),
            "records": [compact_decision_run(record) for record in records],
        },
        source="real" if records else "mock",
    )


@router.get("/{run_id}")
async def get_decision_run(run_id: str):
    """查看单次选品决策单完整摘要。"""
    record = decision_run_store.get(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Decision run not found")
    return APIResponse(data=record, source="real")
