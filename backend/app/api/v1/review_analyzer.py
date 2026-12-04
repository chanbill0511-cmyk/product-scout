"""AI 评论分析 API"""
import json
import logging
from typing import Annotated, Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from app.api.v1.auth import require_owner
from app.api.v1.cloud_review_reports import router as research_reports_router
from app.api.v1.opportunity_research import guarded
from app.schemas.common import APIResponse
from app.schemas.opportunity import ASIN, DiscoveryId, RequestIdentity
from app.services.ai_task_service import ai_task_service
from app.services.amazon_research_jobs import amazon_research_jobs
from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs
from app.services.official_review_reports import generate_report, read_report
from app.services.official_review_pdf import render_pdf
from app.services import official_review_insights as deep_insights
from app.services.amazon_market_research_service import digest
from app.services import review_cloud_analysis as cloud_analysis
from app.services.opportunity_review_insights import catalog_feedback, opportunity_feedback, standalone_feedback, summarize_feedback

router = APIRouter()
logger = logging.getLogger(__name__)
router.include_router(research_reports_router)

OpportunityId = Annotated[str, Field(min_length=1, max_length=100)]


def _official_review(owner, asin, opportunity_id, catalog_job_id, job_id):
    if (opportunity_id and catalog_job_id) or (catalog_job_id and not job_id):
        raise HTTPException(422, detail={"code": "INVALID_REVIEW_SCOPE"})
    if opportunity_id:
        return guarded(lambda: opportunity_feedback(amazon_research_jobs, opportunity_id, asin, job_id))
    if catalog_job_id:
        return guarded(lambda: catalog_feedback(opportunity_discovery_jobs, str(owner.id), catalog_job_id, asin, job_id))
    return guarded(lambda: standalone_feedback(opportunity_discovery_jobs, str(owner.id), asin, job_id))


def _authority():
    queue = opportunity_discovery_jobs
    return [queue.client.credential_scope, queue.service.account()]


class OfficialReviewJobRequest(RequestIdentity):
    asin: ASIN


@router.post("/official/jobs", status_code=202)
def submit_official_review(req: OfficialReviewJobRequest, owner=Depends(require_owner)):
    task = guarded(lambda: opportunity_discovery_jobs.submit_asin_review(str(owner.id), req.asin, req.request_id))
    return APIResponse(data=task, source="real")


@router.get("/official")
def official_review(asin: Annotated[str, Query(pattern=r"^[A-Z0-9]{10}$")],
                    owner=Depends(require_owner), opportunity_id: Optional[OpportunityId] = None,
                    catalog_job_id: Optional[DiscoveryId] = None, job_id: Optional[DiscoveryId] = None):
    review = _official_review(owner, asin, opportunity_id, catalog_job_id, job_id)
    report = read_report(opportunity_discovery_jobs.db, str(owner.id), _authority(), review) if review else None
    insights = deep_insights.read_cloud(opportunity_discovery_jobs.db, report, cloud_analysis.deepseek_config()) if report else None
    return APIResponse(data={"review": review, "report": report, "insights": insights}, source="real")


class OfficialSummaryRequest(BaseModel):
    asin: ASIN
    opportunity_id: Optional[OpportunityId] = None
    catalog_job_id: Optional[DiscoveryId] = None
    job_id: Optional[DiscoveryId] = None
    snapshot_id: DiscoveryId


@router.post("/official/report")
async def official_review_report(req: OfficialSummaryRequest, owner=Depends(require_owner), background: bool = False):
    authority = _authority()
    review = _official_review(owner, req.asin.upper(), req.opportunity_id, req.catalog_job_id, req.job_id)
    if not review or review["snapshot_id"] != req.snapshot_id:
        raise HTTPException(409, detail={"code": "REVIEW_EVIDENCE_CHANGED"})
    report = await generate_report(opportunity_discovery_jobs.db, str(owner.id), authority, review, background=background)
    if authority != _authority():
        raise HTTPException(409, detail={"code": "CREDENTIAL_SCOPE_CHANGED"})
    current = _official_review(owner, req.asin.upper(), req.opportunity_id, req.catalog_job_id, req.job_id)
    if not current or current["snapshot_id"] != req.snapshot_id:
        raise HTTPException(409, detail={"code": "REVIEW_EVIDENCE_CHANGED"})
    return APIResponse(data=report, source="derived")


