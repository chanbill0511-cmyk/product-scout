"""竞争分析接口 v3 — 支持真实竞品列表输入 + CSV 导入"""
import csv
import io
import logging
import math
from fastapi import APIRouter, Query, UploadFile, File, Form, HTTPException
from pydantic import BaseModel, Field
from typing import Annotated, List, Optional
from app.core.cache import cache
from app.services.competition_service import CompetitionService, CompetitorInput, CompetitionReport
from app.services.competitor_evidence_store import load_competitor_evidence, save_competitor_evidence
from app.services.competition_insight_service import (
    build_competition_insights,
    build_market_capacity_card,
    build_reverse_keywords,
)
from app.schemas.common import APIResponse

logger = logging.getLogger("productscout.competition")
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


class ManualPasteRequest(BaseModel):
    """手动粘贴竞品数据请求"""
    platform: str = Field(default="amazon", pattern=r"^[A-Za-z0-9_-]{1,30}$")
    marketplace: str = Field(default="", pattern=r"^[A-Za-z0-9_-]{0,20}$")
    keyword: str = Field(..., description="搜索关键词")
    competitors: List[CompetitorItem] = Field(..., min_length=1, description="竞品列表（JSON 数组）")
    top_n: int = Field(default=10, ge=3, le=30)
    with_ai_insights: bool = Field(default=False)
    # 可选：触发完整评估
    run_evaluation: bool = Field(default=False, description="是否同时触发完整评估")
    selling_price: Optional[float] = Field(default=None, description="售价（评估模式需要）")
    product_cost: Optional[float] = Field(default=None, description="采购成本（评估模式需要）")
    shipping_cost: float = Field(default=3.0)
    category: str = Field(default="general")
    ad_ratio: float = Field(default=0.10)
    return_rate: float = Field(default=0.03)
    patent_count: Optional[int] = Field(default=None)
    mandatory_cert_count: Optional[int] = Field(default=None)
    first_batch_cost: Optional[float] = Field(default=None)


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
        "avg_reviews": report.avg_reviews,
        "rating_distribution": report.rating_distribution,
        "review_distribution": report.review_distribution,
        # --- v3 真实指标 ---
        "brand_hhi": report.brand_hhi,
        "top3_review_share": report.top3_review_share,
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
    evidence = await save_competitor_evidence(
        keyword=req.keyword,
        report=report,
        competitors=comps,
        source="competition.analyze_competitors",
        top_n=req.top_n,
    )
    await _invalidate_niche_score_cache(req.keyword)

    # 可选 AI 洞察
    ai_insights = ""
    if req.with_ai_insights and report.confidence >= 0.7:
        ai_insights = await competition_service.generate_ai_insights(report, req.keyword)

    return APIResponse(data={
        **_format_report(report, ai_insights),
        "reverse_keywords": build_reverse_keywords(evidence, req.keyword),
        "market_capacity": build_market_capacity_card(evidence, req.keyword),
    })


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


# ============================================================================
# CSV 导入 / 手动粘贴 竞品数据
# ============================================================================

# CSV 列映射：支持多种列名变体
CSV_COLUMN_MAP = {
    "asin": ["asin", "ASIN", "Asin"],
    "title": ["title", "Title", "标题", "产品名称", "商品名称"],
    "brand": ["brand", "Brand", "品牌"],
    "price": ["price", "Price", "价格", "售价", "USD"],
    "review_count": ["review_count", "review", "reviews", "评论数", "评论", "Review Count"],
    "rating": ["rating", "Rating", "评分", "星级"],
    "is_amazon_brand": ["is_amazon_brand", "is_amazon", "amazon_brand", "Amazon 自营", "Amazon自营", "自营"],
    "seller_count": ["seller_count", "sellers", "卖家数", "卖家数量"],
    "bsr_rank": ["bsr_rank", "bsr", "BSR", "BSR排名", "Best Sellers Rank"],
    "seller_name": ["seller_name", "seller", "卖家", "卖家名称"],
    "seller_type": ["seller_type", "type", "卖家类型"],
    # v5.2 P3: 类目反哺
    "category_path": ["category_path", "category", "类目路径", "类目", "分类路径", "Browse Path"],
    "browse_node": ["browse_node", "browse node", "Browse Node", "分类节点"],
    "subcategory": ["subcategory", "sub_category", "sub category", "子类目", "子分类"],
}

