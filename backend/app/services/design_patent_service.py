"""外观专利风险粗筛服务。

该服务用于选品早期风险筛查：AI 只提取外观特征和检索策略，不给法律结论；
真实放行仍需要正式 FTO / 专利律师复核。
"""
import base64
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote_plus
from typing import Any, Optional

from app.config import settings
from app.integrations.auxiliary_design_fetchers import auxiliary_design_fetcher
from app.integrations.google_patents_fetcher import google_patents_is_configured
from app.integrations.uspto_design_fetcher import uspto_design_fetcher
from app.services.ai_task_service import ai_task_service


DESIGN_PATENT_PROMPT = """你是亚马逊选品的外观专利检索助手。请只返回 JSON。
必须遵守：
1. 你只能提取外观特征、LOC/Locarno 候选分类和英文检索词，不得判断“侵权/不侵权”。
2. 如果缺少真实图片或图片无法读取，必须明确降低置信度。
3. 搜索词必须偏向外观/设计专利检索，避免只描述功能。
4. data_confidence 只能是 高/中/低。"""


LOCARNO_HINTS = {
    "electronics": [
        {"class_no": "14-03", "label": "Communications equipment, wireless devices"},
        {"class_no": "14-04", "label": "Screen displays and icons"},
    ],
    "kitchen": [
        {"class_no": "07-02", "label": "Cooking appliances, utensils and containers"},
        {"class_no": "07-06", "label": "Other table utensils"},
    ],
    "home": [
        {"class_no": "06-04", "label": "Storage furniture"},
        {"class_no": "26-05", "label": "Lighting equipment"},
    ],
    "beauty": [
        {"class_no": "28-03", "label": "Toilet articles and beauty care equipment"},
    ],
    "sports": [
        {"class_no": "21-02", "label": "Gymnastics and sports apparatus"},
    ],
    "toys": [
        {"class_no": "21-01", "label": "Games and toys"},
    ],
    "baby": [
        {"class_no": "06-06", "label": "Child seats and baby furniture"},
        {"class_no": "24-04", "label": "Medical and baby care articles"},
    ],
    "pet_supplies": [
        {"class_no": "30-99", "label": "Animal care articles"},
    ],
    "automotive": [
        {"class_no": "12-16", "label": "Vehicle parts and accessories"},
    ],
    "tools": [
        {"class_no": "08-05", "label": "Tools and implements"},
    ],
    "general": [
        {"class_no": "99-00", "label": "Miscellaneous design articles"},
    ],
}


DESIGN_STOPWORDS = {
    "with", "from", "that", "this", "your", "for", "and", "the", "set", "pack",
    "new", "best", "amazon", "product", "portable", "rechargeable",
}


async def scan_design_patent(
    title: str = "",
    category: str = "",
    target_market: str = "US",
    image_url: str = "",
    image_base64: str = "",
    image_filename: str = "",
    max_results: int = 12,
) -> dict:
    """执行外观专利粗筛。

    返回结果可直接并入风险扫描报告。未执行真实检索时，risk_gate 会保持
    NEEDS_REVIEW，避免被误读为法律放行。
    """
    title = (title or "").strip()
    category = (category or "general").strip() or "general"
    target_market = (target_market or "US").strip().upper() or "US"
    image_evidence = _build_image_evidence(image_url, image_base64, image_filename)

    if not title and not image_evidence["provided"]:
        return _needs_data_result(category, target_market, image_evidence)

    extraction = await _extract_design_features_with_ai(
        title=title,
        category=category,
        target_market=target_market,
        image_evidence=image_evidence,
    )
    queries = _build_search_queries(title, category, extraction)

    search_result = {
        "search_executed": False,
        "sources_checked": [],
        "candidates": [],
        "errors": [],
    }
    try:
        search_result = await uspto_design_fetcher.search_design_patents(
            queries=queries,
            locarno_candidates=extraction.get("locarno_candidates", []),
            max_results=max_results,
        )
    except Exception:
        search_result["errors"] = ["USPTO_DESIGN_SEARCH_FAILED"]

    auxiliary_result = await auxiliary_design_fetcher.search_all(
        queries=queries,
        target_market=target_market,
        max_results=max_results,
    )

    search_performed = bool(search_result.get("search_executed"))
    matches = [_score_design_candidate(p, extraction, title) for p in search_result.get("candidates", [])]
    matches = [m for m in matches if m["relevance"] >= 0.18]
    matches.sort(key=lambda item: item["relevance"], reverse=True)
    matches = matches[:max_results]

    return _build_result(
        title=title,
        category=category,
        target_market=target_market,
        image_evidence=image_evidence,
        extraction=extraction,
        queries=queries,
        matches=matches,
        search_performed=search_performed,
        search_meta=search_result,
        auxiliary_meta=auxiliary_result,
    )


