"""数据导入 API — CSV / 手动录入 / 样例数据"""
import csv
import hashlib
import io
import json
import logging
import re
import uuid
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, Query, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Annotated, List, Optional

from app.core.cache import cache
from app.schemas.common import APIResponse, now_iso
from app.services.competition_service import CompetitionService
from app.services.competitor_evidence_store import save_competitor_evidence
from app.services.decision_run_service import build_decision_run, decision_run_store
from app.services.evidence_service import save_evidence_record
from app.api.v1.competition import (
    _format_report,
    _parse_csv_to_competitors,
    _parse_csv_to_traffic_keywords,
)
from app.core.selection_db import SelectionDatabaseError
from app.services.market_import_service import (
    MAX_BYTES, MarketImportError, market_import_store, preview_market_file,
)

logger = logging.getLogger("productscout.import")
router = APIRouter(tags=["import"])
competition_service = CompetitionService()


def _market_mapping(value: str):
    if not value:
        return None
    try:
        mapping = json.loads(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="字段映射不是有效JSON") from exc
    if not isinstance(mapping, dict):
        raise HTTPException(status_code=422, detail="字段映射须为标准字段到原列名的对象")
    return mapping


async def _market_file(file: UploadFile) -> bytes:
    content = await file.read(MAX_BYTES + 1)
    if not content or len(content) > MAX_BYTES:
        raise HTTPException(status_code=422, detail="请选择非空文件，大小最多10MB")
    return content


@router.post("/market/preview")
async def preview_market_import(
    file: UploadFile = File(...), import_type: str = Form(...), keyword: str = Form(...),
    marketplace: str = Form(default="US"), sheet_name: Optional[str] = Form(default=None),
    column_mapping: str = Form(default=""),
    data_mode: str = Form(default="unknown"), source_reference: Optional[str] = Form(default=None), amazon_report: Optional[str] = Form(default=None),
):
    content = await _market_file(file)
    try:
        result = preview_market_file(content, filename=file.filename or "report.csv", import_type=import_type,
                                     keyword=keyword, marketplace=marketplace, sheet_name=sheet_name or None,
                                     column_mapping=_market_mapping(column_mapping), data_mode=data_mode, source_reference=source_reference, amazon_report=amazon_report)
    except MarketImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return APIResponse(data=result, source="manual")


@router.post("/market")
async def commit_market_import(
    file: UploadFile = File(...), import_type: str = Form(...), keyword: str = Form(...), report_date: str = Form(...),
    marketplace: str = Form(default="US"), sheet_name: Optional[str] = Form(default=None),
    column_mapping: str = Form(default=""), display_name: Optional[str] = Form(default=None),
    data_mode: str = Form(default="unknown"), source_reference: Optional[str] = Form(default=None), amazon_report: Optional[str] = Form(default=None),
):
    content = await _market_file(file)
    try:
        result = market_import_store.commit(content, filename=file.filename or "report.csv", import_type=import_type,
                                            keyword=keyword, marketplace=marketplace, sheet_name=sheet_name or None,
                                            column_mapping=_market_mapping(column_mapping), report_date=report_date,
                                            display_name=display_name, data_mode=data_mode, source_reference=source_reference, amazon_report=amazon_report)
    except MarketImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (SelectionDatabaseError, OSError) as exc:
        raise HTTPException(status_code=503, detail="资料暂未完成归档，请稍后重试") from exc
    return APIResponse(data=result, message=result["message"], source="manual")


@router.get("/market")
async def named_market_imports(keyword: str = Query(min_length=1, max_length=200), marketplace: str = Query(default="US")):
    if marketplace.upper() != "US":
        raise HTTPException(status_code=422, detail="当前市场报告入口仅支持美国站")
    try:
        records = market_import_store.list("US", keyword)
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail="市场资料目录暂时不可用") from exc
    return APIResponse(data={"records": records}, source="manual")


@router.get("/market/{import_id}/raw")
async def download_market_original(import_id: str):
    try:
        result = market_import_store.original(import_id)
    except MarketImportError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except SelectionDatabaseError as exc:
        raise HTTPException(status_code=503, detail="市场资料目录暂时不可用") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="市场报告不存在")
    path, filename = result
    return FileResponse(path, filename=filename, media_type="application/octet-stream")


class CompetitorManualInput(BaseModel):
    """手动录入竞品"""
    asin: str = ""
    title: str = ""
    brand: str = ""
    price: float = 0.0
    rating: float = 0.0
    review_count: int = 0
    bsr_rank: Optional[int] = None
    is_amazon_brand: bool = False


