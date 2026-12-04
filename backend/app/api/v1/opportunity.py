"""机会评分与选品雷达接口。"""

from typing import Annotated, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.schemas.common import APIResponse
from app.services.decision_run_service import record_decision_run_from_radar
from app.services.external_market_sources import build_market_source_readiness
from app.services.opportunity_audit import compare_radar_decisions, opportunity_audit_store, record_radar_decision
from app.services.opportunity_radar_service import build_opportunity_radar

router = APIRouter()


class OpportunityRadarRequest(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=200)
    category: str = Field(default="general", max_length=120)
    target_market: str = Field(default="US", max_length=20)
    target_price: Optional[float] = Field(default=None, ge=0)
    include_ai: bool = True


@router.get("/logs")
async def opportunity_logs(
    limit: Annotated[int, Query(ge=1, le=200, description="返回最近 N 条评分审计记录")] = 50,
):
    """查询最近机会评分审计记录。"""
    records = opportunity_audit_store.list_recent(limit)
    return APIResponse(
        data={
            "total": len(records),
            "records": records,
        },
        source="real",
    )


@router.post("/radar")
async def opportunity_radar(req: OpportunityRadarRequest):
    """首页选品雷达 — 关键词到产品方向的全链路初筛。"""
    radar = await build_opportunity_radar(
        keyword=req.keyword,
        category=req.category,
        target_market=req.target_market,
        target_price=req.target_price,
        include_ai=req.include_ai,
    )
    record_radar_decision(
        radar=radar,
        request_params=req.model_dump(),
    )
    decision_run = record_decision_run_from_radar(
        radar,
        request_params=req.model_dump(),
    )
    if decision_run:
        radar["decision_run"] = {
            "run_id": decision_run["run_id"],
            "created_at": decision_run["created_at"],
            "entrypoint": decision_run["entrypoint"],
            "decision": decision_run["decision"],
            "confidence": decision_run["confidence"],
        }
    return APIResponse(
        data=radar,
        source=radar.get("data_source", "mock"),
    )


@router.get("/source-readiness")
async def opportunity_source_readiness():
    """第一批市场机会雷达外部数据源接入状态。"""
    return APIResponse(
        data=build_market_source_readiness(),
        source="real",
    )


@router.get("/radar/history")
async def opportunity_radar_history(
    keyword: Annotated[str, Query(description="可选：按关键词过滤")] = "",
    limit: Annotated[int, Query(ge=1, le=200, description="返回最近 N 条雷达决策记录")] = 50,
):
    """查询机会雷达历史决策单。"""
    records = opportunity_audit_store.list_radar_recent(keyword=keyword, limit=limit)
    return APIResponse(
        data={
            "total": len(records),
            "records": records,
            "comparison": compare_radar_decisions(records),
        },
        source="real" if records else "mock",
    )