class OfficialInsightRun(OfficialSummaryRequest):
    preview_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_model: str = Field(min_length=1, max_length=128)
    confirmed: bool = Field(strict=True)


def _current_insight_report(req, owner):
    review = _official_review(owner, req.asin.upper(), req.opportunity_id, req.catalog_job_id, req.job_id)
    if not review or review["snapshot_id"] != req.snapshot_id:
        raise HTTPException(409, detail={"code": "REVIEW_EVIDENCE_CHANGED"})
    return read_report(opportunity_discovery_jobs.db, str(owner.id), _authority(), review)


def _insight_preview_id(report, config):
    return digest([deep_insights.cloud_identity(report, config), report["snapshot_id"], config.api_key])


@router.post("/official/insights/preview")
def official_insights_preview(req: OfficialSummaryRequest, owner=Depends(require_owner)):
    report = _current_insight_report(req, owner)
    model = cloud_analysis.deepseek_config()
    payload, _ = deep_insights.cloud_input(report)
    return APIResponse(data={"preview_id": _insight_preview_id(report, model), **payload,
                            "model": model.model, "configured": bool(model.api_key),
                            "enabled": not cloud_analysis.external_calls_disabled()}, source="derived")


@router.post("/official/insights")
async def official_insights(req: OfficialInsightRun, owner=Depends(require_owner)):
    config = _confirmed_cloud_config(req)

    def still_current():
        report = _current_insight_report(req, owner)
        if _insight_preview_id(report, cloud_analysis.deepseek_config()) != req.preview_id:
            raise HTTPException(409, detail={"code": "REVIEW_EVIDENCE_CHANGED"})
        return report

    report = still_current()
    if not deep_insights.cloud_input(report)[0]["signals"]:
        raise HTTPException(422, detail={"code": "REVIEW_SIGNAL_UNAVAILABLE"})
    try:
        data = await deep_insights.generate_cloud(opportunity_discovery_jobs.db, report, config, still_current)
    except deep_insights.OfficialCloudError as exc:
        logger.warning("Official review analysis failed: %s; validation=%s", exc.code, exc.rejections)
        raise HTTPException(exc.status, detail={"code": exc.code, "rejections": exc.rejections}) from None
    return APIResponse(data=data, source="derived")


class OfficialPdfRequest(BaseModel):
    asin: ASIN
    cloud: bool = False
    markdown: str = Field(min_length=1, max_length=160_000)


@router.post("/official/export/pdf", response_class=Response)
def export_official_pdf(req: OfficialPdfRequest, owner=Depends(require_owner)):
    edition = "deepseek" if req.cloud else "official"
    file_name = f"ProductScout-{edition}-review-{req.asin.upper()}.pdf"
    return Response(render_pdf(req.markdown, req.asin.upper()), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{file_name}"',
                             "Cache-Control": "no-store"})


@router.post("/official/summary")
async def official_review_summary(req: OfficialSummaryRequest, owner=Depends(require_owner)):
    review = _official_review(owner, req.asin.upper(), req.opportunity_id, req.catalog_job_id, req.job_id)
    if not review or review["snapshot_id"] != req.snapshot_id:
        raise HTTPException(409, detail={"code": "REVIEW_EVIDENCE_CHANGED"})
    return APIResponse(data=await summarize_feedback(review), source="derived")


@router.get("/official/cloud-analysis")
def official_cloud_options(owner=Depends(require_owner)):
    return APIResponse(data=cloud_analysis.cloud_options(), source="manual")