REVIEW_COLUMN_MAP = {
    "asin": ["asin", "ASIN", "Asin"],
    "keyword": ["keyword", "Keyword", "关键词", "搜索词"],
    "rating": ["rating", "Rating", "评分", "星级", "stars", "Stars"],
    "title": ["title", "Title", "标题", "review_title", "Review Title"],
    "content": ["content", "Content", "评论内容", "评论", "review", "Review", "body", "Body"],
    "date": ["date", "Date", "评论日期", "时间", "review_date", "Review Date"],
    "verified": ["verified", "Verified", "是否验证购买", "verified_purchase"],
}

IMPORT_TYPE_LABELS = {
    "auto": "自动识别",
    "competition": "竞品 CSV",
    "traffic_keywords": "真实流量词 CSV",
    "reviews": "评论 CSV",
}

IMPORT_TEMPLATE_META = {
    "competition_csv": {
        "label": "竞品 SERP Top N CSV",
        "import_type": "competition",
        "purpose": "验证竞争结构、评论门槛、品牌集中度、Amazon 自营占比和价格带。",
        "required_fields": ["asin", "title", "brand", "price", "review_count", "rating"],
        "recommended_fields": ["bsr_rank", "is_amazon_brand", "seller_name", "seller_count", "is_fba"],
        "minimum_rows": 5,
        "ideal_rows": 10,
        "next_action": "导入后运行机会雷达，竞争强度会优先使用真实竞品证据。",
    },
    "traffic_keywords_csv": {
        "label": "真实流量词 CSV",
        "import_type": "traffic_keywords",
        "purpose": "验证关键词需求、ABA 排名、点击份额、转化份额和反查长尾词。",
        "required_fields": ["keyword"],
        "recommended_fields": ["search_volume", "aba_rank", "click_share", "conversion_share", "organic_rank", "asin"],
        "minimum_rows": 3,
        "ideal_rows": 20,
        "next_action": "导入后运行机会雷达，需求强度和关键词矩阵会优先使用真实流量词。",
    },
    "reviews_csv": {
        "label": "评论 CSV",
        "import_type": "reviews",
        "purpose": "提取差评痛点、情绪风险和差异化改款方向。",
        "required_fields": ["rating", "content"],
        "recommended_fields": ["asin", "keyword", "title", "date", "verified"],
        "minimum_rows": 10,
        "ideal_rows": 50,
        "next_action": "导入后运行机会雷达，产品方向会优先显示评论痛点改款建议。",
    },
}

RISK_MATERIAL_TYPES = {
    "certification": "认证/检测报告",
    "supplier_authorization": "供应商授权/资质",
    "patent_search": "专利/商标检索记录",
    "insurance": "保险/责任险",
    "qc": "样品/质检记录",
    "other": "其他资料",
}
RISK_MATERIAL_DIR = Path(__file__).resolve().parents[3] / "data" / "risk_materials"
IMPORT_ARCHIVE_DIR = Path(__file__).resolve().parents[3] / "data" / "import_archives"


@router.post("/competitors/csv")
async def import_competitors_csv(file: UploadFile = File(...)):
    """从 CSV 导入竞品列表
    
    CSV 格式: asin,title,brand,price,rating,review_count,bsr_rank,is_amazon_brand
    """
    content = await file.read()
    archive = _archive_import_file(
        content,
        filename=file.filename or "import.csv",
        import_type="competition",
        keyword="",
    )
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    
    competitors = []
    errors = []
    for row_num, row in enumerate(reader, start=2):
        try:
            competitors.append({
                "asin": row.get("asin", "").strip(),
                "title": row.get("title", "").strip(),
                "brand": row.get("brand", "").strip(),
                "price": float(row.get("price", 0) or 0),
                "rating": float(row.get("rating", 0) or 0),
                "review_count": int(row.get("review_count", 0) or 0),
                "bsr_rank": int(row["bsr_rank"]) if row.get("bsr_rank") else None,
                "is_amazon_brand": row.get("is_amazon_brand", "").lower() in ("true", "1", "yes"),
            })
        except (ValueError, KeyError) as e:
            errors.append(f"行 {row_num}: {e}")
    
    return APIResponse(data={
        "competitors": competitors,
        "total": len(competitors),
        "errors": errors,
        "data_source": "manual",
        "confidence": 0.85,  # CSV 手动录入，不给满置信度
        "raw_archive": archive,
    }, source="manual", data_timestamp=now_iso())


@router.post("/competitors/manual")
async def import_competitors_manual(competitors: List[CompetitorManualInput]):
    """手动录入竞品列表"""
    result = [c.model_dump() for c in competitors]
    return APIResponse(data={
        "competitors": result,
        "total": len(result),
        "data_source": "manual",
        "confidence": 0.85,
    }, source="manual", data_timestamp=now_iso())