TRAFFIC_KEYWORD_COLUMN_MAP = {
    "keyword": ["keyword", "Keyword", "关键词", "搜索词", "流量词", "search_term", "Search Term"],
    "asin": ["asin", "ASIN", "Asin", "竞品ASIN", "source_asin"],
    "search_volume": ["search_volume", "Search Volume", "月搜索量", "搜索量", "搜索热度", "volume"],
    "search_frequency_rank": ["search_frequency_rank", "SFR", "ABA Rank", "ABA排名", "搜索频率排名", "Search Frequency Rank"],
    "click_share": ["click_share", "Click Share", "点击份额", "点击占比"],
    "conversion_share": ["conversion_share", "Conversion Share", "转化份额", "转化占比", "购买份额"],
    "organic_rank": ["organic_rank", "Organic Rank", "自然排名", "自然位"],
    "sponsored_rank": ["sponsored_rank", "Sponsored Rank", "广告排名", "广告位"],
    "ranked_asin_count": ["ranked_asin_count", "ASIN Count", "排名ASIN数", "竞品覆盖数"],
    "source": ["source", "Source", "数据源", "工具来源"],
}


def _parse_csv_to_competitors(content: str) -> tuple[List[CompetitorInput], List[str]]:
    """解析 CSV 内容为竞品列表

    Returns:
        (competitors, warnings): 竞品列表和解析警告
    """
    competitors = []
    warnings = []

    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        return [], ["CSV 文件为空或无表头"]

    # 构建列名映射
    col_map = {}
    for csv_col in reader.fieldnames:
        csv_col_stripped = csv_col.strip()
        for target, aliases in CSV_COLUMN_MAP.items():
            if csv_col_stripped in aliases:
                col_map[target] = csv_col
                break

    # 检查必要列
    required = ["asin", "title", "brand", "price", "review_count", "rating"]
    missing_cols = [r for r in required if r not in col_map]
    if missing_cols:
        available = list(col_map.keys())
        return [], [f"CSV 缺少必要列: {missing_cols}。已识别列: {available}。请确保列名包含: asin, title, brand, price, review_count, rating"]

    # 解析行
    for i, row in enumerate(reader, start=2):  # 从第 2 行开始（第 1 行是表头）
        try:
            asin = row.get(col_map["asin"], "").strip()
            title = row.get(col_map["title"], "").strip()
            brand = row.get(col_map["brand"], "").strip()

            price_str = str(row.get(col_map["price"]) or "").strip().replace("$", "").replace(",", "")
            review_str = str(row.get(col_map["review_count"]) or "").strip().replace(",", "")
            rating_str = str(row.get(col_map["rating"]) or "").strip()
            missing = [field for field, value in (
                ("price", price_str), ("review_count", review_str), ("rating", rating_str),
            ) if not value]
            if missing:
                warnings.append(f"第 {i} 行 ({asin}): 缺少 {', '.join(missing)}，已跳过")
                continue
            price = float(price_str)
            review_count = int(review_str)
            rating = float(rating_str)
            errors = _invalid_competitor_metrics(price, rating, review_count)
            if errors:
                warnings.append(f"第 {i} 行 ({asin}): {', '.join(errors)} 无效，已跳过")
                continue

            # 可选字段
            is_amazon = False
            if "is_amazon_brand" in col_map:
                amz_val = row.get(col_map["is_amazon_brand"], "").strip().lower()
                is_amazon = amz_val in ("true", "1", "yes", "是", "y", "amazon")

            seller_count = None
            if "seller_count" in col_map:
                sc_str = row.get(col_map["seller_count"], "").strip().replace(",", "")
                if sc_str:
                    seller_count = int(sc_str)

            bsr_rank = None
            if "bsr_rank" in col_map:
                bsr_str = row.get(col_map["bsr_rank"], "").strip().replace(",", "")
                if bsr_str:
                    bsr_rank = int(bsr_str)

            seller_name = ""
            if "seller_name" in col_map:
                seller_name = row.get(col_map["seller_name"], "").strip()

            seller_type = ""
            if "seller_type" in col_map:
                seller_type = row.get(col_map["seller_type"], "").strip()

            # v5.2 P3: 类目反哺字段
            category_path = ""
            if "category_path" in col_map:
                category_path = row.get(col_map["category_path"], "").strip()

            browse_node = ""
            if "browse_node" in col_map:
                browse_node = row.get(col_map["browse_node"], "").strip()

            subcategory = ""
            if "subcategory" in col_map:
                subcategory = row.get(col_map["subcategory"], "").strip()

            if not asin:
                warnings.append(f"第 {i} 行: ASIN 为空，已跳过")
                continue

            competitors.append(CompetitorInput(
                asin=asin,
                title=title,
                brand=brand,
                price=price,
                rating=rating,
                review_count=review_count,
                bsr_rank=bsr_rank,
                is_amazon_brand=is_amazon,
                seller_name=seller_name,
                seller_type=seller_type,
                seller_count=seller_count,
                # v5.2 P3
                category_path=category_path,
                browse_node=browse_node,
                subcategory=subcategory,
            ))
        except (ValueError, KeyError) as e:
            warnings.append(f"第 {i} 行: 解析失败 - {str(e)}")

    return competitors, warnings


