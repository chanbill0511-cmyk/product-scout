"""Read-time checks preserve historic records while withholding unsupported decisions."""
import re
import unicodedata

ATTRIBUTES = {"purpose", "form", "material", "size", "bundle"}
BADGE = re.compile(r"bought\s+(?:in\s+)?(?:the\s+)?(?:past|last)\s+month|购买徽标|购买人数|(?:近|过去|上)(?:一|1)?个?月.{0,10}(?:人购买|购买人数|购买.{0,12}\+)|\d[\d,.]*\s*[km万千]?\s*\+\s*(?:件|人|单|bought)|amazon[_ -]?badge", re.I)
PROXY = re.compile(r"\bbsr\b|best sellers? rank|google\s*trends|谷歌趋势|目录(?:返回|检索|商品数)|搜索结果(?:数|总量)|类目排名|评论(?:数量|总数)", re.I)


def demand_problem(record):
    obs = record.get("observations") or record
    if obs.get("metric") not in {"SEARCH_VOLUME", "UNITS_SOLD", "CONVERSION_RATE"}:
        return None
    origin = unicodedata.normalize("NFKC", str(record.get("source_reference") or record.get("reference") or ""))
    detail = unicodedata.normalize("NFKC", " ".join(str(obs.get(k) or "") for k in ("summary", "period")))
    if BADGE.search(origin + " " + detail):
        return "购买徽标仅反映单品近期购买热度，请用「Amazon 商品页观测」保留原文"
    if PROXY.search(origin) or (PROXY.search(detail) and not re.search(r"报告|report|订单|orders|SQP|POE", origin, re.I)):
        return "排名、目录数量和相对热度无法证明精确需求，请保留为定性观察"
    return None


def check_match(match):
    return set(match.get("verified_attributes") or ()) == ATTRIBUTES and len((match.get("match_reason") or "").strip()) >= 4


def review_opportunity(value):
    findings = []
    def flag(code, key, message):
        findings.append(dict(code=code, record_id=key, message=message))
    for item in value["demand_evidence"]:
        key = item.get("evidence_id")
        reason = demand_problem(item)
        if reason and item.get("is_demand_evidence"):
            item.update(is_demand_evidence=False, review_warning=reason)
            flag("demand", key, reason)
        summary = item.get("summary") or ""
        if re.search(r"成本.{0,45}(?:估算|预估|暂按|未取得|待询)|(?:估算|暂估).{0,15}成本", summary):
            flag("estimate", key, "研究备注中的成本是估算，需取得同规格书面报价")
    for concept in value["concepts"]:
        current = next((v for v in concept.get("versions", []) if v.get("version_id") == concept.get("current_version_id")), {})
        for ref in current.get("reference_snapshots", []):
            title = " ".join(str(ref.get(k) or "") for k in ("note","title","name_zh"))
            name = current.get("name") or concept.get("name") or ""
            for a,b in (("石材|硅藻|diatom","硅胶|silicone"),("竹制|bamboo","松木|pine wood"),("台面式|壁挂","抽屉内|斜插")):
                if any(re.search(x,name,re.I) and re.search(y,title,re.I) for x,y in ((a,b),(b,a))):
                    flag("benchmark",ref.get("asin"),f"方案与 {ref.get('asin')} 的材质或形态可能不同，请分组核价")
                    break
    for match in value["sourcing_matches"]:
        detail = (match.get("source_evidence") or {}).get("detail_observation") or {}
        if detail.get("display_price_cny") is not None and detail.get("display_currency") != "CNY":
            detail["legacy_unverified_amount"] = detail["display_price_cny"]
            detail["display_price_cny"] = None
            flag("currency",match.get("match_id"),"旧采集记录缺少原始币种，已隐藏人民币标价")
        if match.get("match_status") == "confirmed" and not check_match(match):
            match.update(match_status="proposed", review_warning="旧匹配需逐项核对用途、形态、材质、尺寸和套装")
            flag("match",match.get("match_id"),match["review_warning"])
        for quote in match.get("quotes", []):
            if quote.get("match_confirmed"):
                from app.services.supplier_quote import quote_admission_issues
                if quote_admission_issues(quote):
                    quote.update(match_confirmed=False,review_warning="旧报价缺少规格、数量档或书面依据，请重新核价")
                    flag("quote",quote.get("quote_id"),quote["review_warning"])
    value["evidence_review"] = findings


def candidate_review(project):
    from app.services.supplier_quote import quote_admission_issues
    sections = project.get("sections") or {}
    findings = []
    for bundle in (sections.get("market") or {}).get("demand_bundles", []):
        reason = demand_problem(bundle)
        if reason and bundle.get("data_mode") == "observed":
            findings.append(dict(code="demand",record_id=bundle.get("bundle_id"),message=reason))
    for quote in (sections.get("supply_chain") or {}).get("supplier_confirmations", []):
        if quote.get("match_confirmed") and quote_admission_issues(quote):
            findings.append(dict(code="quote",record_id=quote.get("confirmation_id"),
                                 message="历史报价缺少规格、数量档、币种或书面依据，需重新核价"))
    return findings