@router.post("/center/csv")
async def import_center_csv(
    file: UploadFile = File(..., description="CSV 文件"),
    keyword: str = Form(default="", description="关键词，用于写入关键词级证据"),
    asin: str = Form(default="", description="ASIN，用于评论或 ASIN 级证据"),
    import_type: str = Form(default="auto", description="auto / competition / traffic_keywords / reviews"),
    top_n: int = Form(default=10, ge=3, le=30),
    platform: Annotated[str, Form(pattern=r"^[A-Za-z0-9_-]{1,30}$")] = "amazon",
    marketplace: Annotated[str, Form(pattern=r"^[A-Za-z0-9_-]{0,20}$")] = "",
):
    """统一数据导入中心。

    覆盖三类核心选品证据：
    - 竞品结构 CSV：写入 competition_structure
    - 真实流量词 CSV：写入 traffic_keywords
    - 评论 CSV：写入 review_signals
    """
    content = await file.read()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = content.decode("gbk")
        except Exception:
            return APIResponse(success=False, message="无法解析文件编码，请使用 UTF-8 或 GBK 编码")

    import_type = (import_type or "auto").strip()
    if import_type not in IMPORT_TYPE_LABELS:
        return APIResponse(success=False, message="import_type 仅支持 auto / competition / traffic_keywords / reviews")

    keyword_norm = _clean_text(keyword)
    marketplace = marketplace.strip().upper()
    platform = platform.strip().lower() if marketplace else ""
    asin_norm = _clean_text(asin).upper()
    archive = _archive_import_file(
        content,
        filename=file.filename or "import.csv",
        import_type=import_type,
        keyword=keyword_norm,
    )
    field_validation = _inspect_csv_fields(text)
    warnings: list[str] = []
    detected_types: list[str] = []
    result: dict = {
        "filename": file.filename,
        "raw_archive": archive,
        "import_type": import_type,
        "import_type_label": IMPORT_TYPE_LABELS.get(import_type, import_type),
        "keyword": keyword_norm,
        "platform": platform,
        "marketplace": marketplace,
        "asin": asin_norm,
        "detected_types": detected_types,
        "field_validation": field_validation,
        "warnings": warnings,
        "validation_summary": {},
        "evidence_records": [],
        "decision_run": None,
        "next_actions": [],
        "opportunity_radar_url": f"/api/v1/opportunity/radar",
        "competition": None,
        "traffic_keywords": None,
        "reviews": None,
    }

    if import_type in {"auto", "competition", "traffic_keywords"}:
        competitors, comp_warnings = _parse_csv_to_competitors(text)
        traffic_keywords, traffic_warnings = _parse_csv_to_traffic_keywords(text)
        if import_type == "competition":
            warnings.extend(comp_warnings)
        elif import_type == "traffic_keywords":
            warnings.extend(traffic_warnings)
        elif not competitors and not traffic_keywords:
            warnings.extend(comp_warnings)
            warnings.extend(traffic_warnings)
        if competitors and import_type in {"auto", "competition"}:
            if import_type == "auto":
                warnings.extend(comp_warnings)
                if traffic_keywords:
                    warnings.extend(traffic_warnings)
            if not keyword_norm:
                return APIResponse(success=False, message="导入竞品 CSV 必须填写关键词", data=result)
            report = competition_service.analyze_competitors(keyword_norm, competitors, top_n)
            evidence = await save_competitor_evidence(
                keyword=keyword_norm,
                report=report,
                competitors=competitors,
                traffic_keywords=traffic_keywords,
                warnings=warnings,
                source="import_center.csv",
                platform=platform,
                marketplace=marketplace,
                top_n=top_n,
            )
            detected_types.append("competition")
            if traffic_keywords:
                detected_types.append("traffic_keywords")
            result["competition"] = {
                **_format_report(report),
                "import_count": len(competitors),
                "parsed_competitors": [
                    {
                        "asin": c.asin,
                        "title": c.title,
                        "brand": c.brand,
                        "price": c.price,
                        "rating": c.rating,
                        "review_count": c.review_count,
                    }
                    for c in competitors[:top_n]
                ],
            }
            result["traffic_keywords"] = {
                "count": len(traffic_keywords),
                "items": traffic_keywords[:50],
            }
            result["evidence_records"].append({
                "type": "competition_bundle",
                "keyword": keyword_norm,
                "source": evidence.get("source"),
                "saved_at": evidence.get("saved_at"),
            })
        elif traffic_keywords and import_type in {"auto", "traffic_keywords"}:
            if import_type == "auto":
                warnings.extend(traffic_warnings)
            if not keyword_norm:
                return APIResponse(success=False, message="导入流量词 CSV 必须填写关键词", data=result)
            empty_report = competition_service.analyze_competitors(keyword_norm, [], top_n)
            evidence = await save_competitor_evidence(
                keyword=keyword_norm,
                report=empty_report,
                competitors=[],
                traffic_keywords=traffic_keywords,
                warnings=warnings,
                source="import_center.csv",
                platform=platform,
                marketplace=marketplace,
                top_n=top_n,
            )
            detected_types.append("traffic_keywords")
            result["traffic_keywords"] = {
                "count": len(traffic_keywords),
                "items": traffic_keywords[:50],
            }
            result["evidence_records"].append({
                "type": "traffic_keywords",
                "keyword": keyword_norm,
                "source": evidence.get("source"),
                "saved_at": evidence.get("saved_at"),
            })

    if import_type in {"auto", "reviews"} and not detected_types:
        reviews, review_warnings = _parse_csv_to_reviews(text)
        if reviews:
            warnings = review_warnings
            review_result = await _save_review_import_evidence(
                keyword=keyword_norm,
                asin=asin_norm or _first_review_asin(reviews),
                reviews=reviews,
                filename=file.filename or "",
                platform=platform,
                marketplace=marketplace,
            )
            detected_types.append("reviews")
            result["reviews"] = review_result["summary"]
            result["evidence_records"].append(review_result["evidence"])

    if not detected_types:
        result["validation_summary"] = _build_validation_summary(
            field_validation,
            import_type=import_type,
            detected_types=detected_types,
            row_counts={},
            warnings=warnings,
        )
        result["next_actions"] = _import_next_actions(result)
        result["warnings"] = _dedupe(warnings or ["未识别到可导入的数据类型"])
        decision_run = _record_import_decision_run(result)
        if decision_run:
            result["decision_run"] = {
                "run_id": decision_run["run_id"],
                "created_at": decision_run["created_at"],
                "entrypoint": decision_run["entrypoint"],
                "decision": decision_run["decision"],
                "confidence": decision_run["confidence"],
            }
        return APIResponse(
            success=False,
            message="未识别到竞品、流量词或评论数据，请检查模板字段",
            data=result,
        )

    result["warnings"] = _dedupe(warnings)
    row_counts = {
        "competition": (result.get("competition") or {}).get("import_count", 0),
        "traffic_keywords": (result.get("traffic_keywords") or {}).get("count", 0),
        "reviews": (result.get("reviews") or {}).get("review_count", 0),
    }
    result["validation_summary"] = _build_validation_summary(
        field_validation,
        import_type=import_type,
        detected_types=detected_types,
        row_counts=row_counts,
        warnings=result["warnings"],
    )
    result["next_actions"] = _import_next_actions(result)
    await _invalidate_selection_caches(keyword_norm)
    decision_run = _record_import_decision_run(result)
    if decision_run:
        result["decision_run"] = {
            "run_id": decision_run["run_id"],
            "created_at": decision_run["created_at"],
            "entrypoint": decision_run["entrypoint"],
            "decision": decision_run["decision"],
            "confidence": decision_run["confidence"],
        }
    return APIResponse(data=result, source="real", data_timestamp=now_iso())