def _invalid_competitor_metrics(price: float, rating: float, review_count: int) -> list[str]:
    invalid = []
    if not math.isfinite(price) or price <= 0:
        invalid.append("price")
    if not math.isfinite(rating) or not 1 <= rating <= 5:
        invalid.append("rating")
    if review_count < 0:
        invalid.append("review_count")
    return invalid


def _parse_csv_to_traffic_keywords(content: str) -> tuple[list[dict], list[str]]:
    """解析真实流量词 CSV。

    只有识别到 keyword 且至少一个真实流量指标时才返回记录，避免把普通标题词
    冒充为 SellerSprite/ABA/广告流量词。
    """
    warnings = []
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        return [], ["CSV 文件为空或无表头"]

    col_map = {}
    for csv_col in reader.fieldnames:
        stripped = csv_col.strip()
        for target, aliases in TRAFFIC_KEYWORD_COLUMN_MAP.items():
            if stripped in aliases:
                col_map[target] = csv_col
                break

    if "keyword" not in col_map:
        return [], []

    metric_cols = {
        "search_volume", "search_frequency_rank", "click_share",
        "conversion_share", "organic_rank", "sponsored_rank", "ranked_asin_count",
    }
    if not (metric_cols & set(col_map.keys())):
        return [], []

    items: list[dict] = []
    seen = set()
    for i, row in enumerate(reader, start=2):
        kw = _clean_keyword(row.get(col_map["keyword"], ""))
        if not kw:
            continue
        item = {
            "keyword": kw,
            "asin": row.get(col_map.get("asin", ""), "").strip() if "asin" in col_map else "",
            "search_volume": _safe_int_cell(row, col_map, "search_volume"),
            "search_frequency_rank": _safe_int_cell(row, col_map, "search_frequency_rank"),
            "click_share": _safe_share_cell(row, col_map, "click_share"),
            "conversion_share": _safe_share_cell(row, col_map, "conversion_share"),
            "organic_rank": _safe_int_cell(row, col_map, "organic_rank"),
            "sponsored_rank": _safe_int_cell(row, col_map, "sponsored_rank"),
            "ranked_asin_count": _safe_int_cell(row, col_map, "ranked_asin_count"),
            "source": row.get(col_map.get("source", ""), "").strip() if "source" in col_map else "csv_import",
            "row_number": i,
        }
        if not _has_traffic_metric(item):
            warnings.append(f"第 {i} 行 ({kw}): 缺少真实流量指标，已跳过")
            continue
        key = (item["keyword"], item.get("asin") or "")
        if key in seen:
            continue
        seen.add(key)
        items.append(item)

    items.sort(key=lambda x: _traffic_sort_key(x), reverse=True)
    return items[:500], warnings


