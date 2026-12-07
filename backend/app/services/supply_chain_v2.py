"""供应链估价服务 — 接入 1688/阿里供应商数据"""
import logging
import math
from typing import Optional
from app.integrations.supplier_fetcher import SupplierFetcher, AlibabaFetcher
from app.schemas.evidence import SourceType, field_evidence
from app.services.supply_chain_service import SupplyChainService as BaseSupplyService
from app.services.evidence_service import save_evidence_record
from app.services.supplier_scoring import select_best_supplier

logger = logging.getLogger(__name__)


class SupplyChainServiceV2(BaseSupplyService):
    """增强版供应链服务 — 集成 1688/阿里国际站"""

    def __init__(self):
        super().__init__()
        self.supplier_fetcher = SupplierFetcher()
        self.alibaba_fetcher = AlibabaFetcher()

    async def search_1688(self, keyword: str, filters: dict = None, force_refresh: bool = False) -> dict:
        """搜索 1688 供应商（v2.0: 优先真实爬虫数据）"""
        result = await self.supplier_fetcher.search_async(keyword, filters=filters or {}, force_refresh=force_refresh)
        return self.to_search_payload(result, "1688")

    def to_search_payload(self, result, platform: str = "1688") -> dict:
        """将 SupplySearchResult 转换为前端/API 统一响应结构。"""
        data_quality = result.data_quality or {}
        crawl_status = _normalize_crawl_status(
            getattr(result, "crawl_status", {}) or {},
            keyword=result.keyword,
            source=platform,
            total_results=result.total_results,
            result_count=len(result.suppliers),
            data_quality=data_quality,
        )
        source = supplier_search_source({
            "source": platform, "data_quality": data_quality, "crawl_status": crawl_status,
            "result_count": len(result.suppliers),
        })
        observed = source == "1688"
        source_type = SourceType.OBSERVED if observed else SourceType.SIMULATED if source == "mock" else SourceType.UNKNOWN
        suppliers = [
            {
                "name": s.name, "price_range_rmb": [s.price_min, s.price_max],
                "price_currency": s.price_unit or None,
                "price_rmb": s.price_min,  # v4.9: 兼容前端 SupplierCard
                "moq": s.moq, "rating": s.rating,
                "monthly_sales": None, "location": s.location,
                "offer_id": s.offer_id,
                "sales_volume": s.sales_volume,
                "sales_volume_basis": "unspecified" if s.sales_volume is not None else None,
                "field_evidence": {
                    "price_rmb": {**field_evidence(s.price_min, source_type, eligible=False,
                                   missing_reason="PRICE_MISSING" if s.price_min is None else None),
                                  "fact_kind": "LISTING_OBSERVATION"},
                    "moq": {**field_evidence(s.moq, source_type, eligible=False,
                             missing_reason="MOQ_MISSING" if s.moq is None else None),
                            "fact_kind": "LISTING_OBSERVATION"},
                    "monthly_sales": field_evidence(None, SourceType.UNKNOWN, missing_reason="SALES_VOLUME_BASIS_UNVERIFIED"),
                },
                "years": s.years_in_business, "years_evidence": s.years_evidence, "supports_oem": s.supports_oem,
                "supports_sample": s.supports_sample, "description": s.description,
                # v5.2: 增强字段
                "sales_amount": s.sales_amount,
                "repurchase_rate": s.repurchase_rate,
                "certifications": s.certifications,
                "is_gold_supplier": s.is_gold_supplier,
                "is_verified": s.is_verified,
                "is_factory": s.is_factory,
                # v5.3: 链接与图片
                "product_url": s.product_url,
                "image_url": s.image_url,
                "detail_images": s.detail_images,
                "price_tiers": s.price_tiers,
                "quote_evidence": s.quote_evidence,
                "specs": s.specs,
                "stock": s.stock,
                "detail_enrichment": s.detail_enrichment,
                # v5.4: 供应商店铺链接
                "supplier_store_url": s.supplier_store_url,
            }
            for s in result.suppliers
        ]
        return {
            "keyword": result.keyword,
            "platform": platform,
            "source": source,
            "total_results": result.total_results if observed else None,
            "result_count": len(suppliers),
            "captured_at": crawl_status.get("captured_at"),
            "field_evidence": {
                "total_results": field_evidence(
                    result.total_results if observed else None, source_type,
                    missing_reason="TOTAL_COUNT_UNAVAILABLE" if not observed or result.total_results is None else None,
                ),
            },
            "price_range_rmb": list(result.price_range),
            "avg_price_rmb": round(result.avg_price, 2) if result.avg_price is not None else None,
            "avg_moq": result.avg_moq,
            "avg_rating": result.avg_rating,
            "data_quality": data_quality,
            "crawl_status": crawl_status,
            "pages_fetched": getattr(result, "pages_fetched", 1) or 1,
            "snapshot_diff": getattr(result, "snapshot_diff", {}) or {},
            "quality_gate": {
                "passed": observed and data_quality.get("usable_for_recommendation") is True,
                "score": data_quality.get("score"),
                "warnings": data_quality.get("warnings", []),
            },
            "suppliers": suppliers,
            "results": suppliers,  # v4.9: 兼容前端 results 字段
        }

    def search_alibaba(self, keyword: str) -> dict:
        """搜索阿里国际站供应商"""
        result = self.alibaba_fetcher.search(keyword)
        suppliers = [
            {
                "name": s.name, "price_range_rmb": [s.price_min, s.price_max],
                "price_range_usd": [round(s.price_min * 0.14, 2), round(s.price_max * 0.14, 2)],
                "price_rmb": s.price_min,  # v4.9: 兼容前端
                "moq": s.moq, "rating": s.rating,
                "monthly_sales": s.monthly_sales, "location": s.location,
                "years": s.years_in_business, "years_evidence": s.years_evidence, "supports_oem": s.supports_oem,
            }
            for s in result.suppliers
        ]
        return {
            "keyword": result.keyword,
            "platform": "alibaba",
            "source": "alibaba",  # v4.9: 兼容前端
            "total_results": result.total_results,
            "price_range_usd": [round(p * 0.14, 2) for p in result.price_range],
            "avg_price_usd": round(result.avg_price * 0.14, 2),
            "avg_moq": result.avg_moq,
            "suppliers": suppliers,
            "results": suppliers,  # v4.9: 兼容前端
        }

    async def full_estimate(self, keyword: str, category: str, selling_price: Optional[float],
                       weight_kg: float = 0.5, dims: tuple = (8, 4, 2)) -> dict:
        """完整供应链估价：搜索供应商 + 质量评分 + 计算成本

        v5.0: 不再使用全局最低价，改为先对供应商做质量评分，
        在高可信供应商中选合理低价。
        """
        supplier_data = await self.search_1688(keyword)
        suppliers = supplier_data["suppliers"]
        data_quality = supplier_data.get("data_quality") or {}
        data_quality_score = _safe_quality_score(data_quality)
        data_quality_confidence = data_quality_score / 100
        data_quality_usable = supplier_search_source(supplier_data) == "1688"

        # A listing may support an explicitly provisional estimate only.
        screening_suppliers = [
            item for item in suppliers
            if (point := (item.get("field_evidence") or {}).get("price_rmb"))
            and (point.get("is_scoring_eligible") or (
                point.get("fact_kind") == "LISTING_OBSERVATION" and point.get("source_type") == "OBSERVED"
                and point.get("value") is not None))
            and (not item.get("price_tiers") or (item.get("quote_evidence") or {}).get("status") == "reviewable")
        ]
        best_supplier, best_scoring, all_scored = select_best_supplier(screening_suppliers) if data_quality_usable else (None, None, [])
        best_price = (best_supplier or {}).get("price_rmb")
        breakdown = None
        if best_price and selling_price is not None and selling_price > 0:
            breakdown = self.estimate_cost(category, selling_price, best_price, weight_kg, *dims)
        selection_reason = "、".join((best_scoring or {}).get("reason_codes") or [])
        cost = {
            "selling_price": breakdown.selling_price,
            "purchase_cost": breakdown.purchase_cost,
            "international_shipping": breakdown.international_shipping,
            "tariff": breakdown.tariff,
            "fba_fulfillment": breakdown.fba_fulfillment,
            "fba_storage": breakdown.fba_storage,
            "referral_fee": breakdown.referral_fee,
            "advertising": breakdown.advertising,
            "net_profit": breakdown.net_profit,
            "profit_margin": breakdown.profit_margin,
            "profit_margin_pct": breakdown.profit_margin_pct,
            "size_tier": breakdown.size_tier,
            "hs_code": breakdown.hs_code,
        } if breakdown else None

        result = {
            "supplier_search": supplier_data,
            "cost_breakdown": cost,
            "field_evidence": {
                "cost_breakdown": field_evidence(
                    cost, SourceType.INFERRED, confidence=0.5, eligible=False,
                    missing_reason=(
                        None if cost else "SELLING_PRICE_MISSING" if best_price else "NO_ELIGIBLE_SUPPLY_QUOTE"
                    ),
                ),
            },
            "price_basis": "LISTING_OBSERVATION" if best_price else None,
            "confirmed_purchase_cost": None,
            "best_purchase_price_rmb": best_price,
            "best_purchase_price_usd": round(best_price * self.RMB_TO_USD, 2) if best_price else None,
            "selected_supplier": {
                "name": best_supplier.get("name"),
                "price_rmb": best_price,
                "moq": best_supplier.get("moq"),
                "offer_id": best_supplier.get("offer_id"),
                "field_evidence": best_supplier.get("field_evidence", {}),
                "quality_score": best_scoring["quality_score"] if best_scoring else 0,
                "price_confidence": best_scoring["price_confidence"] if best_scoring else 0,
                "capital_pressure": best_scoring.get("capital_pressure", {}) if best_scoring else {},
                "effective_confidence": min(
                    best_scoring.get("selection_confidence", best_scoring.get("price_confidence", 0)) if best_scoring else 0,
                    data_quality_confidence,
                ),
                "field_coverage": best_scoring.get("field_coverage", {}) if best_scoring else {},
                "selection_status": best_scoring.get("selection_status") if best_scoring else "NO_ELIGIBLE_SUPPLIER",
                "selection_audit": best_scoring.get("selection_audit", {}) if best_scoring else {},
                "data_quality_score": data_quality_score,
                "data_quality_usable": data_quality_usable,
                "data_quality_warnings": data_quality.get("warnings", []),
                "risk_flags": best_scoring["risk_flags"] if best_scoring else [],
                "reason_codes": best_scoring["reason_codes"] if best_scoring else [],
                "selection_reason": selection_reason,
            } if best_supplier else None,
            "supplier_scoring": [
                {
                    "name": s.get("name"),
                    "price_rmb": s.get("price_rmb"),
                    "quality_score": s.get("_quality_score", 0),
                    "price_confidence": s.get("_price_confidence", 0),
                    "field_coverage": s.get("_field_coverage", {}),
                    "capital_pressure": s.get("_capital_pressure", {}),
                    "risk_flags": s.get("_risk_flags", []),
                    "reason_codes": s.get("_reason_codes", []),
                    "excluded_reason": s.get("_excluded_reason"),
                    "product_match": _supplier_product_match(keyword, s),
                }
                for s in all_scored
            ] if all_scored else [],
            "recommendation": (
                "初筛成本包含估算，请核实规格和报价后进行正式利润测算" if cost
                else "缺少可用采购报价，请补充真实供应链数据"
            ),
        }
        result["supplier_plan"] = _build_supplier_plan(keyword, all_scored, best_supplier)
        await _write_supply_chain_evidence(keyword, category, result)
        return result