@router.post("/center/risk-material")
async def import_risk_material(
    file: UploadFile = File(..., description="风险资料文件"),
    keyword: str = Form(default=""),
    asin: str = Form(default=""),
    material_type: str = Form(default="other"),
    target_market: str = Form(default="US"),
    notes: str = Form(default=""),
):
    """上传风险/合规资料并写入 Evidence Hub。"""
    material_type = (material_type or "other").strip()
    if material_type not in RISK_MATERIAL_TYPES:
        return APIResponse(success=False, message=f"material_type 仅支持: {', '.join(RISK_MATERIAL_TYPES)}")
    keyword_norm = _clean_text(keyword)
    asin_norm = _clean_text(asin).upper()
    if not keyword_norm and not asin_norm:
        return APIResponse(success=False, message="上传风险资料必须填写关键词或 ASIN")

    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        return APIResponse(success=False, message="资料文件不能超过 10MB")
    safe_name = _safe_filename(file.filename or "risk_material")
    material_id = str(uuid.uuid4())
    stored_name = f"{material_id}_{safe_name}"
    RISK_MATERIAL_DIR.mkdir(parents=True, exist_ok=True)
    stored_path = RISK_MATERIAL_DIR / stored_name
    stored_path.write_bytes(content)

    entity_type = "keyword" if keyword_norm else "asin"
    entity_id = keyword_norm or asin_norm
    evidence = await save_evidence_record(
        entity_type=entity_type,
        entity_id=entity_id,
        source="import_center.risk_material",
        source_type="manual",
        confidence=0.85,
        tags=["risk_material", material_type, "risk_package"],
        raw_payload={
            "material_id": material_id,
            "filename": file.filename,
            "stored_path": str(stored_path),
            "content_type": file.content_type,
            "size_bytes": len(content),
            "keyword": keyword_norm,
            "asin": asin_norm,
            "material_type": material_type,
            "target_market": target_market,
            "notes": notes,
        },
        normalized_payload={
            "evidence_type": "risk_material",
            "material_id": material_id,
            "material_type": material_type,
            "material_label": RISK_MATERIAL_TYPES[material_type],
            "filename": file.filename,
            "stored_path": str(stored_path),
            "size_bytes": len(content),
            "target_market": target_market,
            "notes": notes,
            "summary": f"{RISK_MATERIAL_TYPES[material_type]}：{file.filename}",
        },
    )
    return APIResponse(
        data={
            "material_id": material_id,
            "record_id": evidence.get("record_id"),
            "entity_type": entity_type,
            "entity_id": entity_id,
            "material_type": material_type,
            "material_label": RISK_MATERIAL_TYPES[material_type],
            "filename": file.filename,
            "size_bytes": len(content),
        },
        source="real",
        data_timestamp=now_iso(),
        message="风险资料已上传并写入证据账本",
    )