def _competitor_items_to_inputs(items: list) -> List[CompetitorInput]:
    """将 CompetitorItem (Pydantic) 列表转为 CompetitorInput 列表"""
    return [
        CompetitorInput(
            asin=c.asin, title=c.title, brand=c.brand,
            price=c.price, rating=c.rating, review_count=c.review_count,
            bsr_rank=c.bsr_rank, is_amazon_brand=c.is_amazon_brand,
            is_fba=c.is_fba, seller_name=c.seller_name, seller_type=c.seller_type,
        )
        for c in items
    ]


def _clean_keyword(value) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _safe_int_cell(row: dict, col_map: dict, key: str):
    if key not in col_map:
        return None
    raw = str(row.get(col_map[key], "")).strip().replace(",", "")
    if not raw:
        return None
    try:
        value = int(float(raw))
        return value if value >= 0 else None
    except (TypeError, ValueError):
        return None


def _safe_share_cell(row: dict, col_map: dict, key: str):
    if key not in col_map:
        return None
    raw = str(row.get(col_map[key], "")).strip().replace(",", "")
    if not raw:
        return None
    try:
        if raw.endswith("%"):
            value = float(raw[:-1]) / 100
        else:
            value = float(raw)
            if value > 1:
                value = value / 100
        return max(0, min(1, value))
    except (TypeError, ValueError):
        return None


def _has_traffic_metric(item: dict) -> bool:
    return any(item.get(key) is not None for key in (
        "search_volume", "search_frequency_rank", "click_share",
        "conversion_share", "organic_rank", "sponsored_rank", "ranked_asin_count",
    ))


def _traffic_sort_key(item: dict) -> tuple:
    volume = item.get("search_volume") or 0
    click = item.get("click_share") or 0
    conversion = item.get("conversion_share") or 0
    sfr = item.get("search_frequency_rank")
    rank_score = 1000000 - sfr if sfr else 0
    return (volume, click + conversion, rank_score)


def _run_evaluation_if_requested(
    keyword: str, competitors: List[CompetitorInput], req: ManualPasteRequest
) -> Optional[dict]:
    """如果请求了完整评估，运行评估管道"""
    if not req.run_evaluation:
        return None
    if req.selling_price is None or req.product_cost is None:
        return {"error": "评估模式需要提供 selling_price 和 product_cost"}

    try:
        from app.services.evaluation_engine import EvaluationEngine
        engine = EvaluationEngine()
        result = engine.evaluate(
            keyword=keyword,
            competitors=competitors,
            cost={
                "selling_price": req.selling_price,
                "product_cost": req.product_cost,
                "shipping_cost": req.shipping_cost,
                "category": req.category,
                "ad_ratio": req.ad_ratio,
                "return_rate": req.return_rate,
            },
            risk={
                "patent_count": req.patent_count,
                "mandatory_cert_count": req.mandatory_cert_count,
                "first_batch_cost": req.first_batch_cost,
            },
        )
        return {
            "risk_gate": result.risk_gate,
            "risk_gate_reason": result.risk_gate_reason,
            "opportunity_score": result.opportunity_score,
            "execution_score": result.execution_score,
            "composite_score": result.composite_score,
            "overall_confidence": result.overall_confidence,
            "grade": result.grade,
            "decision": result.decision,
            "entry_reasons": result.entry_reasons,
            "veto_reasons": result.veto_reasons,
            "must_fill_data": result.must_fill_data,
            "next_verification_actions": result.next_verification_actions,
            "profit": result.profit,
            "sensitivity": result.sensitivity,
            "evidence": result.evidence,
            "missing_fields": result.missing_fields,
        }
    except Exception as e:
        logger.exception("评估管道执行失败")
        return {"error": str(e)}