def _safe_quality_score(data_quality: dict) -> float:
    try:
        score = float((data_quality or {}).get("score", 0))
        if math.isfinite(score):
            return max(0, min(100, score))
    except (TypeError, ValueError):
        pass
    return 0


def _supplier_product_match(keyword: str, supplier: dict) -> dict:
    tokens = {token for token in str(keyword or "").lower().replace("-", " ").split() if len(token) >= 2}
    specs = supplier.get("specs") or []
    if isinstance(specs, dict):
        specs = [{"name": name, "value": value} for name, value in specs.items()]
    searchable = " ".join([
        str(supplier.get("name") or ""),
        str(supplier.get("description") or ""),
        " ".join(f"{spec.get('name', '')} {spec.get('value', '')}" for spec in specs if isinstance(spec, dict)),
    ]).lower()
    matched = sorted(token for token in tokens if token in searchable)
    keyword_score = len(matched) / len(tokens) if tokens else 0
    signal_count = sum(bool(supplier.get(key)) for key in ("specs", "price_tiers", "detail_images", "description"))
    score = round(min(100, keyword_score * 70 + signal_count / 4 * 30))
    mismatches = []
    if tokens and len(matched) < len(tokens):
        mismatches.append("标题关键词未完全匹配")
    if not supplier.get("specs"):
        mismatches.append("材质/尺寸/规格待确认")
    if not supplier.get("detail_images"):
        mismatches.append("图片相似度待人工确认")
    return {
        "score": score,
        "matched_signals": matched,
        "mismatches": mismatches,
        "requires_manual_confirmation": bool(mismatches) or score < 75,
    }