async def _extract_design_features_with_ai(
    title: str,
    category: str,
    target_market: str,
    image_evidence: dict,
) -> dict:
    fallback = _fallback_design_features(title, category, target_market, image_evidence)
    result = await ai_task_service.run_json_task(
        task_type="design_patent_feature_extraction",
        system_prompt=DESIGN_PATENT_PROMPT,
        user_prompt=_build_feature_prompt(title, category, target_market, image_evidence),
        fallback_data=fallback,
        required_keys=["visual_features", "locarno_candidates", "search_queries"],
    )
    data = _normalize_extraction(result.get("data") or fallback, fallback)
    data["ai_meta"] = {
        "source": result.get("source"),
        "model": result.get("model"),
        "confidence": result.get("confidence"),
        "warnings": result.get("warnings", []),
    }
    return data


def _build_feature_prompt(title: str, category: str, target_market: str, image_evidence: dict) -> str:
    return f"""产品:
title: {title or '(缺失)'}
category: {category}
target_market: {target_market}
image_url: {image_evidence.get('url') or '(无)'}
image_filename: {image_evidence.get('filename') or '(无)'}
image_provided: {image_evidence.get('provided')}

请基于标题、品类、图片 URL/文件名线索提取外观专利检索策略。不要声称已经完成图片相似度或法律判断。

返回 JSON:
{{
  "visual_features": ["U-shaped neck band", "dual circular fan housings"],
  "shape_keywords": ["u shaped", "dual circular", "neck mounted"],
  "locarno_candidates": [{{"class_no": "23-04", "label": "Ventilation equipment", "reason": "wearable fan form"}}],
  "search_queries": ["wearable neck fan design", "u shaped neck fan design patent"],
  "design_around_notes": ["避免复制出风口排列和按键布局"],
  "data_confidence": "中"
}}"""


def _fallback_design_features(title: str, category: str, target_market: str, image_evidence: dict) -> dict:
    words = _meaningful_words(title)
    category_norm = _normalize_category(category)
    loc = LOCARNO_HINTS.get(category_norm, LOCARNO_HINTS["general"])
    base = " ".join(words[:4]) or category_norm.replace("_", " ")
    visual_features = []
    if base:
        visual_features.append(f"{base} product silhouette")
    if image_evidence.get("provided"):
        visual_features.append("product image provided for manual visual review")
    else:
        visual_features.append("no product image provided; visual evidence incomplete")
    return {
        "visual_features": visual_features,
        "shape_keywords": words[:6],
        "locarno_candidates": loc[:2],
        "search_queries": [
            f"{base} design patent".strip(),
            f"{base} ornamental design".strip(),
            f"{base} product appearance".strip(),
        ],
        "design_around_notes": [
            "避免直接复刻同款轮廓、开孔位置、装饰纹理和按键布局",
            "样品确认前保存供应商原创设计/授权证明",
        ],
        "data_confidence": "低" if not image_evidence.get("provided") else "中",
    }


def _normalize_extraction(data: dict, fallback: dict) -> dict:
    loc = data.get("locarno_candidates") if isinstance(data.get("locarno_candidates"), list) else []
    normalized_loc = []
    for item in loc[:5]:
        if isinstance(item, dict):
            normalized_loc.append({
                "class_no": str(item.get("class_no") or item.get("class") or ""),
                "label": str(item.get("label") or item.get("name") or ""),
                "reason": str(item.get("reason") or ""),
            })
        elif str(item).strip():
            normalized_loc.append({"class_no": str(item), "label": "", "reason": ""})
    return {
        "visual_features": _as_list(data.get("visual_features")) or fallback["visual_features"],
        "shape_keywords": _as_list(data.get("shape_keywords")) or fallback["shape_keywords"],
        "locarno_candidates": normalized_loc or fallback["locarno_candidates"],
        "search_queries": _as_list(data.get("search_queries")) or fallback["search_queries"],
        "design_around_notes": _as_list(data.get("design_around_notes")) or fallback["design_around_notes"],
        "data_confidence": str(data.get("data_confidence") or fallback["data_confidence"]),
    }


