from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.config import settings
from app.core.exceptions import ProductScoutException
from app.core.database import init_db
from app.core.scheduler import start_monitor, stop_monitor
from app.api.v1.router import router as v1_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时：自动创建数据库表
    await init_db()
    # 启动后台趋势监控（每 30 分钟扫描）
    start_monitor(interval_minutes=30)
    yield
    # 关闭时停止监控
    stop_monitor()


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
)

# 路由
app.include_router(v1_router, prefix="/api/v1")


# 异常处理
@app.exception_handler(ProductScoutException)
async def product_scout_exception_handler(request: Request, exc: ProductScoutException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "error": exc.detail},
    )


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": settings.APP_VERSION, "app_name": settings.APP_NAME}