def _build_supplier_plan(keyword: str, all_scored: list[dict], selected: Optional[dict]) -> dict:
    eligible = [item for item in all_scored if not item.get("_excluded_reason")]
    ranked = sorted(
        eligible,
        key=lambda item: (
            item.get("_quality_score", 0) * 0.7
            + _supplier_product_match(keyword, item)["score"] * 0.3
        ),
        reverse=True,
    )
    prices = [
        float(item.get("price_rmb"))
        for item in ranked
        if isinstance(item.get("price_rmb"), (int, float)) and item.get("price_rmb") > 0
    ]
    moqs = [
        int(item.get("moq"))
        for item in ranked
        if isinstance(item.get("moq"), (int, float)) and item.get("moq") > 0
    ]
    primary = selected or (ranked[0] if ranked else None)
    alternatives = [item for item in ranked if item.get("name") != (primary or {}).get("name")][:2]
    return {
        "primary_supplier": _compact_supplier_plan_item(primary, keyword),
        "alternative_suppliers": [_compact_supplier_plan_item(item, keyword) for item in alternatives],
        "quote_range_rmb": [round(min(prices), 2), round(max(prices), 2)] if prices else [None, None],
        "moq_range": [min(moqs), max(moqs)] if moqs else [None, None],
        "inquiry_questions": [
            "请按 MOQ、300 件和 500 件分别报价，并说明是否含税含国内运费。",
            "样品价格、样品交期和大货交期分别是多少？",
            "材质、尺寸、重量、包装尺寸和装箱数请提供实测数据。",
            "是否支持 Logo、彩盒和说明书定制？各项起订量和费用是多少？",
            "可提供哪些认证、检测报告、专利或品牌授权资料？",
        ],
        "documents_to_request": ["营业执照", "认证/检测报告", "材质说明", "包装资料", "质检标准"],
        "sample_checklist": ["外观与图片一致", "材质和尺寸实测", "功能压力测试", "包装跌落测试", "标签与说明书合规"],
        "supply_risks": _dedupe_text([
            flag
            for item in ranked[:3]
            for flag in (item.get("_risk_flags") or [])
        ]),
        "confirmations_required": ["最终阶梯价", "实际交期", "包装重量和体积", "定制费用", "认证真实性"],
    }