def _build_search_queries(title: str, category: str, extraction: dict) -> list[str]:
    queries: list[str] = []
    for q in extraction.get("search_queries") or []:
        if str(q).strip():
            queries.append(str(q).strip())
    title_terms = " ".join(_meaningful_words(title)[:5])
    if title_terms:
        queries.extend([
            f"{title_terms} design patent",
            f"{title_terms} ornamental design",
        ])
    for loc in extraction.get("locarno_candidates") or []:
        label = loc.get("label") if isinstance(loc, dict) else str(loc)
        if label:
            queries.append(f"{label} design patent")
    if not queries:
        queries.append(f"{_normalize_category(category)} design patent")
    return _dedupe(queries)[:8]


def _score_design_candidate(patent: dict, extraction: dict, title: str) -> dict:
    patent_text = " ".join([
        str(patent.get("title") or patent.get("patent_title") or ""),
        str(patent.get("abstract") or ""),
        str(patent.get("type") or ""),
    ]).lower()
    feature_terms = set()
    for item in (extraction.get("visual_features") or []) + (extraction.get("shape_keywords") or []) + _meaningful_words(title):
        feature_terms.update(_meaningful_words(str(item)))
    matched_terms = sorted({term for term in feature_terms if term in patent_text})[:12]
    if "relevance" in patent:
        relevance = _safe_float(patent.get("relevance"), 0.0)
    else:
        relevance = len(matched_terms) / max(len(feature_terms), 1)
        if _is_design_patent(patent):
            relevance = min(1.0, relevance + 0.18)

    score = round(max(0.0, min(1.0, relevance)) * 100, 1)
    if relevance >= 0.78:
        risk_level = "HIGH"
    elif relevance >= 0.5:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"
    patent_number = patent.get("patent_number") or patent.get("patent_id") or ""
    return {
        "patent_id": patent_number,
        "patent_number": patent_number,
        "title": patent.get("title") or patent.get("patent_title") or "",
        "assignee": patent.get("assignee") or patent.get("holder") or "",
        "date": patent.get("date") or patent.get("patent_date") or "",
        "publication_date": patent.get("date") or patent.get("patent_date") or "",
        "type": patent.get("type") or "",
        "source": patent.get("source") or "unknown",
        "source_url": patent.get("source_url") or "",
        "matched_terms": matched_terms,
        "relevance": round(max(0.0, min(1.0, relevance)), 2),
        "risk_score": score,
        "risk_level": risk_level,
        "recommendation": _candidate_recommendation(risk_level),
    }


