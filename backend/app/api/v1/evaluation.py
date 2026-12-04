"""选品评估 API — 关键词级一站式评估

POST /evaluation/run 是选品决策引擎的核心入口。
输入关键词 + 竞品列表 + 成本数据 + 风险数据，输出完整决策报告。
"""
import logging
from fastapi import APIRouter
from pydantic import BaseModel, Field
from typing import List, Optional

from app.schemas.common import APIResponse
from app.services.competition_service import CompetitorInput
from app.services.evaluation_engine import EvaluationEngine

logger = logging.getLogger("productscout.evaluation")
router = APIRouter(tags=["evaluation"])

eval_engine = EvaluationEngine()


# ============================================================================
# 请求模型
# ============================================================================

class CompetitorItem(BaseModel):
    """竞品数据"""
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


class CostInput(BaseModel):
    """成本数据"""
    selling_price: float = Field(..., gt=0, description="售价 USD")
    product_cost: float = Field(..., gt=0, description="采购成本 USD")
    shipping_cost: float = Field(default=3.0, description="头程运费 USD")
    category: str = Field(default="general", description="亚马逊品类")
    ad_ratio: float = Field(default=0.10, ge=0, le=1, description="广告费占比")
    return_rate: float = Field(default=0.03, ge=0, le=1, description="退货率")


class RiskInput(BaseModel):
    """风险数据"""
    patent_count: Optional[int] = Field(default=None, description="相关专利数量")
    mandatory_cert_count: Optional[int] = Field(default=None, description="强制认证数")
    first_batch_cost: Optional[float] = Field(default=None, description="首批资金 USD")


class EvaluateRequest(BaseModel):
    """完整评估请求"""
    keyword: str = Field(..., description="搜索关键词")
    competitors: List[CompetitorItem] = Field(default_factory=list, description="竞品列表")
    cost: CostInput = Field(..., description="成本数据")
    risk: RiskInput = Field(default_factory=RiskInput, description="风险数据")
    with_ai_insights: bool = Field(default=False, description="是否生成 AI 洞察")


# ============================================================================
# 端点
# ============================================================================

@router.post("/run")
async def run_evaluation(req: EvaluateRequest):
    """运行完整选品评估

    输入关键词 + 真实竞品列表 + 成本 + 风险，输出：
    - 风险门控（风险太大直接阻断）
    - 机会评分 + 执行力评分 + 置信度
    - 竞品分析（HHI / 低评论首页比 / Amazon 自营占比等）
    - 利润分析 + 敏感性分析
    - 决策建议 + 下一步行动清单
    """
    competitors = [
        CompetitorInput(
            asin=c.asin, title=c.title, brand=c.brand,
            price=c.price, rating=c.rating, review_count=c.review_count,
            bsr_rank=c.bsr_rank, is_amazon_brand=c.is_amazon_brand,
            is_fba=c.is_fba, seller_name=c.seller_name, seller_type=c.seller_type,
        )
        for c in req.competitors
    ]

    result = eval_engine.evaluate(
        keyword=req.keyword,
        competitors=competitors,
        cost={
            "selling_price": req.cost.selling_price,
            "product_cost": req.cost.product_cost,
            "shipping_cost": req.cost.shipping_cost,
            "category": req.cost.category,
            "ad_ratio": req.cost.ad_ratio,
            "return_rate": req.cost.return_rate,
        },
        risk={
            "patent_count": req.risk.patent_count,
            "mandatory_cert_count": req.risk.mandatory_cert_count,
            "first_batch_cost": req.risk.first_batch_cost,
        },
        with_ai_insights=req.with_ai_insights,
    )

    return APIResponse(data={
        "keyword": req.keyword,
        "risk_gate": result.risk_gate,
        "risk_gate_reason": result.risk_gate_reason,
        "opportunity_score": result.opportunity_score,
        "execution_score": result.execution_score,
        "composite_score": result.composite_score,
        "overall_confidence": result.overall_confidence,
        "grade": result.grade,
        "decision": result.decision,
        "recommendation": result.recommendation,
        # v4 决策理由
        "entry_reasons": result.entry_reasons,
        "veto_reasons": result.veto_reasons,
        "must_fill_data": result.must_fill_data,
        "next_verification_actions": result.next_verification_actions,
        # 分析明细
        "competition": result.competition,
        "profit": result.profit,
        "sensitivity": result.sensitivity,
        "evidence": result.evidence,
        "missing_fields": result.missing_fields,
        "next_actions": result.next_actions,  # 兼容旧字段
        "final_opportunity": result.final_opportunity,
    })


@router.post("/quick-evaluate")
async def quick_evaluate(req: EvaluateRequest):
    """快速评估 — 无竞品数据的简化版

    仅需成本 + 风险数据，跳过竞品分析。
    适用于快速筛选阶段的初步判断。
    """
    result = eval_engine.evaluate(
        keyword=req.keyword,
        competitors=[],  # 无竞品数据
        cost={
            "selling_price": req.cost.selling_price,
            "product_cost": req.cost.product_cost,
            "shipping_cost": req.cost.shipping_cost,
            "category": req.cost.category,
            "ad_ratio": req.cost.ad_ratio,
            "return_rate": req.cost.return_rate,
        },
        risk={
            "patent_count": req.risk.patent_count,
            "mandatory_cert_count": req.risk.mandatory_cert_count,
            "first_batch_cost": req.risk.first_batch_cost,
        },
    )

    return APIResponse(data={
        "keyword": req.keyword,
        "risk_gate": result.risk_gate,
        "opportunity_score": result.opportunity_score,
        "execution_score": result.execution_score,
        "overall_confidence": result.overall_confidence,
        "decision": result.decision,
        # v4 决策理由
        "entry_reasons": result.entry_reasons,
        "veto_reasons": result.veto_reasons,
        "must_fill_data": result.must_fill_data,
        "next_verification_actions": result.next_verification_actions,
        "profit": result.profit,
        "sensitivity": result.sensitivity,
        "missing_fields": result.missing_fields,
        "next_actions": result.next_actions,
        "final_opportunity": result.final_opportunity,
    })