"""市场机会发现 API。

机会发现只负责生成和筛选候选方向，所有候选必须带证据、置信度和统一机会评分。
没有 seed 时返回示例数据，并明确标记为 mock，避免把演示榜单误当真实机会。
"""
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Query, UploadFile, File, Form
from pydantic import BaseModel, Field

from app.core.cache import cache
from app.api.v1.competition import _parse_csv_to_competitors
from app.schemas.common import APIResponse, now_iso
from app.services.competition_service import CompetitionService, CompetitorInput
from app.services.competitor_evidence_store import save_competitor_evidence
from app.services.niche_ai_service import build_deterministic_niche_candidates, build_niche_detail, discover_niche_candidates
from app.services.niche_evidence_service import enrich_niche_with_evidence
from app.services.ai_product_advisor import build_niche_validation_plan, batch_screen_candidates
from app.api.v1.categories import get_amazon_categories
from app.services.amazon_category_taxonomy import resolve_amazon_category
from app.services.opportunity_input_builder import score_canonical_opportunity
from app.services.trend_ai_service import analyze_keyword_trend, build_ai_trend_points
from app.services.trend_service import TrendService

router = APIRouter()
trend_service = TrendService()

NICHE_CACHE_TTL = timedelta(hours=6)


class NicheRequest(BaseModel):
    seed_keywords: list[str] = Field(default_factory=list)
    category: str = Field(default="")
    min_price: float = Field(default=10, ge=0)
    max_price: float = Field(default=50, ge=0)
    max_competition: str = Field(default="medium")
    min_demand: int = Field(default=500, ge=0)
    sort_by: str = Field(default="opportunity")


class NicheCompetitorItem(BaseModel):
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
    seller_count: Optional[int] = None
    # v5.2 P3: 类目反哺
    category_path: str = ""
    browse_node: str = ""
    subcategory: str = ""


class NicheCompetitionEvidenceRequest(BaseModel):
    keyword: str = Field(..., min_length=1)
    category: str = Field(default="")
    competitors: list[NicheCompetitorItem] = Field(..., min_length=3)
    top_n: int = Field(default=10, ge=3, le=30)


class NicheValidationPlanRequest(BaseModel):
    detail: dict = Field(default_factory=dict)


class BatchScreenRequest(BaseModel):
    candidates: list[dict] = Field(default_factory=list)
    context: dict = Field(default_factory=dict)


@router.get("/discover")
async def discover_niches(
    category: str = Query(default=""),
    min_price: float = Query(default=10, ge=0),
    max_price: float = Query(default=50, ge=0),
    max_competition: str = Query(default="high"),
    sort_by: str = Query(default="opportunity"),
    niche_level: str = Query(default=""),
    selection_tag: str = Query(default="", description="选品维度标签，如 repeat_purchase/high_compliance/design"),
    seed: str = Query(default="", description="种子词，用于 AI 动态生成候选"),
):
    cache_key = f"niche:discover:{seed.strip().lower()}:{category}:{min_price}:{max_price}:{max_competition}:{sort_by}:{niche_level}:{selection_tag}"
    cached = await cache.get(cache_key)
    if cached:
        return APIResponse(
            data=cached["data"],
            source=cached.get("source", "mock"),
            cache_hit=True,
            data_timestamp=now_iso(),
        )

    discovery = await discover_niche_candidates(seed=seed, category=category)
    niches = discovery["candidates"]
    source = discovery["source"]

    filtered = _filter_niches(niches, category, min_price, max_price, max_competition, niche_level, selection_tag)
    fallback_used = False
    if not filtered and seed.strip() and (category or selection_tag):
        fallback_candidates = build_deterministic_niche_candidates(seed, category or "")
        filtered = _filter_niches(fallback_candidates, category, min_price, max_price, max_competition, niche_level, selection_tag)
        if filtered:
            niches = fallback_candidates
            source = "mock" if source == "mock" else "mixed"
            fallback_used = True
    filtered = _sort_niches(filtered, sort_by)
    stats = _build_stats(niches, filtered, source, discovery.get("meta", {}))
    if fallback_used:
        stats["warnings"] = list(dict.fromkeys([*stats.get("warnings", []), "AI_CANDIDATES_FILTERED_EMPTY_USED_DETERMINISTIC_FALLBACK"]))

    payload = {
        "niches": filtered,
        "total": len(filtered),
        "stats": stats,
        "filters": {
            "seed": seed,
            "price_range": f"${min_price} - ${max_price}",
            "max_competition": max_competition,
            "sort_by": sort_by,
            "niche_level": niche_level,
            "selection_tag": selection_tag,
        },
        "source": source,
        "meta": discovery.get("meta", {}),
    }
    if fallback_used:
        payload["meta"] = {
            **payload.get("meta", {}),
            "fallback_used": True,
            "warnings": stats.get("warnings", []),
        }
    await cache.set(cache_key, {"data": payload, "source": source}, NICHE_CACHE_TTL)
    return APIResponse(data=payload, source=source, data_timestamp=now_iso())