# --------------------------------------------------------------------------
# 端点：CSV 文件上传
# --------------------------------------------------------------------------

@router.post("/import/csv")
async def import_csv(
    keyword: str = Form(..., description="搜索关键词"),
    file: UploadFile = File(..., description="CSV 文件"),
    top_n: int = Form(default=10, ge=3, le=30),
    with_ai_insights: bool = Form(default=False),
    platform: Annotated[str, Form(pattern=r"^[A-Za-z0-9_-]{1,30}$")] = "amazon",
    marketplace: Annotated[str, Form(pattern=r"^[A-Za-z0-9_-]{0,20}$")] = "",
):
    """上传 CSV 文件导入竞品数据

    支持多种列名变体（中英文均可）。必要列：asin, title, brand, price, review_count, rating。
    可选列：is_amazon_brand, seller_count, bsr_rank, seller_name, seller_type。

    CSV 示例：
    ```
    asin,title,brand,price,review_count,rating,is_amazon_brand
    B0EXAMPLE1,Product Title,Brand A,29.99,1500,4.5,false
    B0EXAMPLE2,Another Product,Brand B,39.99,800,4.2,true
    ```
    """
    try:
        content = await file.read()
        content_str = content.decode("utf-8-sig")  # 处理 BOM
    except UnicodeDecodeError:
        try:
            content_str = content.decode("gbk")
        except Exception:
            return APIResponse(code=400, message="无法解析文件编码，请使用 UTF-8 或 GBK 编码")

    competitors, warnings = _parse_csv_to_competitors(content_str)
    traffic_keywords, traffic_warnings = _parse_csv_to_traffic_keywords(content_str)
    warnings.extend(traffic_warnings)
    if traffic_keywords and not competitors:
        warnings = [w for w in warnings if "CSV 缺少必要列" not in w]

    if not competitors and not traffic_keywords:
        return APIResponse(
            code=400,
            message=f"CSV 解析失败: {'; '.join(warnings)}",
            data={"warnings": warnings, "count": 0},
        )

    report = competition_service.analyze_competitors(keyword, competitors, top_n)
    evidence = await save_competitor_evidence(
        keyword=keyword,
        report=report,
        competitors=competitors,
        traffic_keywords=traffic_keywords,
        warnings=warnings,
        source="competition.csv_import",
        platform=platform,
        marketplace=marketplace,
        top_n=top_n,
    )
    await _invalidate_niche_score_cache(keyword)

    ai_insights = ""
    if with_ai_insights and report.confidence >= 0.7:
        ai_insights = await competition_service.generate_ai_insights(report, keyword)

    return APIResponse(data={
        **_format_report(report, ai_insights),
        "reverse_keywords": build_reverse_keywords(evidence, keyword),
        "market_capacity": build_market_capacity_card(evidence, keyword),
        "import_count": len(competitors),
        "traffic_keyword_count": len(traffic_keywords),
        "warnings": warnings,
        "parsed_competitors": [
            {
                "asin": c.asin, "title": c.title, "brand": c.brand,
                "price": c.price, "rating": c.rating,
                "review_count": c.review_count,
                "is_amazon_brand": c.is_amazon_brand,
            }
            for c in competitors[:top_n]
        ],
        "traffic_keywords": traffic_keywords[:50],
    })


# --------------------------------------------------------------------------
# 端点：手动粘贴 JSON
# --------------------------------------------------------------------------