def _confirmed_cloud_config(req):
    if not req.confirmed:
        raise HTTPException(422, detail={"code": "CLOUD_ANALYSIS_CONFIRMATION_REQUIRED"})
    if cloud_analysis.external_calls_disabled():
        raise HTTPException(503, detail={"code": "CLOUD_ANALYSIS_DISABLED"})
    config = cloud_analysis.deepseek_config()
    if not config.api_key:
        raise HTTPException(503, detail={"code": "DEEPSEEK_NOT_CONFIGURED"})
    if req.expected_model != config.model:
        raise HTTPException(409, detail={"code": "CLOUD_MODEL_CHANGED"})
    return config


@router.post("/official/cloud-analysis")
async def official_cloud_analysis(req: cloud_analysis.CloudAnalysisRequest, owner=Depends(require_owner)):
    config = _confirmed_cloud_config(req)
    try:
        result = await cloud_analysis.build_cloud_validation_plan(req, config)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(502, detail={"code": "CLOUD_ANALYSIS_UNAVAILABLE"}) from exc
    return APIResponse(data=result, source="derived")


@router.post("/samples/preview")
def sample_preview(req: cloud_analysis.ManualSamples, owner=Depends(require_owner)):
    try:
        payload, preview_id = cloud_analysis.prepare_samples(req)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "EMPTY_REVIEW_SAMPLE"}) from exc
    return APIResponse(data={**payload, "preview_id": preview_id}, source="manual")


@router.post("/samples/cloud-analysis")
async def sample_cloud_analysis(req: cloud_analysis.ConfirmedSamples, owner=Depends(require_owner)):
    config = _confirmed_cloud_config(req)
    try:
        payload, preview_id = cloud_analysis.prepare_samples(req)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "EMPTY_REVIEW_SAMPLE"}) from exc
    if preview_id != req.preview_id:
        raise HTTPException(409, detail={"code": "REVIEW_SAMPLE_PREVIEW_CHANGED"})
    try:
        result = await cloud_analysis.analyze_samples(payload, config)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise HTTPException(502, detail={"code": "CLOUD_ANALYSIS_UNAVAILABLE"}) from exc
    return APIResponse(data=result, source="derived")


class ReviewAnalyzeRequest(BaseModel):
    asin: str = Field(default="")
    reviews: list = Field(default_factory=list)  # [{rating, title, content, date}]
    analyze_sentiment: bool = Field(default=True)
    extract_features: bool = Field(default=True)


@router.post("/analyze")
async def analyze_reviews(req: ReviewAnalyzeRequest):
    """AI 评论情感分析 + 特征提取"""
    reviews = req.reviews or _mock_reviews()
    total = len(reviews)

    if total == 0:
        return APIResponse(data={"error": "没有评论数据"})

    # 情感分析
    positive = sum(1 for r in reviews if r.get("rating", 0) >= 4)
    negative = sum(1 for r in reviews if r.get("rating", 0) <= 2)
    neutral = total - positive - negative
    avg_rating = round(sum(r.get("rating", 0) for r in reviews) / total, 1)

    # 提取关键词
    keywords = _extract_keywords(reviews)

    fallback_analysis = _mock_ai_analysis(reviews)
    ai_result = await _analyze_reviews_with_ai(req.asin, reviews, fallback_analysis)
    analysis = ai_result["data"]
    overview = {
        "total_reviews": total,
        "average_rating": avg_rating,
        "sentiment": {
            "positive": positive,
            "positive_pct": round(positive / total * 100, 1),
            "neutral": neutral,
            "negative": negative,
            "negative_pct": round(negative / total * 100, 1),
        },
    }
    opportunity_signals = _build_opportunity_signals(analysis, overview, keywords)

    return APIResponse(data={
        "overview": overview,
        "keywords": keywords,
        "pros": analysis["pros"],
        "cons": analysis["cons"],
        "feature_requests": analysis["feature_requests"],
        "opportunity_signals": opportunity_signals,
        "summary": analysis["summary"],
        "recommendation": analysis["recommendation"],
        "ai_meta": {
            "source": ai_result["source"],
            "model": ai_result["model"],
            "confidence": ai_result["confidence"],
            "generated_at": ai_result["generated_at"],
            "warnings": ai_result["warnings"],
        },
    })