def _build_result(
    title: str,
    category: str,
    target_market: str,
    image_evidence: dict,
    extraction: dict,
    queries: list[str],
    matches: list[dict],
    search_performed: bool,
    search_meta: dict,
    auxiliary_meta: dict,
) -> dict:
    top_score = max([_safe_float(m.get("risk_score"), 0.0) for m in matches] or [0.0])
    high_matches = [m for m in matches if m.get("risk_level") == "HIGH"]
    medium_matches = [m for m in matches if m.get("risk_level") == "MEDIUM"]

    reason_codes = []
    next_actions = [
        "保存供应商原创设计证明、授权链路和产品图版本记录",
        "对高相似外观点做 design-around：调整轮廓、开孔、按键、装饰纹理和比例",
        "正式上架前委托专利律师做 FTO 外观专利复核",
    ]
    if not search_performed:
        risk_level = "UNKNOWN"
        risk_gate = "NEEDS_REVIEW"
        reason_codes.append("DESIGN_PATENT_SEARCH_NOT_VERIFIED")
        next_actions.insert(0, "执行 USPTO/EUIPO/WIPO 外观专利真实检索，当前不能作为放行依据")
    elif high_matches:
        risk_level = "HIGH"
        risk_gate = "HIGH_RISK"
        reason_codes.append("HIGH_SIMILAR_DESIGN_PATENT")
    elif medium_matches:
        risk_level = "MEDIUM"
        risk_gate = "NEEDS_REVIEW"
        reason_codes.append("POSSIBLE_SIMILAR_DESIGN_PATENT")
    elif matches:
        risk_level = "LOW"
        risk_gate = "PASS"
        reason_codes.append("LOW_RELEVANCE_DESIGN_PATENT_MATCHES")
    else:
        risk_level = "LOW"
        risk_gate = "PASS" if search_performed else "NEEDS_REVIEW"
        reason_codes.append("NO_RELEVANT_DESIGN_PATENT_FOUND" if search_performed else "DESIGN_PATENT_SEARCH_NOT_VERIFIED")

    if not image_evidence.get("provided"):
        reason_codes.append("IMAGE_MISSING_CONFIDENCE_PENALTY")
        if risk_gate == "PASS":
            risk_gate = "NEEDS_REVIEW"
        next_actions.insert(0, "补充产品主图/六面图后重新做外观专利粗筛")

    confidence = _confidence_score(extraction.get("data_confidence"), search_performed, image_evidence.get("provided"))
    data_source = "mixed" if search_performed and extraction.get("ai_meta", {}).get("source") == "ai" else "real" if search_performed else "ai" if extraction.get("ai_meta", {}).get("source") == "ai" else "mock"
    manual_links = _manual_review_links(title, category, target_market, queries)
    auxiliary_matches = [
        _score_design_candidate(p, extraction, title)
        for p in (auxiliary_meta.get("candidates") or [])
    ][:10]
    return {
        "title": title,
        "category": category,
        "target_market": target_market,
        "design_risk_score": round(top_score, 2),
        "risk_level": risk_level,
        "risk_gate": risk_gate,
        "legal_status": "待确认" if risk_gate != "PASS" or not search_performed else "未发现明显候选，仍需正式 FTO",
        "visual_features": extraction.get("visual_features", []),
        "shape_keywords": extraction.get("shape_keywords", []),
        "locarno_candidates": extraction.get("locarno_candidates", []),
        "search_queries": queries,
        "matches": matches,
        "auxiliary_matches": auxiliary_matches,
        "sources_checked": search_meta.get("sources_checked", []) if search_performed else [],
        "source_status": {
            "uspto": "executed" if search_performed else "failed",
            "uspto_api_mode": search_meta.get("api_mode"),
            "google_patents": _provider_status(auxiliary_meta, "google_patents", _google_patents_status()),
            "wipo": _provider_status(auxiliary_meta, "wipo", _wipo_status()),
            "euipo": _provider_status(auxiliary_meta, "euipo", _euipo_status()),
            "third_party": _third_party_status(),
            "errors": _dedupe((search_meta.get("errors", []) or []) + _auxiliary_errors(auxiliary_meta)),
        },
        "auxiliary_search": auxiliary_meta,
        "manual_review_links": manual_links,
        "reason_codes": _dedupe(reason_codes),
        "next_actions": _dedupe(next_actions),
        "confidence": confidence,
        "data_source": data_source,
        "search_executed": bool(search_performed),
        "search_performed": bool(search_performed),
        "image_evidence": image_evidence,
        "ai_meta": extraction.get("ai_meta", {}),
        "disclaimer": "外观专利粗筛只用于选品前置排雷，不构成法律意见或不侵权保证。",
    }


def merge_design_patent_into_risk_payload(payload: dict, design_result: Optional[dict]) -> dict:
    """将外观专利结果合并进风险扫描 payload。"""
    if not design_result:
        return payload
    payload["design_patent"] = design_result
    dimensions = payload.setdefault("dimensions", {})
    dimensions["design_patent"] = {
        "score": design_result.get("design_risk_score", 0),
        "label": "外观专利风险",
        "detail": _design_dimension_detail(design_result),
        "status": design_result.get("legal_status"),
    }
    flags = payload.setdefault("warning_flags", [])
    for code in design_result.get("reason_codes", []):
        if code not in flags:
            flags.append(code)
    for item in design_result.get("next_actions", [])[:3]:
        payload.setdefault("action_items", []).append({
            "action": "外观专利复核",
            "priority": "HIGH" if design_result.get("risk_gate") in {"HIGH_RISK", "BLOCKED"} else "MEDIUM",
            "detail": item,
            "cost_estimate": "$1,500 - $5,000",
            "timeline": "1-4 周",
            "category": "design_patent",
        })

    payload["risk_gate"] = _max_gate(payload.get("risk_gate"), design_result.get("risk_gate"))
    design_score = _safe_float(design_result.get("design_risk_score"), 0)
    if design_result.get("risk_gate") in {"HIGH_RISK", "BLOCKED"}:
        payload["risk_score"] = round(max(_safe_float(payload.get("risk_score"), 0), design_score), 2)
    elif design_result.get("risk_gate") == "NEEDS_REVIEW" and payload.get("risk_gate") == "NEEDS_REVIEW":
        payload["risk_score"] = round(max(_safe_float(payload.get("risk_score"), 0), min(55, max(40, design_score))), 2)
    payload["risk_level"] = _risk_level_from_gate(payload.get("risk_gate"), payload.get("risk_level"))
    payload["is_blocked"] = payload.get("risk_gate") == "BLOCKED" or bool(payload.get("is_blocked"))
    return payload