@router.get("/sample-data")
async def get_sample_data(
    category: str = Query("kitchen", description="品类")
):
    """获取样例数据 — 用于快速体验
    
    样例数据标记为 mock，confidence=0.3，明确告知用户这是模拟数据。
    """
    samples = {
        "kitchen": [
            {"asin": "B0SAMPLE01", "title": "Silicone Spatula Set", "brand": "KitchenPro", "price": 15.99, "rating": 4.5, "review_count": 3200, "bsr_rank": 150, "is_amazon_brand": False},
            {"asin": "B0SAMPLE02", "title": "Stainless Steel Mixing Bowls", "brand": "HomeChef", "price": 29.99, "rating": 4.3, "review_count": 1800, "bsr_rank": 300, "is_amazon_brand": False},
            {"asin": "B0SAMPLE03", "title": "Digital Kitchen Scale", "brand": "Amazon Basics", "price": 12.99, "rating": 4.6, "review_count": 8500, "bsr_rank": 50, "is_amazon_brand": True},
        ],
        "electronics": [
            {"asin": "B0SAMPLE04", "title": "Wireless Earbuds", "brand": "SoundMax", "price": 39.99, "rating": 4.2, "review_count": 5200, "bsr_rank": 200, "is_amazon_brand": False},
            {"asin": "B0SAMPLE05", "title": "USB-C Hub", "brand": "TechLink", "price": 24.99, "rating": 4.4, "review_count": 2800, "bsr_rank": 350, "is_amazon_brand": False},
        ],
    }
    
    data = samples.get(category, samples["kitchen"])
    return APIResponse(data={
        "competitors": data,
        "total": len(data),
        "data_source": "mock",
        "confidence": 0.3,
        "warning": "这是模拟样例数据，不代表真实市场情况。请导入真实竞品数据以获得准确分析。",
    }, source="mock", data_timestamp=now_iso())


@router.get("/center/templates")
async def import_center_templates():
    """统一导入模板。"""
    return APIResponse(data={
        "competition_csv": "asin,title,brand,price,review_count,rating,bsr_rank,is_amazon_brand\nB0EXAMPLE1,Slow Feeder Dog Bowl,Brand A,18.99,1200,4.5,1200,false\nB0EXAMPLE2,Non Slip Pet Bowl,Brand B,22.99,430,4.3,2400,false\n",
        "traffic_keywords_csv": "Keyword,Search Volume,ABA Rank,Click Share,Conversion Share,Organic Rank,ASIN\nslow feeder dog bowl,8200,1200,18%,11%,8,B0EXAMPLE1\npuzzle dog bowl insert,1800,4500,8%,4%,12,B0EXAMPLE2\n",
        "reviews_csv": "asin,rating,title,content,date,verified\nB0EXAMPLE1,2,Broke quickly,Motor stopped working after one week,2026-01-05,true\nB0EXAMPLE1,5,Great value,Easy to use and good quality,2026-01-08,true\n",
        "template_meta": IMPORT_TEMPLATE_META,
    }, source="real", data_timestamp=now_iso())