@router.post("/import/paste")
async def import_paste(req: ManualPasteRequest):
    """手动粘贴竞品数据（JSON 数组）

    适用于从 Helium10 / Jungle Scout 等工具导出的数据，直接粘贴 JSON 格式。

    请求体示例：
    ```json
    {
        "keyword": "bluetooth speaker",
        "competitors": [
            {"asin": "B0XXX", "title": "Speaker A", "brand": "BrandX",
             "price": 29.99, "review_count": 1500, "rating": 4.5, "is_amazon_brand": false},
            {"asin": "B0YYY", "title": "Speaker B", "brand": "BrandY",
             "price": 39.99, "review_count": 800, "rating": 4.2, "is_amazon_brand": true}
        ],
        "run_evaluation": false
    }
    ```
    """
    if req.marketplace:
        required = {"asin", "title", "brand", "price", "rating", "review_count"}
        errors = []
        for index, item in enumerate(req.competitors, start=1):
            missing = required - item.model_fields_set
            invalid = _invalid_competitor_metrics(item.price, item.rating, item.review_count)
            if not item.asin.strip():
                missing.add("asin")
            if missing or invalid:
                errors.append({"row": index, "missing": sorted(missing), "invalid": invalid})
        if errors:
            raise HTTPException(status_code=422, detail={"invalid_competitor_rows": errors})

    competitors = _competitor_items_to_inputs(req.competitors)
    report = competition_service.analyze_competitors(req.keyword, competitors, req.top_n)
    evidence = await save_competitor_evidence(
        keyword=req.keyword,
        report=report,
        competitors=competitors,
        source="competition.paste_import",
        platform=req.platform,
        marketplace=req.marketplace,
        top_n=req.top_n,
    )
    await _invalidate_niche_score_cache(req.keyword)

    ai_insights = ""
    if req.with_ai_insights and report.confidence >= 0.7:
        ai_insights = await competition_service.generate_ai_insights(report, req.keyword)

    response_data = {
        **_format_report(report, ai_insights),
        "reverse_keywords": build_reverse_keywords(evidence, req.keyword),
        "market_capacity": build_market_capacity_card(evidence, req.keyword),
        "import_count": len(competitors),
        "parsed_competitors": [
            {
                "asin": c.asin, "title": c.title, "brand": c.brand,
                "price": c.price, "rating": c.rating,
                "review_count": c.review_count,
                "is_amazon_brand": c.is_amazon_brand,
            }
            for c in competitors[:req.top_n]
        ],
    }

    # 可选：触发完整评估
    evaluation = _run_evaluation_if_requested(req.keyword, competitors, req)
    if evaluation:
        response_data["evaluation"] = evaluation

    return APIResponse(data=response_data)


@router.get("/reverse-keywords")
async def reverse_keywords(
    keyword: str = Query(..., min_length=1, description="已导入竞品证据的关键词"),
    platform: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{1,30}$")] = "amazon",
    marketplace: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{0,20}$")] = "",
):
    """竞品关键词反查 — 基于已导入竞品标题提取流量词线索。"""
    record = await load_competitor_evidence(keyword, platform=platform, marketplace=marketplace)
    data = build_reverse_keywords(record, keyword)
    return APIResponse(data=data, source="real" if data.get("status") == "present" else "mock")


@router.get("/market-capacity")
async def market_capacity(
    keyword: str = Query(..., min_length=1, description="已导入竞品证据的关键词"),
    platform: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{1,30}$")] = "amazon",
    marketplace: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{0,20}$")] = "",
):
    """市场容量卡 — 基于已导入竞品结构评估进入窗口。"""
    record = await load_competitor_evidence(keyword, platform=platform, marketplace=marketplace)
    data = build_market_capacity_card(record, keyword)
    return APIResponse(data=data, source="real" if data.get("status") == "present" else "mock")


@router.get("/insights")
async def competition_insights(
    keyword: str = Query(..., min_length=1, description="已导入竞品证据的关键词"),
    platform: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{1,30}$")] = "amazon",
    marketplace: Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{0,20}$")] = "",
):
    """一次性返回竞品关键词反查和市场容量卡。"""
    data = await build_competition_insights(keyword, platform=platform, marketplace=marketplace)
    present = data["reverse_keywords"].get("status") == "present" or data["market_capacity"].get("status") == "present"
    return APIResponse(data=data, source="real" if present else "mock")