def _needs_data_result(category: str, target_market: str, image_evidence: dict) -> dict:
    loc = LOCARNO_HINTS.get(_normalize_category(category), LOCARNO_HINTS["general"])
    return {
        "title": "",
        "category": category,
        "target_market": target_market,
        "design_risk_score": 0,
        "risk_level": "UNKNOWN",
        "risk_gate": "NEEDS_REVIEW",
        "legal_status": "待确认",
        "visual_features": [],
        "shape_keywords": [],
        "locarno_candidates": loc[:2],
        "search_queries": [],
        "matches": [],
        "sources_checked": [],
        "source_status": {
            "uspto": "not_executed",
            "uspto_api_mode": "not_executed",
            "google_patents": _google_patents_status(),
            "wipo": _wipo_status(),
            "euipo": _euipo_status(),
            "third_party": _third_party_status(),
            "errors": ["INSUFFICIENT_INPUT"],
        },
        "manual_review_links": _manual_review_links("", category, target_market, []),
        "reason_codes": ["NEEDS_IMAGE_OR_TITLE", "DESIGN_PATENT_SEARCH_NOT_VERIFIED"],
        "next_actions": ["输入产品标题或上传产品图后再执行外观专利粗筛", "不要将当前结果作为风险放行依据"],
        "confidence": 0.1,
        "data_source": "mock",
        "search_executed": False,
        "search_performed": False,
        "image_evidence": image_evidence,
        "ai_meta": {"source": "fallback", "confidence": 0.1, "warnings": ["INSUFFICIENT_INPUT"]},
        "disclaimer": "外观专利粗筛只用于选品前置排雷，不构成法律意见或不侵权保证。",
    }


def _build_image_evidence(image_url: str, image_base64: str, image_filename: str) -> dict:
    image_url = (image_url or "").strip()
    image_base64 = (image_base64 or "").strip()
    filename = (image_filename or "").strip()
    provided = bool(image_url or image_base64 or filename)
    digest = ""
    size = 0
    if image_base64:
        try:
            raw = base64.b64decode(image_base64.split(",", 1)[-1], validate=False)
            size = len(raw)
            digest = hashlib.sha1(raw).hexdigest()
        except Exception:
            digest = hashlib.sha1(image_base64.encode("utf-8", errors="ignore")).hexdigest()
            size = len(image_base64)
    return {
        "provided": provided,
        "url": image_url,
        "filename": filename,
        "sha1": digest,
        "size_bytes": size,
        "source": "upload" if image_base64 or filename else "url" if image_url else "none",
    }


def _has_real_patent_source(patents: list[dict]) -> bool:
    return any(p.get("source") in {"patentsview", "uspto_patentsview"} for p in patents or [])


def _is_design_patent(patent: dict) -> bool:
    text = " ".join([
        str(patent.get("type") or ""),
        str(patent.get("patent_number") or ""),
        str(patent.get("title") or ""),
    ]).lower()
    return "design" in text or bool(re.match(r"^d\d+", str(patent.get("patent_number") or "").lower()))


def _manual_review_links(title: str, category: str, target_market: str, queries: list[str]) -> list[dict]:
    query = (queries[0] if queries else " ".join(_meaningful_words(title)[:5]) or _normalize_category(category)).strip()
    encoded = quote_plus(query)
    links = [
        {
            "source": "USPTO Patent Public Search",
            "url": "https://ppubs.uspto.gov/pubwebapp/",
            "purpose": "美国外观专利官方人工复核",
            "required_for": ["US"],
        },
        {
            "source": "Google Patents",
            "url": f"https://patents.google.com/?q={encoded}",
            "purpose": "辅助复核同族、图片和引用线索；不是本系统主判定源",
            "required_for": ["US", "EU", "UK", "JP", "CA", "GLOBAL"],
        },
    ]
    market = (target_market or "US").upper()
    if market in {"EU", "DE", "FR", "IT", "ES", "UK", "GLOBAL"}:
        links.append({
            "source": "EUIPO DesignView",
            "url": "https://www.tmdn.org/tmdsview-web/welcome",
            "purpose": "欧盟/欧洲外观设计人工复核",
            "required_for": ["EU", "UK"],
        })
    if market in {"GLOBAL", "JP", "CA", "UK", "EU"}:
        links.append({
            "source": "WIPO PATENTSCOPE",
            "url": "https://patentscope.wipo.int/search/en/search.jsf",
            "purpose": "国际专利文献补充复核；不等同于完整外观设计清查",
            "required_for": ["GLOBAL", "JP", "CA", "UK", "EU"],
        })
    return links