@router.get("/categories")
async def get_niche_categories():
    """返回机会发现可用的 Amazon 中英文多级品类与选品标签。"""
    return await get_amazon_categories()


@router.get("/category-matrix")
async def category_matrix(
    seed: str = Query(..., description="种子词，如 portable blender"),
    parent_category: str = Query(default="", description="父类，如 home_kitchen"),
):
    """类目机会矩阵。同一个 seed 下横向比较子类，告诉用户哪个子类更值得进入。

    输出每个子类包含 demand, competition, profit, supply, risk,
    evidence_confidence, final_recommendation。

    示例: GET /api/v1/niche-finder/category-matrix?seed=portable+blender&parent_category=home_kitchen
    比较 Kitchen & Dining / Storage / Appliances 等方向。
    """
    if not seed or not seed.strip():
        return APIResponse(success=False, message="请提供 seed 参数", data={}, data_timestamp=now_iso())

    seed = seed.strip()
    parent_id = parent_category.strip() or "home_kitchen"

    parent_node = _find_parent_node(parent_id, parent_category)
    if not parent_node:
        return APIResponse(
            success=False, message=f"未找到父类: {parent_category}",
            data={"error": "PARENT_CATEGORY_NOT_FOUND"}, data_timestamp=now_iso(),
        )

    children = parent_node.get("children", [])
    if not children:
        return APIResponse(
            success=False, message=f"父类无子类",
            data={"error": "NO_SUBCATEGORIES"}, data_timestamp=now_iso(),
        )

    matrix_rows = []
    for child in children:
        child_id = child["id"]
        child_label_zh = child.get("label_zh", child["label"])
        all_tags = sorted(set(parent_node.get("selection_tags", []) + child.get("selection_tags", [])))

        # 生成候选
        candidates = build_deterministic_niche_candidates(seed, child_id)
        if not candidates:
            candidates = _generate_matrix_candidate(seed, child_id)

        scored = None
        if candidates:
            best = candidates[0]
            demand = best.get("search_volume", 500) / 50
            demand = max(0, min(100, demand))
            comp_raw = best.get("competition", 50)
            profit = best.get("margin", 25)
            supply_q = best.get("supply_quality", 65)
            risk_lvl = best.get("risk_level", "LOW")

            scored = score_canonical_opportunity(
                demand_strength=demand,
                competition_intensity=comp_raw,
                profit_margin_pct=profit,
                risk_level=risk_lvl,
                supply_chain_quality=supply_q,
                supply_chain_confidence=0.6,
                supply_chain_status="unknown",
                category=child_id,
                category_tags=all_tags,
            )

        if scored:
            row = {
                "category_id": child_id,
                "category_label": child.get("label", child_id),
                "category_label_zh": child_label_zh,
                "category_path": [parent_node.get("label_zh", ""), child_label_zh],
                "selection_tags": all_tags,
                "demand": scored.get("score_breakdown", {}).get("demand", 0),
                "competition": scored.get("score_breakdown", {}).get("competition", 0),
                "profit": scored.get("score_breakdown", {}).get("profit", 0),
                "supply": scored.get("score_breakdown", {}).get("supply_chain", 0),
                "opportunity_score": scored.get("opportunity_score", 0),
                "decision": scored.get("decision", "WATCH"),
                "confidence": scored.get("confidence", 0),
                "evidence_confidence": scored.get("evidence_confidence", 0.5),
                "risk_level": risk_lvl,
                "reasons": scored.get("reason_codes", []),
                "category_modifiers": scored.get("score_breakdown", {}).get("category_modifiers", {}),
                "recommendation_summary": scored.get("summary", ""),
            }
            matrix_rows.append(row)

    matrix_rows.sort(key=lambda r: r.get("opportunity_score", 0), reverse=True)

    # 排名原因
    for idx, row in enumerate(matrix_rows):
        reasons = []
        if idx == 0:
            reasons.append("🥇 综合评分最高 — 该类目下需求/竞争/利润综合最优")
        elif idx == 1:
            reasons.append("🥈 综合评分第二")
        elif idx == 2:
            reasons.append("🥉 综合评分第三")

        d = row.get("demand", 0)
        c = row.get("competition", 0)
        p = row.get("profit", 0)

        if d >= 25:
            reasons.append(f"需求端强劲 (需求贡献 {d:.0f}/30)")
        elif d < 10:
            reasons.append(f"需求端偏弱 (需求贡献仅 {d:.0f}/30)")

        if c >= 22:
            reasons.append(f"竞争格局有利 (竞争贡献 {c:.0f}/25)")
        elif c < 10:
            reasons.append(f"竞争激烈 (竞争贡献仅 {c:.0f}/25)")

        if p >= 20:
            reasons.append(f"利润率可观 (利润贡献 {p:.0f}/25)")

        mod_rc = (row.get("category_modifiers") or {}).get("reason_codes", [])
        for rc in mod_rc[:2]:
            if rc not in reasons:
                reasons.append(rc)

        row["ranking_reasons"] = reasons

    summary = {
        "total_subcategories": len(matrix_rows),
        "top_pick": matrix_rows[0]["category_label_zh"] if matrix_rows else None,
        "top_pick_score": matrix_rows[0]["opportunity_score"] if matrix_rows else 0,
        "strong_buy_count": sum(1 for r in matrix_rows if r.get("decision") == "STRONG_BUY"),
        "buy_count": sum(1 for r in matrix_rows if r.get("decision") == "BUY"),
        "watch_count": sum(1 for r in matrix_rows if r.get("decision") == "WATCH"),
        "avg_score": round(sum(r.get("opportunity_score", 0) for r in matrix_rows) / max(len(matrix_rows), 1), 1),
    }

    return APIResponse(
        data={
            "seed": seed,
            "parent_category": {"id": parent_id, "label": parent_node.get("label"), "label_zh": parent_node.get("label_zh")},
            "matrix": matrix_rows,
            "summary": summary,
            "evidence_status": "estimated_only",
            "warnings": ["CATEGORY_MATRIX_ESTIMATED_NO_REAL_COMPETITOR_DATA"],
            "confidence_cap": 0.45,
        },
        source="estimated",
        data_timestamp=now_iso(),
    )