def _build_opportunity_signals(analysis: dict, overview: dict, keywords: list) -> dict:
    """把评论痛点转成选品机会信号，不直接替代市场容量或最终选品结论。"""
    cons = _as_list(analysis.get("cons"))
    feature_requests = _as_list(analysis.get("feature_requests"))
    negative_pct = float((overview.get("sentiment") or {}).get("negative_pct") or 0)
    average_rating = float(overview.get("average_rating") or 0)
    negative_keywords = [k for k in keywords if k.get("sentiment") == "negative"]

    painpoint_score = min(100, round(
        negative_pct * 0.65
        + min(30, len(cons) * 8)
        + min(20, len(negative_keywords) * 5)
        + (12 if average_rating and average_rating < 4.0 else 0),
        1,
    ))
    differentiation_score = min(100, round(
        min(45, len(feature_requests) * 15)
        + painpoint_score * 0.35
        + (10 if average_rating and average_rating < 4.3 else 0),
        1,
    ))

    if negative_pct >= 35 or average_rating < 3.8:
        sentiment_risk = "HIGH"
    elif negative_pct >= 18 or average_rating < 4.2:
        sentiment_risk = "MEDIUM"
    else:
        sentiment_risk = "LOW"

    reason_codes = []
    if painpoint_score >= 65:
        reason_codes.append("STRONG_REVIEW_PAINPOINT")
    elif painpoint_score >= 40:
        reason_codes.append("VISIBLE_REVIEW_PAINPOINT")
    if differentiation_score >= 60:
        reason_codes.append("DIFFERENTIATION_OPPORTUNITY")
    if negative_keywords:
        reason_codes.append("NEGATIVE_KEYWORD_CLUSTER")
    if sentiment_risk == "HIGH":
        reason_codes.append("SENTIMENT_RISK_HIGH")

    next_actions = [
        "把 Top 痛点转成供应商打样要求，逐项确认是否可改",
        "用竞品导入页验证对应痛点词是否出现在多个头部竞品标题/评论中",
    ]
    if sentiment_risk == "HIGH":
        next_actions.append("先确认差评是否来自品类共性缺陷，避免进入高售后产品")
    if differentiation_score >= 60:
        next_actions.append("围绕高频改款点做 Listing 卖点和小预算广告测试")

    return {
        "painpoint_score": painpoint_score,
        "differentiation_score": differentiation_score,
        "sentiment_risk": sentiment_risk,
        "top_painpoints": cons[:5],
        "feature_opportunities": feature_requests[:5],
        "negative_keywords": negative_keywords[:8],
        "reason_codes": reason_codes or ["WEAK_REVIEW_SIGNAL"],
        "next_actions": next_actions,
        "summary": (
            f"评论痛点分 {painpoint_score}/100，差异化机会分 {differentiation_score}/100；"
            f"负面评论占比 {negative_pct:.1f}%，情绪风险 {sentiment_risk}。"
        ),
    }


async def _analyze_reviews_with_ai(asin: str, reviews: list, fallback: dict) -> dict:
    sample = reviews[:30]
    system_prompt = """你是亚马逊选品评论洞察分析师。请只返回 JSON，不要 markdown。
你的任务是从真实评论中提取用户喜欢点、痛点、改款机会和选品建议。
要求：
1. 不要编造评论里没有的事实。
2. pros/cons/feature_requests 每项必须具体、可执行。
3. recommendation 必须说明是否适合作为选品机会，以及供应链或 Listing 侧要验证什么。
4. data_confidence 只能是 高/中/低。"""
    user_prompt = f"""ASIN: {asin or "unknown"}
评论样本 JSON:
{json.dumps(sample, ensure_ascii=False)[:12000]}

返回 JSON schema:
{{
  "pros": ["优点1", "优点2", "优点3"],
  "cons": ["痛点1", "痛点2", "痛点3"],
  "feature_requests": ["改款机会1", "改款机会2", "改款机会3"],
  "summary": "一段中文总结",
  "recommendation": "一段中文建议",
  "data_confidence": "高/中/低"
}}"""
    result = await ai_task_service.run_json_task(
        task_type="review_analysis",
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        fallback_data={**fallback, "data_confidence": "低"},
        required_keys=["pros", "cons", "feature_requests", "summary", "recommendation"],
    )
    data = result.get("data") or fallback
    normalized = {
        "pros": _as_list(data.get("pros")) or fallback["pros"],
        "cons": _as_list(data.get("cons")) or fallback["cons"],
        "feature_requests": _as_list(data.get("feature_requests")) or fallback["feature_requests"],
        "summary": str(data.get("summary") or fallback["summary"]),
        "recommendation": str(data.get("recommendation") or fallback["recommendation"]),
    }
    return {**result, "data": normalized}