def _google_patents_status() -> str:
    google_project = settings.GOOGLE_CLOUD_PROJECT or _local_provider_key("google_patents")
    google_enabled = bool(settings.GOOGLE_PATENTS_BIGQUERY_ENABLED and google_project)
    if google_patents_is_configured():
        return "bigquery_configured_manual_query_pending"
    if google_enabled:
        return "bigquery_missing_credentials_or_project"
    return "manual_link_only_bigquery_not_configured"


def _euipo_status() -> str:
    if settings.EUIPO_API_KEY or _local_provider_key("euipo"):
        return "api_key_configured_manual_query_pending"
    return "manual_link_only_api_not_configured"


def _wipo_status() -> str:
    if (settings.WIPO_API_USERNAME and settings.WIPO_API_PASSWORD) or _local_provider_key("wipo"):
        return "credentials_configured_manual_query_pending"
    return "manual_link_only_credentials_not_configured"


def _third_party_status() -> str:
    if settings.THIRD_PARTY_PATENT_API_KEY:
        return "configured_not_enabled_for_design_scan"
    return "not_configured"


def _provider_status(auxiliary_meta: dict, provider: str, fallback: str) -> str:
    data = ((auxiliary_meta or {}).get("providers") or {}).get(provider) or {}
    status = data.get("status")
    if data.get("search_executed"):
        return "executed"
    if status:
        return status
    return fallback


def _auxiliary_errors(auxiliary_meta: dict) -> list[str]:
    errors = []
    for data in (((auxiliary_meta or {}).get("providers") or {}).values()):
        errors.extend(data.get("errors") or [])
    return errors


def _local_provider_key(provider: str) -> str:
    from app.services.credential_store import read_credentials
    return read_credentials().get(provider, {}).get("key", "") or ""


def _candidate_recommendation(risk_level: str) -> str:
    if risk_level == "HIGH":
        return "高相似外观候选：暂停直接上架，做外观差异化和正式 FTO 复核。"
    if risk_level == "MEDIUM":
        return "可能存在相似外观：补充图片检索和设计规避方案。"
    return "低相关候选：保留记录，仍需按目标市场做正式检索。"


def _design_dimension_detail(design_result: dict) -> str:
    if not design_result.get("search_performed"):
        return "外观专利真实检索未完成，状态为待确认"
    count = len(design_result.get("matches") or [])
    return f"命中 {count} 个外观/设计专利候选，状态 {design_result.get('legal_status')}"


def _max_gate(current: str, incoming: str) -> str:
    order = {"PASS": 0, "NEEDS_REVIEW": 1, "HIGH_RISK": 2, "BLOCKED": 3}
    current = current if current in order else "PASS"
    incoming = incoming if incoming in order else "PASS"
    return current if order[current] >= order[incoming] else incoming


def _risk_level_from_gate(gate: str, fallback: str = "LOW") -> str:
    if gate == "BLOCKED":
        return "BLOCKED"
    if gate == "HIGH_RISK":
        return "HIGH"
    if gate == "NEEDS_REVIEW":
        return "MEDIUM" if fallback in {"LOW", "", None} else fallback
    return fallback or "LOW"


def _confidence_score(value: Any, search_performed: bool, image_provided: bool) -> float:
    text = str(value or "").strip().lower()
    base = 0.75 if text in {"高", "high"} else 0.55 if text in {"中", "medium"} else 0.35
    if not search_performed:
        base = min(base, 0.35)
    if not image_provided:
        base -= 0.15
    return round(max(0.1, min(0.85, base)), 2)


def _normalize_category(category: str) -> str:
    value = (category or "general").lower()
    if "kitchen" in value:
        return "kitchen"
    if "pet" in value:
        return "pet_supplies"
    if value in LOCARNO_HINTS:
        return value
    return "general"


def _meaningful_words(text: str) -> list[str]:
    words = []
    for raw in re.split(r"[^a-zA-Z0-9]+", (text or "").lower()):
        if len(raw) >= 3 and raw not in DESIGN_STOPWORDS:
            words.append(raw)
    return _dedupe(words)


def _dedupe(items: list[Any]) -> list[Any]:
    seen = set()
    out = []
    for item in items:
        key = str(item)
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _as_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