@router.get("/score")
async def score_niche(
    keyword: str = Query(default=""),
    category: str = Query(default=""),
):
    if not keyword:
        return APIResponse(data={"error": "请提供关键词"}, message="请提供关键词")

    cache_key = f"niche:score:{keyword.strip().lower()}:{category}"
    cached = await cache.get(cache_key)
    if cached:
        return APIResponse(data=cached["data"], source=cached.get("source", "mock"), cache_hit=True, data_timestamp=now_iso())

    detail = build_niche_detail(keyword, category)
    detail = await enrich_niche_with_evidence(detail)

    # 复用趋势服务快路径：Google Trends 限时，失败后 AI/本地趋势模型补分析。
    trend_points, is_real = await _get_trend_points(keyword)
    trend_source = "real" if is_real else "mock"
    trend_summary = trend_service.summarize_points(trend_points)
    ai_result = await analyze_keyword_trend(keyword, trend_points, trend_source, trend_summary)
    if ai_result.get("source") == "ai":
        trend_points = build_ai_trend_points(keyword, 90, ai_result.get("data"))
        trend_source = "ai"
        trend_summary = trend_service.summarize_points(trend_points)

    detail["trends"] = {
        "source": "Google Trends" if trend_source == "real" else "AI/本地趋势模型",
        "period": "90天",
        "points": [{"date": str(p.date), "value": p.value} for p in trend_points],
        "avg_value": trend_summary["avg_value"],
        "trend_direction": trend_summary["trend_direction"],
        "summary": trend_summary,
        "analysis": ai_result.get("data"),
        "ai_meta": {
            "source": ai_result.get("source"),
            "model": ai_result.get("model"),
            "confidence": ai_result.get("confidence"),
            "warnings": ai_result.get("warnings", []),
        },
    }
    validation = await build_niche_validation_plan(detail)
    detail["validation_plan"] = validation.get("data")
    detail["validation_plan_meta"] = {
        "source": validation.get("source"),
        "model": validation.get("model"),
        "confidence": validation.get("confidence"),
        "warnings": validation.get("warnings", []),
        "cache_hit": validation.get("cache_hit", False),
    }
    source = _resolve_detail_source(detail, trend_source)
    await cache.set(cache_key, {"data": detail, "source": source}, NICHE_CACHE_TTL)
    return APIResponse(data=detail, source=source, data_timestamp=now_iso())