def _inspect_csv_fields(content: str) -> dict:
    reader = csv.DictReader(io.StringIO(content))
    fieldnames = [str(f or "").strip() for f in (reader.fieldnames or [])]
    rows = list(reader)
    recognized = {
        "competition": _recognized_fields(fieldnames, {
            "asin": ["asin", "ASIN", "Asin"],
            "title": ["title", "Title", "标题", "产品名称", "商品名称"],
            "brand": ["brand", "Brand", "品牌"],
            "price": ["price", "Price", "价格", "售价", "USD"],
            "review_count": ["review_count", "review", "reviews", "评论数", "评论", "Review Count"],
            "rating": ["rating", "Rating", "评分", "星级"],
        }),
        "traffic_keywords": _recognized_fields(fieldnames, {
            "keyword": ["keyword", "Keyword", "关键词", "搜索词", "流量词", "search_term", "Search Term"],
            "search_volume": ["search_volume", "Search Volume", "月搜索量", "搜索量", "搜索热度", "volume"],
            "click_share": ["click_share", "Click Share", "点击份额", "点击占比"],
            "conversion_share": ["conversion_share", "Conversion Share", "转化份额", "转化占比", "购买份额"],
        }),
        "reviews": _recognized_fields(fieldnames, REVIEW_COLUMN_MAP),
    }
    return {
        "columns": fieldnames,
        "row_count": len(rows),
        "recognized": recognized,
        "validation_by_type": {
            key: _validate_template_fields(key, recognized.get(key, {}), len(rows))
            for key in ("competition", "traffic_keywords", "reviews")
        },
        "requirements": {
            "competition": ["asin", "title", "brand", "price", "review_count", "rating"],
            "traffic_keywords": ["keyword + 任一真实流量指标"],
            "reviews": ["rating", "content"],
        },
    }


def _recognized_fields(fieldnames: list[str], mapping: dict[str, list[str]]) -> dict:
    result = {}
    for target, aliases in mapping.items():
        for field in fieldnames:
            if field in aliases:
                result[target] = field
                break
    return result


def _validate_template_fields(template_key: str, recognized: dict, row_count: int) -> dict:
    meta_key = f"{template_key}_csv" if not template_key.endswith("_csv") else template_key
    meta = IMPORT_TEMPLATE_META.get(meta_key, {})
    required = meta.get("required_fields", [])
    recommended = meta.get("recommended_fields", [])
    missing_required = [field for field in required if field not in recognized]
    missing_recommended = [field for field in recommended if field not in recognized]
    minimum_rows = int(meta.get("minimum_rows", 1) or 1)
    score = 100
    if missing_required:
        score -= 55
    score -= min(25, len(missing_recommended) * 4)
    if row_count < minimum_rows:
        score -= 15
    score = max(0, min(100, score))
    status = "pass" if not missing_required and row_count >= minimum_rows else "warning" if not missing_required else "fail"
    return {
        "status": status,
        "score": score,
        "matched_required": [field for field in required if field in recognized],
        "missing_required": missing_required,
        "matched_recommended": [field for field in recommended if field in recognized],
        "missing_recommended": missing_recommended,
        "row_count": row_count,
        "minimum_rows": minimum_rows,
        "ideal_rows": meta.get("ideal_rows"),
        "next_action": meta.get("next_action"),
    }


def _build_validation_summary(
    field_validation: dict,
    *,
    import_type: str,
    detected_types: list[str],
    row_counts: dict,
    warnings: list[str],
) -> dict:
    validation_by_type = field_validation.get("validation_by_type") or {}
    selected_types = detected_types or ([import_type] if import_type != "auto" else [])
    type_summaries = {}
    for item in selected_types:
        if item not in validation_by_type:
            continue
        summary = dict(validation_by_type[item])
        if item in row_counts:
            summary["parsed_rows"] = row_counts.get(item, 0)
        type_summaries[item] = summary

    if detected_types:
        status = "pass"
        if warnings or any((v.get("score", 0) < 80) for v in type_summaries.values()):
            status = "warning"
    else:
        status = "fail"

    return {
        "status": status,
        "detected_types": detected_types,
        "type_summaries": type_summaries,
        "row_count": field_validation.get("row_count", 0),
        "warning_count": len(warnings or []),
        "ready_for_radar": bool(detected_types and any(t in detected_types for t in ("competition", "traffic_keywords", "reviews"))),
    }


def _import_next_actions(result: dict) -> list[str]:
    actions = []
    detected = set(result.get("detected_types") or [])
    keyword = result.get("keyword") or ""
    if "competition" in detected or "traffic_keywords" in detected or "reviews" in detected:
        actions.append(f"运行机会雷达，关键词使用「{keyword}」" if keyword else "填写关键词后运行机会雷达")
    if "competition" not in detected:
        actions.append("导入 SERP Top 10/20 竞品 CSV，补齐竞争结构")
    if "traffic_keywords" not in detected:
        actions.append("导入真实流量词 CSV，补齐搜索量、点击份额和转化份额")
    if "reviews" not in detected:
        actions.append("导入评论 CSV，提取差评痛点和差异化方向")
    actions.append("完成供应链和风险扫描后再生成最终选品建议")
    return _dedupe(actions)[:6]


