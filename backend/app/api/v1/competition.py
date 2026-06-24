"""竞争分析接口 v3 — 支持真实竞品列表输入"""
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from typing import List, Optional
from app.services.competition_service import CompetitionService, CompetitorInput, CompetitionReport
from app.schemas.common import APIResponse

router = APIRouter()
competition_service = CompetitionService()


# ============================================================================
# 请求模型
# ============================================================================

class CompetitorItem(BaseModel):
    """单个竞品数据"""
    asin: str = ""
    title: str = ""
    brand: str = ""
    price: float = 0.0
    rating: float = 0.0
    review_count: int = 0
    bsr_rank: Optional[int] = None
    is_amazon_brand: bool = False
    is_fba: bool = True
    seller_name: str = ""
    seller_type: str = ""


class AnalyzeCompetitorsRequest(BaseModel):
    """真实竞品分析请求"""
    keyword: str = Field(..., description="搜索关键词")
    competitors: List[CompetitorItem] = Field(..., min_length=1, description="竞品列表")
    top_n: int = Field(default=10, ge=3, le=30, description="取前 N 个分析")
    with_ai_insights: bool = Field(default=False, description="是否生成 AI 洞察")


# ============================================================================
# 响应格式化
# ============================================================================

def _format_report(report: CompetitionReport, ai_insights: str = "") -> dict:
    """格式化 CompetitionReport 为 API 响应"""
    return {
        "total_competitors": report.total_competitors,
        "avg_price": report.avg_price,
        "price_range": list(report.price_range),
        "price_distribution": report.price_distribution,
        "avg_rating": report.avg_rating,
        "rating_distribution": report.rating_distribution,
        "review_distribution": report.review_distribution,
        # --- v3 真实指标 ---
        "brand_hhi": report.brand_hhi,
        "top10_review_share": report.top10_review_share,
        "amazon_brand_share": report.amazon_brand_share,
        "low_review_ratio": report.low_review_ratio,
        "price_dispersion": report.price_dispersion,
        "rating_gap": report.rating_gap,
        # --- 兼容旧字段 ---
        "brand_concentration": report.brand_concentration,
        "amazon_brand_count": report.amazon_brand_count,
        "market_dominance": report.market_dominance,
        "entry_barrier": report.entry_barrier,
        "opportunity_score": report.opportunity_score,
        "confidence": report.confidence,
        "data_source": report.data_source,
        "entry_opportunity": report.entry_opportunity,
        # --- AI 洞察 ---
        "ai_insights": ai_insights or report.ai_insights,
        # --- 标签 ---
        "market_dominance_label": {
            "FRAGMENTED": "分散市场", "MODERATE": "适度竞争",
            "CONCENTRATED": "集中市场", "DOMINATED": "寡头垄断",
        }.get(report.market_dominance, ""),
        "entry_barrier_label": {
            "LOW": "低", "MEDIUM": "中", "HIGH": "高",
        }.get(report.entry_barrier, ""),
        "entry_opportunity_label": {
            "优": "新卖家有切入机会",
            "良": "存在差异化空间",
            "差": "竞争激烈，切入难度大",
        }.get(report.entry_opportunity, ""),
    }


# ============================================================================
# 端点
# ============================================================================

@router.post("/analyze-competitors")
async def analyze_competitors(req: AnalyzeCompetitorsRequest):
    """基于真实竞品列表分析竞争结构（推荐）

    输入 SERP Top N 竞品数据（ASIN/品牌/价格/评分/评论数/BSR），
    输出 HHI、低评论首页比、Amazon 自营占比、价格离散度、评分缺口等真实指标。
    置信度 ≥ 0.85。
    """
    comps = [
        CompetitorInput(
            asin=c.asin,
            title=c.title,
            brand=c.brand,
            price=c.price,
            rating=c.rating,
            review_count=c.review_count,
            bsr_rank=c.bsr_rank,
            is_amazon_brand=c.is_amazon_brand,
            is_fba=c.is_fba,
            seller_name=c.seller_name,
            seller_type=c.seller_type,
        )
        for c in req.competitors
    ]

    report = competition_service.analyze_competitors(req.keyword, comps, req.top_n)

    # 可选 AI 洞察
    ai_insights = ""
    if req.with_ai_insights and report.confidence >= 0.7:
        ai_insights = await competition_service.generate_ai_insights(report, req.keyword)

    return APIResponse(data=_format_report(report, ai_insights))


@router.get("/analyze")
async def analyze_competition(
    category: str = Query(..., description="产品类别"),
    target_price: float = Query(0, description="目标售价"),
    keyword: str = Query(None, description="搜索关键词（优先于 category）"),
):
    """分析竞争状况 — 优先基于关键词 AI 估算，降级为品类 mock

    注意：AI 估算置信度 ≤ 0.5，建议使用 POST /analyze-competitors 传入真实竞品数据。
    """
    if keyword:
        report = await competition_service.analyze_by_keyword(keyword)
    else:
        report = competition_service.analyze(category, target_price)

    return APIResponse(data=_format_report(report))