@router.post("/validation-plan")
async def validation_plan(req: NicheValidationPlanRequest):
    """为机会详情生成 AI/规则验证计划。"""
    result = await build_niche_validation_plan(req.detail or {})
    return APIResponse(
        data=result,
        source="ai" if result.get("source") == "ai" else "mock",
        cache_hit=bool(result.get("cache_hit")),
        data_timestamp=now_iso(),
    )


@router.post("/batch-screen")
async def batch_screen(req: BatchScreenRequest):
    """批量机会初筛：把多个候选转成推进优先级和下一步验证动作。"""
    result = await batch_screen_candidates(req.candidates, req.context)
    return APIResponse(
        data=result,
        source="ai" if result.get("source") == "ai" else "mock",
        cache_hit=bool(result.get("cache_hit")),
        data_timestamp=now_iso(),
    )


@router.post("/competition-evidence")
async def import_competition_evidence(req: NicheCompetitionEvidenceRequest):
    """为机会发现导入真实 SERP 竞品证据，并返回重算后的详情。"""
    competitors = [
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
            seller_count=c.seller_count,
            # v5.2 P3
            category_path=c.category_path,
            browse_node=c.browse_node,
            subcategory=c.subcategory,
        )
        for c in req.competitors
    ]
    report = CompetitionService().analyze_competitors(req.keyword, competitors, req.top_n)
    evidence = await save_competitor_evidence(
        keyword=req.keyword,
        report=report,
        competitors=competitors,
        source="niche_finder.competition_evidence",
        top_n=req.top_n,
    )
    await cache.delete_pattern(f"niche:score:{req.keyword.strip().lower()}:*")

    # v5.2 P3: 类目分布分析
    from app.api.v1.competition import analyze_competitor_categories
    cat_analysis = analyze_competitor_categories(competitors, req.category)

    detail = build_niche_detail(req.keyword, req.category)
    detail = await enrich_niche_with_evidence(detail)
    detail["competitor_category_analysis"] = cat_analysis

    return APIResponse(
        data={
            "competition_evidence": evidence,
            "detail": detail,
            "competitor_category_analysis": cat_analysis,
        },
        source="mixed",
        data_timestamp=now_iso(),
    )