def _compact_supplier_plan_item(item: Optional[dict], keyword: str) -> Optional[dict]:
    if not item:
        return None
    return {
        "name": item.get("name"),
        "price_rmb": item.get("price_rmb"),
        "moq": item.get("moq"),
        "quality_score": item.get("_quality_score", 0),
        "price_confidence": item.get("_price_confidence", 0),
        "product_match": _supplier_product_match(keyword, item),
        "store_url": item.get("supplier_store_url"),
        "product_url": item.get("product_url"),
    }


def _dedupe_text(items: list[str]) -> list[str]:
    return list(dict.fromkeys(str(item) for item in items if str(item).strip()))


def _normalize_crawl_status(
    status: dict,
    keyword: str,
    source: str,
    total_results: Optional[int],
    result_count: int,
    data_quality: dict,
) -> dict:
    """补齐采集状态字段，避免旧缓存/旧爬虫响应缺字段导致前端和算法失明。"""
    status = dict(status or {})
    quality = data_quality or {}
    status.setdefault("status", "success" if result_count else "empty")
    status.setdefault("source", source)
    status.setdefault("mode", "realtime" if source == "1688" else source)
    status.setdefault("keyword", keyword)
    status.setdefault("task_id", None)
    status.setdefault("attempts", None)
    status.setdefault("max_attempts", None)
    status.setdefault("started_at", None)
    status.setdefault("finished_at", None)
    status.setdefault("error", None)
    status.setdefault("quality_score", quality.get("score"))
    status.setdefault("result_count", result_count)
    status.setdefault("total_results", total_results)
    status.setdefault("warnings", quality.get("warnings", []))
    status.setdefault("field_coverage", {
        "required": quality.get("required_coverage", {}),
        "useful": quality.get("useful_coverage", {}),
    })
    status.setdefault("usable_for_recommendation", quality.get("usable_for_recommendation"))
    status.setdefault("recoverable", status.get("status") not in {"failed", "error"})
    status.setdefault("cache_hit", False)
    status.setdefault("snapshot", False)
    status.setdefault("stale", False)
    return status