def _as_list(value) -> list:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _mock_reviews():
    return [
        {"rating": 5, "title": "Great product", "content": "Excellent quality and fast shipping. Perfect for daily use.", "date": "2024-06-01"},
        {"rating": 4, "title": "Good value", "content": "Works well for the price. Could be more durable though.", "date": "2024-05-28"},
        {"rating": 5, "title": "Love it!", "content": "Best purchase I've made this year. Highly recommend!", "date": "2024-05-25"},
        {"rating": 3, "title": "Okay", "content": "Average product. Nothing special but gets the job done.", "date": "2024-05-20"},
        {"rating": 2, "title": "Disappointed", "content": "Color doesn't match the picture. Material feels cheap.", "date": "2024-05-15"},
        {"rating": 5, "title": "Perfect gift", "content": "Bought as a gift and they loved it. Great packaging too.", "date": "2024-05-12"},
        {"rating": 4, "title": "Solid product", "content": "Good build quality. Minor issues with instructions.", "date": "2024-05-10"},
        {"rating": 1, "title": "Broke after a week", "content": "Stopped working after 7 days. Very disappointed.", "date": "2024-05-05"},
        {"rating": 5, "title": "Amazing quality", "content": "Surpassed expectations. The material is premium.", "date": "2024-05-01"},
        {"rating": 4, "title": "Nice", "content": "Good product overall. Would buy again.", "date": "2024-04-28"},
    ]


def _extract_keywords(reviews):
    mock_keywords = [
        {"keyword": "quality", "count": 5, "sentiment": "positive"},
        {"keyword": "price", "count": 4, "sentiment": "positive"},
        {"keyword": "durable", "count": 3, "sentiment": "neutral"},
        {"keyword": "packaging", "count": 3, "sentiment": "positive"},
        {"keyword": "color", "count": 2, "sentiment": "negative"},
        {"keyword": "material", "count": 3, "sentiment": "neutral"},
        {"keyword": "instructions", "count": 2, "sentiment": "negative"},
        {"keyword": "shipping", "count": 3, "sentiment": "positive"},
        {"keyword": "size", "count": 2, "sentiment": "neutral"},
        {"keyword": "value", "count": 3, "sentiment": "positive"},
    ]
    return mock_keywords


def _mock_ai_analysis(reviews):
    return {
        "pros": [
            "产品质量普遍获得好评，多数用户认为物超所值",
            "包装和物流体验良好",
            "适合送礼，外观设计受欢迎",
        ],
        "cons": [
            "部分用户反馈颜色与图片存在色差",
            "说明书不够清晰，新手使用有困难",
            "个别产品存在耐用性问题",
        ],
        "feature_requests": [
            "增加更多颜色选择",
            "改进说明书的清晰度和多语言支持",
            "提升产品材质耐用性",
        ],
        "summary": "该产品整体好评率较高（80%），用户主要关注产品质量和性价比。主要投诉集中在色差和耐用性方面，属于可优化的问题。建议改进产品说明和材质，同时增加颜色选项以满足不同用户需求。",
        "recommendation": "**推荐选品**，但需注意：\n1. 确保供应商提供准确的色卡\n2. 要求供应商提供材质耐用性测试报告\n3. 优化说明书（多语言、图文并茂）\n4. 考虑差异化颜色策略",
    }