@router.post("/competition-evidence/csv")
async def import_competition_evidence_csv(
    keyword: str = Form(...),
    category: str = Form(default=""),
    file: UploadFile = File(...),
    top_n: int = Form(default=10, ge=3, le=30),
):
    try:
        content = await file.read()
        try:
            content_str = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            content_str = content.decode("gbk")
    except Exception:
        return APIResponse(
            success=False,
            message="无法解析文件编码，请使用 UTF-8 或 GBK CSV",
            data={"warnings": ["INVALID_FILE_ENCODING"], "field_errors": []},
        )

    competitors, warnings = _parse_csv_to_competitors(content_str)
    if not competitors:
        return APIResponse(
            success=False,
            message="CSV 字段校验失败",
            data={
                "warnings": warnings,
                "field_errors": _field_errors_from_warnings(warnings),
                "required_columns": ["asin", "title", "brand", "price", "review_count", "rating"],
            },
        )

    report = CompetitionService().analyze_competitors(keyword, competitors, top_n)
    evidence = await save_competitor_evidence(
        keyword=keyword,
        report=report,
        competitors=competitors,
        warnings=warnings,
        source="niche_finder.competition_csv",
        top_n=top_n,
    )
    await cache.delete_pattern(f"niche:score:{keyword.strip().lower()}:*")

    # v5.2 P3: 真实竞品类目分布分析
    from app.api.v1.competition import analyze_competitor_categories
    cat_analysis = analyze_competitor_categories(competitors, category)

    detail = build_niche_detail(keyword, category)
    detail = await enrich_niche_with_evidence(detail)
    detail["competitor_category_analysis"] = cat_analysis

    # 如果真实类目 70%+ 属于另一个子类，标记 CATEGORY_MISMATCH
    if cat_analysis.get("mismatch_detected"):
        warnings.append(
            f"CATEGORY_MISMATCH: 真实竞品 {cat_analysis['top_category_pct']:.0f}% 属于 "
            f"\"{cat_analysis['top_category']}\"，请确认当前类目选择是否准确。"
        )
        # 降低机会评分置信度
        if "final_opportunity" in detail:
            detail["final_opportunity"]["confidence"] = max(
                0.3, (detail["final_opportunity"].get("confidence", 0.7) or 0.7) - 0.15
            )
            detail["final_opportunity"].setdefault("decision_caps", []).append(
                "真实竞品类目不匹配: 建议切换类目后重算"
            )

    return APIResponse(
        data={
            "competition_evidence": evidence,
            "field_warnings": warnings,
            "detail": detail,
            "competitor_category_analysis": cat_analysis,
        },
        source="mixed",
        data_timestamp=now_iso(),
    )


async def _get_trend_points(keyword: str):
    import asyncio

    return await asyncio.to_thread(
        trend_service.get_trend_data,
        keyword,
        90,
        True,
        5,
    )


def _filter_niches(
    niches: list[dict],
    category: str,
    min_price: float,
    max_price: float,
    max_competition: str,
    niche_level: str,
    selection_tag: str = "",
) -> list[dict]:
    comp_levels = {"low": 0, "medium": 1, "high": 2, "": 2}
    max_comp_val = comp_levels.get(max_competition, 2)
    filtered = []
    for niche in niches:
        if category and not _category_matches(niche, category):
            continue
        if niche.get("avg_price", 0) < min_price or niche.get("avg_price", 0) > max_price:
            continue
        if comp_levels.get(niche.get("competition", "medium"), 1) > max_comp_val:
            continue
        if niche_level and niche.get("niche_level", "") != niche_level:
            continue
        if selection_tag and selection_tag not in set(niche.get("selection_tags") or []):
            continue
        filtered.append(niche)
    return filtered


def _sort_niches(niches: list[dict], sort_by: str) -> list[dict]:
    sort_key = {
        "opportunity": lambda x: x.get("opportunity_score", 0),
        "demand": lambda x: x.get("search_volume", 0),
        "growth": lambda x: x.get("growth", 0),
        "margin": lambda x: x.get("margin", 0),
        "confidence": lambda x: x.get("confidence", 0),
    }.get(sort_by, lambda x: x.get("opportunity_score", 0))
    return sorted(niches, key=sort_key, reverse=True)


