"""异步任务状态查询接口"""
from fastapi import APIRouter
from celery.result import AsyncResult
from app.core.celery_app import celery_app
from app.schemas.common import APIResponse

router = APIRouter()


@router.get("/task/{task_id}")
async def get_task_status(task_id: str):
    """查询异步任务状态"""
    result = AsyncResult(task_id, app=celery_app)

    if result.state == "PENDING":
        return APIResponse(data={
            "task_id": task_id,
            "status": "PENDING",
            "result": None,
        })
    elif result.state == "FAILURE":
        return APIResponse(data={
            "task_id": task_id,
            "status": "FAILURE",
            "error": str(result.info),
        }, success=False)
    elif result.state == "SUCCESS":
        return APIResponse(data={
            "task_id": task_id,
            "status": "SUCCESS",
            "result": result.result,
        })
    else:
        return APIResponse(data={
            "task_id": task_id,
            "status": result.state,
            "result": result.result if result.state == "STARTED" else None,
        })