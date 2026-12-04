"""利润与首单现金 API；计算与来源策略由独立服务负责。"""
from fastapi import APIRouter, HTTPException

from app.schemas.common import APIResponse
from app.schemas.profit import ConfirmedFeeInputs, FeeVersionCreate, ProfitCalcRequest
from app.services.fee_version_service import fee_version_store
from app.core.selection_db import SelectionDatabaseError
from app.services.profit_scenarios import calculate_scenarios

router = APIRouter()


@router.post("/calculate")
async def calculate_profit(req: ProfitCalcRequest):
    try:
        data = calculate_scenarios(req, fee_version_store)
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail="费用数据库不可用，请检查或恢复数据库") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return APIResponse(data=data, source="derived")


@router.get("/fee-versions")
async def list_fee_versions():
    try:
        records = fee_version_store.list_versions()
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail="费用数据库不可用，请检查或恢复数据库") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return APIResponse(data={"total": len(records), "records": records}, source="real")


@router.post("/fee-versions")
async def create_fee_version(payload: FeeVersionCreate):
    try:
        record = fee_version_store.create(payload.model_dump(exclude_none=True, exclude_unset=True))
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail="费用数据库不可用，请检查或恢复数据库") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return APIResponse(data=record, message="费用版本已创建", source="real")


@router.post("/fee-versions/{version}/activate")
async def activate_fee_version(version: str):
    try:
        record = fee_version_store.activate(version)
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail="费用数据库不可用，请检查或恢复数据库") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not record:
        raise HTTPException(status_code=404, detail="费用版本不存在")
    return APIResponse(data=record, message="费用版本已启用", source="real")