def _build_stats(all_niches: list[dict], filtered: list[dict], source: str, meta: dict) -> dict:
    return {
        "total_candidates": len(all_niches),
        "filtered_count": len(filtered),
        "blue_ocean": sum(1 for n in filtered if n.get("niche_level") == "蓝海"),
        "red_ocean": sum(1 for n in filtered if n.get("niche_level") == "红海"),
        "avg_opportunity": round(sum(n.get("opportunity_score", 0) for n in filtered) / max(len(filtered), 1), 1),
        "avg_growth": round(sum(n.get("growth", 0) for n in filtered) / max(len(filtered), 1), 1),
        "avg_confidence": round(sum(n.get("confidence", 0) for n in filtered) / max(len(filtered), 1), 2),
        "categories": sorted(set(n.get("category", "") for n in filtered)),
        "category_paths": sorted(
            set(" > ".join((n.get("category_context") or {}).get("amazon_category_path", [])) for n in filtered if n.get("category_context"))
        ),
        "data_source": source,
        "mode": meta.get("mode"),
        "warnings": meta.get("warnings", []),
    }


def _resolve_detail_source(detail: dict, trend_source: str) -> str:
    layers = (detail.get("evidence_layers") or {}).values()
    sources = [str(layer.get("source", "")) for layer in layers if isinstance(layer, dict)]
    if any("1688" in source or ".real" in source or "real_scan" in source or "competitor_evidence_store" in source for source in sources):
        return "mixed"
    if trend_source == "real":
        return "mixed"
    if trend_source == "ai":
        return "ai"
    if detail.get("data_source") == "ai":
        return "ai"
    return "mock"


def _category_matches(niche: dict, selected_category: str) -> bool:
    selected = resolve_amazon_category(selected_category)
    selected_id = selected.get("amazon_category_id")
    selected_risk = selected.get("risk_category")
    selected_label = selected.get("amazon_category_label")
    selected_label_zh = selected.get("amazon_category_label_zh")
    ctx = niche.get("category_context") or resolve_amazon_category(niche.get("category", ""), niche.get("keyword", ""))
    niche_id = ctx.get("amazon_category_id") or niche.get("category")
    path = ctx.get("amazon_category_path", [])
    path_zh = ctx.get("amazon_category_path_zh", [])
    if selected_id and selected_id in {niche_id, niche.get("category")}:
        return True
    if selected_label and selected_label in path:
        return True
    if selected_label_zh and selected_label_zh in path_zh:
        return True
    if selected_risk and selected_risk != "general" and selected_risk == ctx.get("risk_category"):
        return True
    return False


def _field_errors_from_warnings(warnings: list[str]) -> list[dict]:
    errors = []
    for warning in warnings:
        text = str(warning)
        field = "csv"
        if "缺少必要列" in text:
            field = "columns"
        elif "价格" in text:
            field = "price"
        elif "ASIN" in text:
            field = "asin"
        elif "评分" in text:
            field = "rating"
        errors.append({"field": field, "message": text})
    return errors


# ── P2: Category Matrix helpers ──────────────────────────────────


def _find_parent_node(parent_id: str, parent_category: str) -> Optional[dict]:
    """在类目树中查找父节点。"""
    from app.services.amazon_category_taxonomy import AMAZON_CATEGORY_TREE
    from app.services.amazon_category_taxonomy import resolve_amazon_category

    for p in AMAZON_CATEGORY_TREE:
        if p["id"] == parent_id:
            return p

    ctx = resolve_amazon_category(parent_category)
    resolved_id = ctx.get("amazon_category_id", "")
    for p in AMAZON_CATEGORY_TREE:
        if p["id"] == resolved_id:
            return p

    return None


def _generate_matrix_candidate(seed: str, category_id: str) -> list[dict]:
    """为 matrix 生成一个合成候选（确定性，非随机）。"""
    import hashlib
    h = int(hashlib.md5(f"{seed}:{category_id}".encode()).hexdigest()[:8], 16)

    search_volume = 400 + (h % 40) * 50
    competition = 25 + (h % 55)
    margin = 18 + (h % 22)
    supply = 50 + (h % 35)

    return [{
        "keyword": f"{seed} {category_id}",
        "search_volume": search_volume,
        "competition": competition,
        "margin": margin,
        "supply_quality": supply,
        "risk_level": "MEDIUM" if competition > 60 else "LOW",
        "category": category_id,
    }]