async def _invalidate_niche_score_cache(keyword: str):
    await cache.delete_pattern(f"niche:score:{keyword.strip().lower()}:*")


def analyze_competitor_categories(competitors: list[CompetitorInput], selected_category: str = "") -> dict:
    """分析真实竞品类目分布，检测类目不匹配。

    Returns:
        {
            category_distribution: [{path, count, percentage}],  # Top 10
            top_category: str,                                     # 最高频类目
            top_category_pct: float,                               # 占比
            mismatch_detected: bool,                               # 是否与当前选择类目显著冲突
            category_paths_found: bool,                            # 是否有类目数据
            summary: str,                                          # 分析摘要
        }
    """
    from collections import Counter

    paths = []
    for c in competitors:
        path = c.category_path or c.subcategory or ""
        if path.strip():
            paths.append(path.strip())

    if not paths:
        return {
            "category_distribution": [],
            "top_category": None,
            "top_category_pct": 0,
            "mismatch_detected": False,
            "category_paths_found": False,
            "summary": "竞品数据中未包含类目路径信息，建议在 CSV 中添加 category_path / subcategory 列以启用类目反哺功能。",
        }

    counter = Counter(paths)
    most_common = counter.most_common(10)
    total_competitors = len(competitors)
    total_with_category = len(paths)

    distribution = [
        {
            "path": path,
            "count": count,
            "percentage": round(count / total_with_category * 100, 1),
            "of_all_competitors": round(count / total_competitors * 100, 1),
        }
        for path, count in most_common
    ]

    top_cat = distribution[0] if distribution else None
    top_pct = top_cat["percentage"] if top_cat else 0
    selected_path = _normalized_selected_category_path(selected_category)
    top_path = top_cat["path"] if top_cat else ""
    selected_matches_top = _category_paths_match(selected_path, top_path)
    mismatch_detected = bool(selected_path and top_path and top_pct >= 60 and not selected_matches_top)

    summary_parts = []
    if top_cat:
        summary_parts.append(f"Top 1 类目: {top_cat['path']} ({top_cat['count']} 个竞品, {top_pct:.0f}%)")
    if selected_path:
        summary_parts.append(f"当前选择类目: {selected_path}")
    if mismatch_detected:
        summary_parts.append("⚠️ 真实竞品集中类目与当前选择类目不一致，建议切换类目后重算")

    return {
        "category_distribution": distribution,
        "top_category": top_cat["path"] if top_cat else None,
        "top_category_pct": top_pct,
        "top_category_count": top_cat["count"] if top_cat else 0,
        "mismatch_detected": mismatch_detected,
        "selected_category_path": selected_path or None,
        "selected_matches_top_category": selected_matches_top if selected_path else None,
        "category_paths_found": True,
        "total_competitors_with_category": total_with_category,
        "summary": " | ".join(summary_parts) if summary_parts else "类目分布正常",
    }


def _normalized_selected_category_path(selected_category: str) -> str:
    if not selected_category:
        return ""
    try:
        from app.services.amazon_category_taxonomy import resolve_amazon_category

        ctx = resolve_amazon_category(selected_category)
        path = ctx.get("amazon_category_path") or []
        if path:
            return " > ".join(str(part).strip() for part in path if str(part).strip())
    except Exception:
        pass
    return str(selected_category).strip()


def _normalize_category_path_text(path: str) -> list[str]:
    text = str(path or "").replace("›", ">").replace("/", ">").replace("\\", ">")
    return [part.strip().lower() for part in text.split(">") if part.strip()]


def _category_paths_match(selected_path: str, competitor_path: str) -> bool:
    selected_parts = _normalize_category_path_text(selected_path)
    competitor_parts = _normalize_category_path_text(competitor_path)
    if not selected_parts or not competitor_parts:
        return False
    selected_text = " > ".join(selected_parts)
    competitor_text = " > ".join(competitor_parts)
    return selected_text in competitor_text or competitor_text in selected_text
