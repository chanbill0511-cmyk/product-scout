from contextlib import asynccontextmanager
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from app.config import settings
from app.core.candidate_timing import CANDIDATE_DETAIL_PATH, SLOW_CANDIDATE_RESPONSE_SECONDS
from app.core.workspace import workspace_scope
from app.core.selection_db import SelectionDatabaseError
from app.core.exceptions import ProductScoutException
from app.core.database import init_db
from app.core.scheduler import start_amazon_catalog_monitor, start_amazon_feedback_monitor, stop_monitor
from app.services.cloud_review_reports import cloud_review_reports
from app.services.amazon_refresh_jobs import amazon_refresh_jobs
from app.services.amazon_research_jobs import amazon_research_jobs
from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs
from app.services.integration_runtime_service import external_calls_disabled
from app.services.amazon_report_inbox import report_inbox
from app.api.v1.router import router as v1_router

logger = logging.getLogger("productscout.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时：自动创建数据库表
    await init_db()
    await report_inbox.start()
    amazon_refresh_jobs.register_queue(amazon_research_jobs)
    amazon_refresh_jobs.register_queue(opportunity_discovery_jobs)
    if not external_calls_disabled():
        await amazon_refresh_jobs.start()
        await cloud_review_reports.start()
    # 本地调度循环仅处理已明确启用且在范围内的项目。
    if not external_calls_disabled():
        start_amazon_feedback_monitor(interval_hours=6)
        start_amazon_catalog_monitor()
    try:
        yield
    finally:
        await report_inbox.stop()
        await cloud_review_reports.stop()
        await stop_monitor()
        await amazon_refresh_jobs.stop()
        from app.core.cache import cache
        await cache.close()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Server-Timing", "X-Performance-ID"],
)

# 路由
app.include_router(v1_router, prefix="/api/v1")


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    request.state.request_started_at = started
    response = await call_next(request)
    response.headers["X-Workspace-Scope"] = workspace_scope()
    response.headers["X-Request-ID"] = request_id
    if getattr(request.state, "candidate_detail_timing", None) is not None:
        _record_candidate_timing(request, response)
    else:
        logger.info(
            "request_complete method=%s path=%s status=%s duration_ms=%.1f request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - started) * 1000,
            request_id,
        )
    return response


def _record_candidate_timing(request: Request, response: Response) -> None:
    timing = request.state.candidate_detail_timing
    spans = timing.measurements(request.state.request_started_at, time.perf_counter())
    duration = spans["app"]
    level = logging.WARNING if duration >= SLOW_CANDIDATE_RESPONSE_SECONDS or response.status_code >= 500 else logging.INFO
    if timing.entered is None and not logger.isEnabledFor(level):
        return
    values = ", ".join(f"{name};dur={seconds * 1000:.3f}" for name, seconds in spans.items())
    if timing.entered is not None:
        response.headers.append("Server-Timing", values)
        response.headers["X-Performance-ID"] = timing.trace_id
    logger.log(
        level,
        "request_complete method=GET path=%s status=%d duration_ms=%.1f performance_id=%s selection_reads=%d timing=%s",
        CANDIDATE_DETAIL_PATH,
        response.status_code,
        duration * 1000,
        timing.trace_id,
        timing.selection_reads,
        values,
    )


# 异常处理
@app.exception_handler(ProductScoutException)
async def product_scout_exception_handler(request: Request, exc: ProductScoutException):
    request_id = getattr(request.state, "request_id", "")
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "message": str(exc.detail),
            "error": {"code": type(exc).__name__, "message": str(exc.detail), "request_id": request_id},
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", "")
    return JSONResponse(
        status_code=422,
        content={
            "success": False,
            "message": "请求参数校验失败",
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "请求参数校验失败",
                "request_id": request_id,
                "details": [{key: issue[key] for key in ("loc", "msg", "type") if key in issue}
                            for issue in exc.errors()],
            },
        },
    )


@app.exception_handler(SelectionDatabaseError)
async def storage_error(request: Request, exc: SelectionDatabaseError):
    return JSONResponse(status_code=503, content={"success": False, "message": "工作区存储暂不可用，请核对数据库绑定和服务就绪状态",
                        "error": {"code": "WORKSPACE_UNAVAILABLE", "request_id": request.state.request_id}})


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", "")
    response = JSONResponse(
        status_code=500,
        content={
            "success": False,
            "message": "服务内部错误，请根据请求 ID 查看日志",
            "error": {
                "code": "INTERNAL_ERROR",
                "message": "服务内部错误",
                "request_id": request_id,
            },
        },
    )
    if getattr(request.state, "candidate_detail_timing", None) is not None:
        _record_candidate_timing(request, response)
    else:
        logger.exception("unhandled_error request_id=%s path=%s", request_id, request.url.path)
    return response


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": settings.APP_VERSION, "app_name": settings.APP_NAME, "workspace": workspace_scope()}


@app.get("/ready")
async def storage_readiness():
    """Check the bound local stores, separately from liveness or commercial approval."""
    from fastapi.concurrency import run_in_threadpool
    from sqlalchemy import text
    from app.core.database import engine
    from app.core.workspace import verify_active_selection

    try:
        async with engine.connect() as conn:
            row = (await conn.execute(text("SELECT scope,binding FROM workspace_scope WHERE id=1"))).one()
        await run_in_threadpool(verify_active_selection, row.scope, row.binding)
    except Exception:
        logger.warning("workspace_readiness_failed")
        return JSONResponse(status_code=503, content={"status": "unavailable", "workspace": workspace_scope()},
                            headers={"Cache-Control": "no-store"})
    return JSONResponse(content={"status": "ok", "workspace": workspace_scope(), "version": settings.APP_VERSION},
                        headers={"Cache-Control": "no-store"})
