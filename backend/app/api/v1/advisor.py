"""DeepSeek 选品顾问接口。"""
import json
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from app.api.v1.settings import KeyUpdateRequest, update_key
from app.integrations.ai_provider import DeepSeekModelName, deepseek_config, deepseek_model_override
from app.schemas.advisor import ChatRequest, AnalyzeRequest
from app.services.advisor_service import AdvisorService
from app.schemas.common import APIResponse

router = APIRouter()
advisor = AdvisorService()


class ModelSwitchRequest(BaseModel):
    model: DeepSeekModelName = Field(..., description="DeepSeek 模型名称")
    api_key: str = Field(default="", description="DeepSeek API Key，不填则沿用已有配置")


@router.get("/models")
async def list_models():
    """获取可用模型列表"""
    return APIResponse(data=AdvisorService.get_available_models())


@router.post("/models/switch")
async def switch_model(req: ModelSwitchRequest):
    """切换 AI 模型"""
    model = deepseek_model_override({"model": req.model})
    if model not in advisor.get_available_models()["models"]:
        raise HTTPException(422, detail={"code": "UNAVAILABLE_DEEPSEEK_MODEL", "message": "请选择预设模型或在设置中填写自定义模型名"})
    await update_key(KeyUpdateRequest(provider="deepseek", model=model, api_key=req.api_key))
    return APIResponse(data={"current_model": model}, message=f"已切换到 {model}")


@router.get("/models/current")
async def current_model():
    """获取当前模型"""
    return APIResponse(data={"model": deepseek_config().model})


@router.post("/chat")
async def chat(req: ChatRequest):
    """AI 对话"""
    messages = [{"role": "user", "content": req.message}]
    reply = await advisor.provider.chat(messages)
    return APIResponse(data={"reply": reply, "conversation_id": req.conversation_id or "new"})


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    """AI 流式对话 (SSE)"""
    messages = [{"role": "user", "content": req.message}]

    async def event_stream():
        async for chunk in advisor.stream_chat(messages):
            yield f"data: {json.dumps({'type': 'text', 'content': chunk})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/analyze")
async def analyze_product(req: AnalyzeRequest):
    """AI 产品分析"""
    product_data = {
        "title": req.title or "Unknown", "asin": req.asin, "category": req.category,
        "price": req.price, "rating": req.rating, "review_count": req.review_count,
        "bsr_rank": req.bsr_rank,
    }
    result = await advisor.analyze_product(product_data)
    return APIResponse(data={"analysis": result})


@router.post("/analyze/stream")
async def analyze_product_stream(req: AnalyzeRequest):
    """AI 产品分析 (流式)"""
    product_data = {
        "title": req.title or "Unknown", "asin": req.asin, "category": req.category,
        "price": req.price, "rating": req.rating, "review_count": req.review_count,
        "bsr_rank": req.bsr_rank,
    }

    async def event_stream():
        async for chunk in advisor.stream_analyze(product_data):
            yield f"data: {json.dumps({'type': 'text', 'content': chunk})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
