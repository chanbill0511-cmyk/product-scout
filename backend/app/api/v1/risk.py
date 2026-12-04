"""风险扫描接口 — 集成 USPTO 专利比对"""
import base64
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from app.schemas.risk import DesignPatentScanRequest, RiskScanRequest
from app.services.risk_service import RiskEngine, ProductData, quick_risk_assess
from app.services.amazon_category_taxonomy import flatten_category_options
from app.services.risk_ai_service import analyze_risk_with_ai
from app.services.risk_checklist_service import build_prelaunch_checklist
from app.services.risk_package_service import build_risk_evidence_package, record_risk_package, risk_package_store
from app.services.design_patent_service import (
    merge_design_patent_into_risk_payload,
    scan_design_patent,
)
from app.services.decision_run_service import record_decision_run_from_risk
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
    payload = _risk_payload(report, req, patent_matches)
    design_result = None
    if req.enable_design_patent_scan or req.image_url or req.image_base64:
        design_result = await scan_design_patent(
            title=req.title,
            category=report.category_context.get("risk_category") or req.category,
            target_market=req.target_market,
            image_url=req.image_url or "",
            image_base64=req.image_base64 or "",
        )
        merge_design_patent_into_risk_payload(payload, design_result)
    payload["prelaunch_checklist"] = build_prelaunch_checklist(payload)
    ai_result = await analyze_risk_with_ai(_product_payload(req), payload, report.category_context)
    payload["ai_analysis"] = ai_result["data"]
    payload["ai_meta"] = {
        "source": ai_result.get("source"),
        "model": ai_result.get("model"),
        "confidence": ai_result.get("confidence"),
        "warnings": ai_result.get("warnings", []),
    }
    payload["risk_package"] = build_risk_evidence_package(payload, _product_payload(req))
    record_risk_package(payload["risk_package"])
    decision_run = record_decision_run_from_risk(
        product_payload=_product_payload(req),
        risk_payload=payload,
        entrypoint="risk_scan",
    )
    if decision_run:
        payload["decision_run"] = {
            "run_id": decision_run["run_id"],
            "created_at": decision_run["created_at"],
            "entrypoint": decision_run["entrypoint"],
            "decision": decision_run["decision"],
            "confidence": decision_run["confidence"],
        }
    source = _resolve_response_source(is_real, ai_result.get("source"), design_result)

    return APIResponse(data=payload, source=source, data_timestamp=now_iso())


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
    req = RiskScanRequest(title=title, category=category, target_market=target_market)
    payload = _risk_payload(report, req, patent_matches)
    payload["prelaunch_checklist"] = build_prelaunch_checklist(payload)
    ai_result = await analyze_risk_with_ai(_product_payload(req), payload, report.category_context)
    payload["ai_analysis"] = ai_result["data"]
    payload["ai_meta"] = {
        "source": ai_result.get("source"),
        "model": ai_result.get("model"),
        "confidence": ai_result.get("confidence"),
        "warnings": ai_result.get("warnings", []),
    }
    payload["risk_package"] = build_risk_evidence_package(payload, _product_payload(req))
    record_risk_package(payload["risk_package"])
    decision_run = record_decision_run_from_risk(
        product_payload=_product_payload(req),
        risk_payload=payload,
        entrypoint="risk_quick",
    )
    if decision_run:
        payload["decision_run"] = {
            "run_id": decision_run["run_id"],
            "created_at": decision_run["created_at"],
            "entrypoint": decision_run["entrypoint"],
            "decision": decision_run["decision"],
            "confidence": decision_run["confidence"],
        }
    is_real = patent_search_performed
    source = "mixed" if is_real and ai_result.get("source") == "ai" else "real" if is_real else "ai" if ai_result.get("source") == "ai" else "mock"

    return APIResponse(data=payload, source=source, data_timestamp=now_iso())


@router.get("/categories")
async def get_risk_categories():
    return APIResponse(data={"categories": flatten_category_options()}, source="real", data_timestamp=now_iso())


@router.get("/packages")
async def list_risk_packages(
    keyword: str = "",
    limit: int = 50,
):
    records = risk_package_store.list_recent(limit=limit, keyword=keyword)
    return APIResponse(
        data={"total": len(records), "records": records},
        source="real" if records else "mock",
        data_timestamp=now_iso(),
    )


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


def _product_payload(req: RiskScanRequest) -> dict:
    return {
        "title": req.title,
        "description": req.description or "",
        "category": req.category,
        "target_market": req.target_market,
        "features": req.features,
        "price": req.price or 0,
        "supplier_count": req.supplier_count,
        "supplier_rating": req.supplier_rating or 0,
        "image_url": req.image_url or "",
        "enable_design_patent_scan": req.enable_design_patent_scan,
    }


def _risk_payload(report, req: RiskScanRequest, patent_matches: list) -> dict:
    return {
        "risk_score": report.risk_score,
        "risk_level": report.risk_level,
        "risk_gate": report.risk_gate,
        "is_blocked": report.is_blocked,
        "confidence": report.confidence,
        "data_source": report.data_source,
        "patent_search_performed": report.patent_search_performed,
        "compliance_status": report.compliance_status,
        "category_context": report.category_context,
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
    }


@router.post("/design-patent")
async def design_patent_scan(req: DesignPatentScanRequest):
    """外观专利风险粗筛 — JSON 输入，支持标题、类目、图片 URL/base64。"""
    result = await scan_design_patent(
        title=req.title or "",
        category=req.category,
        target_market=req.target_market,
        image_url=req.image_url or "",
        image_base64=req.image_base64 or "",
        image_filename=req.image_filename or "",
        max_results=req.max_results,
    )
    return APIResponse(
        data=result,
        source=result.get("data_source", "mock"),
        data_timestamp=now_iso(),
    )


@router.post("/design-patent/upload")
async def design_patent_upload_scan(
    title: str = Form(default=""),
    category: str = Form(default="general"),
    target_market: str = Form(default="US"),
    image_url: str = Form(default=""),
    file: Optional[UploadFile] = File(default=None),
):
    """外观专利风险粗筛 — multipart 上传产品图。"""
    image_base64 = ""
    filename = ""
    if file is not None:
        content = await file.read()
        filename = file.filename or ""
        if len(content) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="图片不能超过 5MB")
        image_base64 = base64.b64encode(content).decode("ascii")
    result = await scan_design_patent(
        title=title,
        category=category,
        target_market=target_market,
        image_url=image_url,
        image_base64=image_base64,
        image_filename=filename,
    )
    return APIResponse(
        data=result,
        source=result.get("data_source", "mock"),
        data_timestamp=now_iso(),
    )


def _resolve_response_source(patent_is_real: bool, ai_source: str, design_result: Optional[dict]) -> str:
    sources = set()
    if patent_is_real:
        sources.add("real")
    if ai_source == "ai":
        sources.add("ai")
    if design_result:
        design_source = design_result.get("data_source")
        if design_source in {"real", "ai", "mixed"}:
            sources.add("real" if design_source == "real" else "ai" if design_source == "ai" else "mixed")
    if "mixed" in sources or (len(sources) > 1):
        return "mixed"
    if "real" in sources:
        return "real"
    if "ai" in sources:
        return "ai"
    return "mock"