async def _invalidate_selection_caches(keyword: str) -> None:
    if not keyword:
        return
    keyword_norm = _clean_text(keyword).lower()
    try:
        await cache.delete_pattern(f"niche:score:{keyword_norm}:*")
        await cache.delete_pattern(f"niche:discover:{keyword_norm}:*")
        await cache.delete_pattern(f"opportunity:radar:{keyword_norm}:*")
    except Exception:
        logger.exception("Failed to invalidate selection caches after import")


def _record_import_decision_run(result: dict) -> Optional[dict]:
    keyword = result.get("keyword") or ""
    detected = result.get("detected_types") or []
    if not keyword and not result.get("asin"):
        return None
    confidence = _import_confidence(result)
    decision = "EVIDENCE_IMPORTED" if detected else "NEEDS_DATA"
    record = build_decision_run(
        entrypoint="data_import_center",
        keyword=keyword or result.get("asin"),
        category="general",
        target_market="US",
        decision=decision,
        decision_label="证据已导入" if detected else "待补数据",
        headline=_import_headline(result),
        confidence=confidence,
        evidence_summary={
            "status": "present" if detected else "missing",
            "record_count": len(result.get("evidence_records") or []),
            "real_record_count": len(result.get("evidence_records") or []),
            "average_confidence": confidence,
            "tags": detected,
        },
        evidence_record_ids=[
            str(item.get("record_id"))
            for item in (result.get("evidence_records") or [])
            if item.get("record_id")
        ],
        missing_data=_import_missing_data(result),
        next_actions=result.get("next_actions") or [],
        reason_codes=result.get("warnings") or [],
        request_params={
            "filename": result.get("filename"),
            "import_type": result.get("import_type"),
            "detected_types": detected,
        },
        module_summaries={
            "import": {
                "detected_types": detected,
                "validation_summary": result.get("validation_summary") or {},
                "competition": result.get("competition"),
                "traffic_keywords": result.get("traffic_keywords"),
                "reviews": result.get("reviews"),
            }
        },
        source_payload={
            "field_validation": result.get("field_validation") or {},
            "evidence_records": result.get("evidence_records") or [],
        },
    )
    return decision_run_store.append(record)


def _import_headline(result: dict) -> str:
    detected = result.get("detected_types") or []
    if not detected:
        return "未识别到可用选品证据，请检查模板字段。"
    labels = [IMPORT_TYPE_LABELS.get(item, item) for item in detected]
    return f"已导入 {'、'.join(labels)}，可用于机会雷达复评。"


def _import_missing_data(result: dict) -> list[str]:
    detected = set(result.get("detected_types") or [])
    missing = []
    if "competition" not in detected:
        missing.append("真实竞品结构")
    if "traffic_keywords" not in detected:
        missing.append("真实流量词")
    if "reviews" not in detected:
        missing.append("评论痛点")
    return missing


def _import_confidence(result: dict) -> float:
    values = []
    validation = result.get("validation_summary") or {}
    for item in (validation.get("type_summaries") or {}).values():
        values.append((item.get("score") or 0) / 100)
    if result.get("competition"):
        values.append(float(result["competition"].get("confidence") or 0.75))
    if result.get("traffic_keywords"):
        values.append(0.9)
    if result.get("reviews"):
        count = int(result["reviews"].get("review_count") or 0)
        values.append(_review_confidence(count))
    if not values:
        return 0.0
    return round(max(0.0, min(1.0, sum(values) / len(values))), 3)


def _parse_csv_to_reviews(content: str) -> tuple[list[dict], list[str]]:
    warnings = []
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        return [], ["CSV 文件为空或无表头"]
    col_map = {}
    for csv_col in reader.fieldnames:
        stripped = csv_col.strip()
        for target, aliases in REVIEW_COLUMN_MAP.items():
            if stripped in aliases:
                col_map[target] = csv_col
                break
    if "rating" not in col_map or "content" not in col_map:
        return [], ["评论 CSV 缺少必要列 rating/content"]
    reviews = []
    for row_num, row in enumerate(reader, start=2):
        rating = _safe_float(row.get(col_map["rating"]))
        content_text = str(row.get(col_map["content"], "") or "").strip()
        if rating is None or not content_text:
            warnings.append(f"第 {row_num} 行: rating/content 无效，已跳过")
            continue
        reviews.append({
            "asin": str(row.get(col_map.get("asin", ""), "") or "").strip(),
            "keyword": _clean_text(row.get(col_map.get("keyword", ""), "")),
            "rating": max(1, min(5, rating)),
            "title": str(row.get(col_map.get("title", ""), "") or "").strip(),
            "content": content_text,
            "date": str(row.get(col_map.get("date", ""), "") or "").strip(),
            "verified": _parse_bool(row.get(col_map.get("verified", ""), "")),
            "row_number": row_num,
        })
    return reviews[:1000], warnings