def supplier_search_source(payload: dict) -> str:
    quality = payload.get("data_quality") or {}
    crawl = payload.get("crawl_status") or {}
    sources = {payload.get("source"), crawl.get("source"), crawl.get("mode")}
    warnings = [*(quality.get("warnings") or []), *(crawl.get("warnings") or [])]
    if sources & {"mock", "simulated", "mock_fallback"} or "MOCK_DATA" in warnings:
        return "mock"
    if "missing" in sources or crawl.get("status") in {"empty", "failed", "error", "cancelled", "interrupted"}:
        return "missing"
    if quality.get("partial") is True or crawl.get("status") == "partial" or quality.get("usable_for_recommendation") is not True or (payload.get("quality_gate") or {}).get("passed") is False:
        return "low_quality"
    if payload.get("source") in {"1688", "1688_snapshot"}:
        return payload["source"]
    return "missing"


async def _write_supply_chain_evidence(keyword: str, category: str, result: dict) -> None:
    try:
        supplier_search = result.get("supplier_search") or {}
        selected = result.get("selected_supplier") or {}
        if supplier_search_source(supplier_search) not in {"1688", "1688_snapshot"} or not selected:
            return
        price_point = (selected.get("field_evidence") or {}).get("price_rmb") or {}
        if not price_point.get("is_scoring_eligible"):
            return
        await save_evidence_record(
            entity_type="keyword",
            entity_id=keyword,
            source="supply_chain.full_estimate",
            source_type=SourceType.OBSERVED.value,
            confidence=selected.get("effective_confidence") or 0,
            tags=["supply_chain", "supplier_search"],
            raw_payload={"selected_supplier": selected},
            normalized_payload={
                "evidence_type": "supply_chain",
                "keyword": keyword,
                "category": category,
                "offer_id": selected.get("offer_id"),
                "selected_supplier": selected.get("name"),
                "selected_price_rmb": price_point["value"],
                "summary": f"1688 商品挂牌价 ¥{price_point['value']}，具体规格与 MOQ 报价待核实",
            },
        )
    except Exception:
        logger.exception("Failed to write supply chain evidence to Evidence Hub")
