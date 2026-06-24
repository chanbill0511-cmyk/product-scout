"""风险扫描接口 — 集成 USPTO 专利比对"""
from fastapi import APIRouter, HTTPException
from app.schemas.risk import RiskScanRequest
from app.services.risk_service import RiskEngine, ProductData, quick_risk_assess
from app.integrations.patent_fetcher import patent_fetcher
from app.core.celery_app import celery_app
from app.schemas.common import APIResponse, now_iso

router = APIRouter()
risk_engine = RiskEngine()


@router.post("/assess")
async def assess_risk(req: RiskScanRequest):
    """执行风险评估 — 自动调用 USPTO 专利搜索"""
    product = ProductData(
        asin=req.asin or "",
        title=req.title,
        description=req.description or "",
        category=req.category,
        target_market=req.target_market,
        features=req.features,
        price=req.price or 0,
        supplier_count=req.supplier_count,
        supplier_rating=req.supplier_rating or 0,
    )

    # 搜索真实专利
    patent_matches = []
    patent_search_performed = False
    try:
        patents = await patent_fetcher.search(req.title, req.category)
        patent_search_performed = True  # USPTO 搜索成功执行
        for p in patents:
            comparison = await patent_fetcher.compare_claims(req.title, p)
            patent_matches.append({
                "patent_number": comparison["patent_number"],
                "title": comparison["patent_title"],
                "assignee": comparison["assignee"],
                "relevance": comparison["overlap_ratio"],
                "risk_level": comparison["risk_level"],
                "matching_keywords": comparison["matching_keywords"],
                "recommendation": comparison["recommendation"],
            })
    except Exception:
        # 专利搜索失败不影响主流程
        pass

    report = risk_engine.assess(
        product,
        patent_matches=patent_matches if patent_matches else None,
        patent_search_performed=patent_search_performed,
    )
    is_real = patent_search_performed  # 真正执行了检索即为 real，无论有无命中
    source = "real" if is_real else "mock"

    return APIResponse(data={
        "risk_score": report.risk_score,
        "risk_level": report.risk_level,
        "risk_gate": report.risk_gate,
        "is_blocked": report.is_blocked,
        "confidence": report.confidence,
        "data_source": report.data_source,
        "patent_search_performed": report.patent_search_performed,
        "compliance_status": report.compliance_status,
        "dimensions": {
            "patent": {"score": report.patent_risk, "label": "专利风险", "detail": f"命中 {report.patent_count} 个相关专利" if report.patent_search_performed else "未执行正式检索，非法律结论"},
            "trademark": {"score": report.trademark_risk, "label": "商标风险", "detail": f"命中 {len(report.trademark_matches)} 个商标"},
            "compliance": {"score": report.compliance_risk, "label": "合规风险", "detail": f"缺失 {len(report.missing_certs)} 项认证", "status": report.compliance_status},
            "platform": {"score": report.platform_risk, "label": "平台风险", "detail": "平台政策风险评估"},
            "supply_chain": {"score": report.supply_chain_risk, "label": "供应链风险", "detail": f"供应商: {req.supplier_count}个, 关税: {report.tariff_info.get('total_tariff', 0)}"},
        },
        "warning_flags": report.warning_flags,
        "action_items": report.action_items,
        "summary": report.summary,
        "patent_matches": patent_matches,
        "missing_certs": report.missing_certs,
        "tariff_info": report.tariff_info,
    }, source=source, data_timestamp=now_iso())


@router.get("/quick")
async def quick_risk_check(
    title: str,
    category: str,
    target_market: str = "US",
):
    """快速风险检查 — 自动调用 USPTO 专利搜索"""
    # 搜索真实专利
    patent_matches = []
    patent_search_performed = False
    try:
        patents = await patent_fetcher.search(title, category)
        patent_search_performed = True
        for p in patents:
            comparison = await patent_fetcher.compare_claims(title, p)
            patent_matches.append({
                "patent_number": comparison["patent_number"],
                "title": comparison["patent_title"],
                "assignee": comparison["assignee"],
                "relevance": comparison["overlap_ratio"],
                "risk_level": comparison["risk_level"],
                "matching_keywords": comparison["matching_keywords"],
                "recommendation": comparison["recommendation"],
            })
    except Exception:
        pass

    report = quick_risk_assess(
        title=title,
        category=category,
        target_market=target_market,
        patent_matches=patent_matches if patent_matches else None,
        patent_search_performed=patent_search_performed,
    )
    is_real = bool(patent_matches)

    return APIResponse(data={
        "risk_score": report.risk_score,
        "risk_level": report.risk_level,
        "risk_gate": report.risk_gate,
        "is_blocked": report.is_blocked,
        "confidence": report.confidence,
        "patent_search_performed": report.patent_search_performed,
        "summary": report.summary,
        "warning_flags": report.warning_flags,
        "action_items": report.action_items,
        "patent_matches": patent_matches,
    }, source="real" if is_real else "mock", data_timestamp=now_iso())


@router.post("/assess/async")
async def assess_risk_async(req: RiskScanRequest):
    """异步风险评估 — 返回 task_id"""
    product_data = {
        "asin": req.asin or "",
        "title": req.title,
        "description": req.description or "",
        "category": req.category,
        "target_market": req.target_market,
        "features": req.features,
        "price": req.price or 0,
        "supplier_count": req.supplier_count,
        "supplier_rating": req.supplier_rating or 0,
    }
    task = celery_app.send_task("scan_risk", args=[product_data])
    return APIResponse(data={
        "task_id": task.id,
        "status": "PENDING",
    }, message="风险扫描任务已提交")