async def _save_review_import_evidence(
    keyword: str, asin: str, reviews: list[dict], filename: str, *, platform: str = "", marketplace: str = "",
) -> dict:
    summary = _review_summary(reviews)
    entity_type = "keyword" if keyword else "asin"
    entity_id = keyword or asin or "unknown"
    evidence = await save_evidence_record(
        entity_type=entity_type,
        entity_id=entity_id,
        source="import_center.review_csv",
        source_type="real_csv",
        confidence=_review_confidence(len(reviews)),
        tags=["reviews", "review_signals", "customer_painpoints"],
        raw_payload={
            "filename": filename,
            "asin": asin,
            "keyword": keyword,
            "reviews": reviews[:200],
        },
        normalized_payload={
            "evidence_type": "review_signals",
            "platform": platform,
            "marketplace": marketplace,
            "keyword": keyword,
            "asin": asin,
            **summary,
            "summary": (
                f"评论 {summary['review_count']} 条，均分 {summary['average_rating']}，"
                f"负面 {summary['negative_pct']}%"
            ),
        },
    )
    return {
        "summary": summary,
        "evidence": {
            "type": "review_signals",
            "entity_type": entity_type,
            "entity_id": entity_id,
            "record_id": evidence.get("record_id"),
        },
    }


def _review_summary(reviews: list[dict]) -> dict:
    total = len(reviews)
    ratings = [float(r.get("rating") or 0) for r in reviews]
    positive = len([r for r in ratings if r >= 4])
    negative = len([r for r in ratings if r <= 2])
    neutral = max(0, total - positive - negative)
    negative_reviews = [r for r in reviews if float(r.get("rating") or 0) <= 2]
    top_terms = _simple_review_terms(negative_reviews)
    return {
        "review_count": total,
        "average_rating": round(sum(ratings) / total, 2) if total else 0,
        "positive_count": positive,
        "neutral_count": neutral,
        "negative_count": negative,
        "negative_pct": round(negative / total * 100, 1) if total else 0,
        "top_negative_terms": top_terms,
        "sentiment_risk": "HIGH" if total and negative / total >= 0.35 else "MEDIUM" if total and negative / total >= 0.18 else "LOW",
    }


def _simple_review_terms(reviews: list[dict]) -> list[dict]:
    stopwords = {"the", "and", "for", "this", "that", "with", "very", "after", "from", "have", "was", "were", "产品", "一个"}
    counts: dict[str, int] = {}
    for review in reviews:
        text = f"{review.get('title', '')} {review.get('content', '')}".lower()
        for token in text.replace(".", " ").replace(",", " ").replace("!", " ").split():
            token = token.strip("()[]{}:;\"'").strip()
            if len(token) < 3 or token in stopwords:
                continue
            counts[token] = counts.get(token, 0) + 1
    return [
        {"term": term, "count": count}
        for term, count in sorted(counts.items(), key=lambda item: item[1], reverse=True)[:10]
    ]


def _review_confidence(count: int) -> float:
    if count >= 100:
        return 0.85
    if count >= 30:
        return 0.75
    if count >= 10:
        return 0.6
    return 0.45


def _first_review_asin(reviews: list[dict]) -> str:
    for review in reviews:
        asin = str(review.get("asin") or "").strip().upper()
        if asin:
            return asin
    return ""


def _safe_float(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _parse_bool(value) -> bool:
    return str(value or "").strip().lower() in {"true", "1", "yes", "y", "是", "verified"}


def _clean_text(value) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _dedupe(items: list[str]) -> list[str]:
    result = []
    seen = set()
    for item in items:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _archive_import_file(content: bytes, *, filename: str, import_type: str, keyword: str) -> dict:
    archive_id = str(uuid.uuid4())
    safe_name = _safe_filename(filename)
    digest = hashlib.sha256(content).hexdigest()
    IMPORT_ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    stored_path = IMPORT_ARCHIVE_DIR / f"{archive_id}_{safe_name}"
    stored_path.write_bytes(content)
    return {
        "archive_id": archive_id,
        "filename": filename,
        "stored_path": str(stored_path),
        "sha256": digest,
        "size_bytes": len(content),
        "import_type": import_type,
        "keyword": _clean_text(keyword),
        "captured_at": now_iso(),
    }


def _safe_filename(filename: str) -> str:
    name = str(filename or "file").strip().replace("/", "_").replace("\\", "_")
    name = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", name)
    return name[:160] or "file"
