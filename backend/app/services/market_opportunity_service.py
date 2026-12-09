"""US market opportunities: references, immutable concepts and sourcing records.

No external calls. Official research is attached by the bounded job service;
recording an opportunity never upgrades a candidate's decision eligibility.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re
import unicodedata
import uuid
from urllib.parse import urlsplit
from app.core.selection_db import PURGED_SELECTION, SelectionDB, RevisionConflict, SelectionDatabaseError
from app.services.opportunity_decision import build_opportunity_decision
from app.services.opportunity_follow_up import FollowUpWrite, defaults, elapsed_changes, record_system, record_written_state
from app.services.opportunity_concept_analysis import build_feedback_hypotheses

from app.services.product_presentation import opportunity_presentation, reference_images

OPPORTUNITIES = "market_opportunities"
OPPORTUNITY_REQUESTS = "market_opportunity_requests"
SCHEMA = "market_opportunity.v1"
CATALOG_DISCOVERIES = "opportunity_catalog_discoveries"


class OpportunityError(ValueError):
    def __init__(self, code, message, status_code=422, **details):
        super().__init__(message)
        self.code, self.status_code = code, status_code
        self.details = details


def _cloud_review_evidence(tx, owner, scope, selected, choices):
    from app.services.cloud_review_reports import RESULTS

    output = {}
    eligible = {item["asin"] for item in selected}
    for choice in choices:
        row = tx.get(RESULTS, choice["report_id"])
        report = row.payload if row else {}
        subject = report.get("subject") or {}
        if (not owner or report.get("owner") != owner or subject.get("asin") not in eligible
                or any(subject.get(key) != scope[key] for key in ("opportunity_id", "marketplace", "scope_version"))):
            raise OpportunityError("INVALID_CLOUD_REVIEW_EVIDENCE", "评论报告须来自此机会、当前范围及方案选中的参考商品", 409)
        finding = next((item for item in report["findings"] if item["id"] == choice["finding_id"]), None)
        if not finding:
            raise OpportunityError("INVALID_CLOUD_REVIEW_FINDING", "报告中没有此洞察", 422)
        output[(choice["report_id"], choice["finding_id"])] = {
            **choice, "asin": subject["asin"], "title": finding["title"], "action": finding["action"],
            "support": finding["support"], "counter": finding["counter"], "observed_at": report["created_at"],
        }
    return list(output.values())


def _now():
    return datetime.now(timezone.utc).isoformat()


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _key(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def check_quote_supplier(match, quote):
    if not quote or not quote.get("match_confirmed"):
        return
    reference = str(quote.get("quote_reference") or "").strip()
    if reference.startswith("1688 商品详情 ") and " · 采集 " in reference:
        raise OpportunityError("QUOTE_REFERENCE_REQUIRED", "请提供实际供应商报价依据，不能直接确认自动带入的详情记录")
    supplier = _key(match.get("supplier_name"))
    if supplier and supplier != _key(quote.get("supplier_name")):
        raise OpportunityError("QUOTE_SUPPLIER_MISMATCH", "已核对报价的供应商须与货源一致，请为其他供应商另建货源")


def opportunity_research_scope(opportunity):
    return {"opportunity_id": opportunity["opportunity_id"], "marketplace": "US",
            "keyword": _key(opportunity["keyword"]), "category": _key(opportunity.get("category") or "general"),
            "scope_version": opportunity.get("scope_version", 1)}


def find_concept_version(opportunity, version_id):
    return next((version for concept in opportunity.get("concepts", []) for version in concept.get("versions", [])
                 if version.get("version_id") == version_id), None)


def find_sourcing_match(opportunity, match_id):
    return next((item for item in opportunity.get("sourcing_matches", []) if item.get("match_id") == match_id), None)


def find_opportunity_quote(opportunity, quote_id):
    return next((quote for match in opportunity.get("sourcing_matches", []) for quote in match.get("quotes", [])
                 if quote.get("quote_id") == quote_id), None)


def _concept_topic_evidence(opportunity, selections, scope, reference_asins):
    """Resolve user selections from archived official bundles, never from submitted text."""
    from app.services.amazon_official_normalizer import normalize_topics
    result = []
    seen = set()
    for selection in selections:
        identity = (selection["snapshot_id"], selection["component_key"], selection["collection"], selection["index"])
        if identity in seen:
            raise OpportunityError("TOPIC_SELECTION_DUPLICATE", "同一研究主题不能重复选择")
        seen.add(identity)
        archived = next((item for item in opportunity["research_results"]
                         if item.get("snapshot_id") == selection["snapshot_id"] and item.get("scope") == scope
                         and item.get("operation") == "reference_enrichment"), None)
        component = (archived.get("components") or {}).get(selection["component_key"]) if archived else None
        bundle = ((component or {}).get("last_success") or {}).get("payload")
        if not selection["component_key"].startswith("reference_") or not isinstance(bundle, dict):
            raise OpportunityError("TOPIC_SOURCE_MISMATCH", "主题须来自当前范围已归档的参考商品研究")
        asin = selection["component_key"].removeprefix("reference_")
        if asin not in reference_asins:
            raise OpportunityError("TOPIC_REFERENCE_MISMATCH", "主题须来自本方案已选的参考商品")
        if bundle.get("asin") != asin or bundle.get("marketplace") != "US":
            raise OpportunityError("TOPIC_SOURCE_MISMATCH", "主题来源 ASIN 或站点不匹配")
        collection = bundle.get(selection["collection"])
        if not isinstance(collection, list) or selection["index"] >= len(collection):
            raise OpportunityError("TOPIC_NOT_FOUND", "所选主题在研究原件中不存在")
        topic = collection[selection["index"]]
        if not isinstance(topic, dict) or (selection.get("topic_id") and topic.get("topic_id") != selection["topic_id"]):
            raise OpportunityError("TOPIC_IDENTITY_MISMATCH", "所选主题身份已变化，请重新核对")
        if ((selection["collection"] == "review_topics" and topic.get("kind") != "review")
                or (selection["collection"] == "return_topics" and topic.get("kind") != "return")
                or topic.get("endpoint") not in (bundle.get("components") or {})):
            raise OpportunityError("TOPIC_SOURCE_MISMATCH", "主题类型或原件组件不匹配")
        original = bundle["components"][topic["endpoint"]]
        if original.get("status") != "available" or topic.get("source_evidence_id") != ((original.get("last_success") or {}).get("source_evidence_id")):
            raise OpportunityError("TOPIC_SOURCE_MISMATCH", "主题未对应成功取得的原始组件")
        normalized = normalize_topics({topic["endpoint"]: original}, topic["kind"])
        if not any(_hash(item) == _hash(topic) for item in normalized):
            raise OpportunityError("TOPIC_SOURCE_MISMATCH", "主题内容与原始组件不一致")
        result.append({"selection": deepcopy(selection), "topic": deepcopy(topic), "snapshot_id": selection["snapshot_id"],
                       "component_key": selection["component_key"],
                       "interpretation": "RESEARCH_CUE_ONLY"})
    return result


def scoped_catalog(record, scope, *, only_asin=None):
    from app.services.amazon_market_research_service import catalog_observations, normalize_references
    value = deepcopy(record)
    references = []
    for position, (item, evidence) in enumerate(catalog_observations(record), 1):
        reference = normalize_references({"items": [item]}, evidence, scope)[0]
        reference["retrieval_position"] = position
        references.append(reference)
    value.update(snapshot_id=str(uuid.uuid4()), scope=scope, references=references)
    if only_asin:
        value["references"] = [row for row in value["references"] if row["asin"] == only_asin]
        value["reference_asins"] = [only_asin]
        value["result_count"] = len(value["references"])
    return value


def opportunity_storage_payload(opportunity):
    # Read-time downgrades must not edit historical records during unrelated writes.
    payload = {key: deepcopy(value) for key, value in opportunity.items()
            if key not in {"evidence_review", "revision", "created_at", "updated_at", "summary", "readiness", "research_scope", "decision_analysis", "decision_next_step", "presentation", "unavailable_candidate_ids", "profit_screen_summary", "profit_screen_views", "profit_threshold_views", "profit_threshold_summary"}}

    for item in payload.get("demand_evidence", []):
        if item.pop("review_warning", None):
            item["is_demand_evidence"] = True
    for ref in payload.get("references", []):
        ref.pop("comparison_group", None)
    for match in payload.get("sourcing_matches", []):
        detail = (match.get("source_evidence") or {}).get("detail_observation") or {}
        if "legacy_unverified_amount" in detail:
            detail["display_price_cny"] = detail.pop("legacy_unverified_amount")
        if match.pop("review_warning", None):
            match["match_status"] = "confirmed"
        for quote in match.get("quotes", []):
            if quote.pop("review_warning", None):
                quote["match_confirmed"] = True
    return payload


def opportunity_from_document(document, *, include_decision=True, include_next_step=False):
    value = deepcopy(document.payload)
    if (value.get("schema") != SCHEMA or value.get("opportunity_id") != document.id or value.get("marketplace") != "US"
            or not isinstance(value.get("keyword"), str)
            or any(not isinstance(value.get(key), list) or any(not isinstance(item, dict) for item in value[key])
                   for key in ("references", "concepts", "sourcing_matches", "demand_evidence", "research_results", "conversions"))):
        raise SelectionDatabaseError("Invalid opportunity document")
    from app.services.evidence_quality import review_opportunity
    review_opportunity(value)
    from app.services.amazon_comparable import attributes, grouping
    for ref in value["references"]:
        ref["comparison_group"] = grouping(attributes(ref.get("title") or (ref.get("search_observations") or [{}])[-1].get("title")))
    value.update(revision=document.revision, created_at=document.created_at, updated_at=document.updated_at)
    defaults(value, document.created_at)
    scope = opportunity_research_scope(value)
    references = [item for item in value.get("references", []) if item.get("scope") == scope]
    selected = [item for item in references if item.get("role") != "excluded"]
    families, unknown = set(), 0
    for item in selected:
        if item.get("relationship_verified"):
            parents = item.get("parent_asins") or []
            if parents:
                families.update(parents)
            elif item.get("variation_role") == "parent":
                families.add(item["asin"])
            else:
                unknown += 1
        else:
            unknown += 1
    versions = [v for c in value.get("concepts", []) for v in c.get("versions", [])
                if v.get("version_id") == c.get("current_version_id") and v.get("scope") == scope]
    current_versions = {v["version_id"] for v in versions}
    matches = [m for m in value.get("sourcing_matches", []) if m.get("concept_version_id") in current_versions]
    confirmed_quotes = [q for m in matches if m.get("match_status") == "confirmed" for q in m.get("quotes", []) if q.get("match_confirmed")]
    evidence = [e for e in value.get("demand_evidence", []) if e.get("scope") == scope]
    value["research_scope"] = scope
    images = reference_images(value["research_results"], scope, references)
    name_zh, cover = opportunity_presentation(value, selected, versions, matches, images)
    preferred = next((item for item in selected if item.get("role") == "direct"), None) or (selected[0] if selected else {})
    value["presentation"] = {"name_zh": name_zh, "image": cover, "lookup_asin": preferred.get("asin")}
    value["summary"] = {"reference_count": len(references), "selected_reference_count": len(selected),
        "known_family_count": len(families), "unresolved_relationship_count": unknown,
        "concept_count": len(versions), "match_count": len(matches), "confirmed_quote_count": len(confirmed_quotes),
        "demand_record_count": len(evidence), "conversion_count": len(value.get("conversions", []))}
    from app.services.opportunity_profit_screen import active_profit_screen, profit_screen_summary, profit_threshold_views
    value["profit_screen_summary"] = profit_screen_summary(active_profit_screen(value, latest=True))
    estimates = profit_threshold_views(value)
    latest_threshold = max(estimates.values(), key=lambda estimate: (not estimate["stale"], estimate["at"]), default=None)
    value["profit_threshold_summary"] = ({key: latest_threshold[key] for key in ("limit", "stale")}
                                         if latest_threshold else None)
    if include_decision:
        value["profit_threshold_views"] = estimates
    gaps = []
    if not value.get("user_scenario"): gaps.append({"code": "SCENARIO_UNKNOWN", "label": "明确使用场景"})
    if not selected: gaps.append({"code": "REFERENCES_MISSING", "label": "选择参考商品"})
    verified_demand = [e for e in evidence if e.get("is_demand_evidence")]
    if not any((e.get("value") or 0) > 0 for e in verified_demand):
        gaps.append({"code": "DEMAND_NOT_SUPPORTED" if verified_demand else "DEMAND_UNVERIFIED",
                     "label": "核对需求是否成立" if verified_demand else "补充需求依据"})
    if not versions: gaps.append({"code": "CONCEPT_MISSING", "label": "定义产品方案"})
    if versions and not matches: gaps.append({"code": "SOURCE_MISSING", "label": "查找供货方案"})
    if matches and not confirmed_quotes: gaps.append({"code": "QUOTE_UNCONFIRMED", "label": "核对供应商报价"})
    value["readiness"] = {"gaps": gaps, "next_action": gaps[0]["label"] if gaps else "查看候选与下一步",
                          "can_create_research_candidate": bool(versions), "is_sampling_approved": False,
                          "note": "机会资料用于研究；正式打样资格由候选的需求、报价、现金和风险门槛决定。"}
    if include_decision or include_next_step:
        now = datetime.now(timezone.utc)
        decision = build_opportunity_decision(value, now=now)
        value["decision_next_step"] = decision["next_step"]
    if include_decision:
        elapsed_changes(value, now)
        value["profit_screen_views"] = {key: profit_screen_summary(active_profit_screen(value, None if key == "draft" else key))
                                       for key in value.get("profit_screens", {})}
        value["presentation"]["reference_images"] = images
        from app.services.opportunity_review_insights import reference_feedback_overviews
        value["presentation"]["reference_overviews"] = reference_feedback_overviews(value, now)
        value["decision_analysis"] = decision
        value["decision_analysis"]["feedback_hypotheses"] = build_feedback_hypotheses(value, now=now)
    return value


class MarketOpportunityStore:
    def __init__(self, path=None):
        self.db = SelectionDB(path)
        self.path = self.db.path

    def get(self, opportunity_id):
        with self.db.read() as tx:
            document = tx.get(OPPORTUNITIES, opportunity_id)
            if not document:
                return None
            value = opportunity_from_document(document)
            candidates = {item["project_id"] for item in value["conversions"]}
            value["unavailable_candidate_ids"] = sorted(identity for identity in candidates if not tx.get("candidates", identity))
            return value

    def list_opportunities(self, *, status=None):
        with self.db.read() as tx:
            result = [opportunity_from_document(row, include_decision=False, include_next_step=True) for row in tx.list(OPPORTUNITIES)]
        return sorted([item for item in result if status is None or item.get("status") == status],
                      key=lambda item: (item["updated_at"], item["opportunity_id"]), reverse=True)

    def request_replay(self, opportunity_id, operation, request_id, payload):
        """Read an already committed action before any external identity lookup."""
        data = deepcopy(payload); data.pop("request_id", None)
        with self.db.read() as tx:
            previous = tx.get(OPPORTUNITY_REQUESTS, _hash([opportunity_id, operation, request_id]))
            if previous is None:
                return None
            if previous.payload["signature"] != _hash(data):
                raise OpportunityError("OPPORTUNITY_REQUEST_CONFLICT", "同一请求不能提交不同内容", 409)
            document = tx.get(OPPORTUNITIES, opportunity_id)
            if document is None: raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会已删除或不存在", 404)
            return {"opportunity": opportunity_from_document(document), "reused": True, "entity_id": previous.payload.get("entity_id")}

    def save_profit_screen(self, opportunity_id, payload, *, expected_revision, request_id):
        from app.services.opportunity_profit_screen import calculate_profit_screen, screen_context
        payload = {key: value for key, value in payload.items()
                   if key not in {"supplier_moq", "quote_basis", "duty_rate"} or value is not None}
        def change(value, data, _tx):
            version_id = data.get("concept_version_id")
            context, version = screen_context(value, version_id)
            if context is None:
                raise OpportunityError("CONCEPT_SCOPE_STALE", "请选择当前范围的最新方案")
            record = calculate_profit_screen(value, data, context, version)
            value.setdefault("profit_screens", {})[version_id or "draft"] = record
            return version_id or "draft", True
        return self._change(opportunity_id, expected_revision, "profit_screen", payload, change, request_id=request_id)

    def save_profit_threshold(self, opportunity_id, payload, *, expected_revision, request_id):
        from app.services.opportunity_profit_screen import preview_cost_threshold
        def change(value, data, _tx):
            key = data.get("concept_version_id") or "draft"
            value.setdefault("profit_thresholds", {})[key] = preview_cost_threshold(value, data)
            return key, True
        return self._change(opportunity_id, expected_revision, "profit_threshold", payload, change, request_id=request_id)

    def create(self, payload, *, request_id, catalog_owner=None, queue=None):
        from app.schemas.opportunity import OpportunityCreate
        payload = OpportunityCreate(**{**payload, "request_id": request_id}).model_dump(mode="json", exclude={"request_id"})
        payload = deepcopy(payload); payload.pop("request_id", None)
        if payload.get("page_observation") is None:
            payload.pop("page_observation", None)
        if payload.get("selection") is None:
            payload.pop("selection", None)
        selection = payload.get("selection") or {}
        # Preserve the original idempotency signature for legacy catalog selections.
        if selection.get("kind") == "catalog" and not selection.get("discovery_job_id"):
            selection.pop("discovery_job_id", None)
        if not selection.get("pricing_job_id"):
            selection.pop("pricing_job_id", None)
        if not selection.get("pricing_jobs"):
            selection.pop("pricing_jobs", None)
        discovery_owner = catalog_owner if selection.get("discovery_job_id") else None
        if selection.get("discovery_job_id") and not discovery_owner:
            raise OpportunityError("DISCOVERY_OWNER_REQUIRED", "请从当前账号重新打开目录结果", 403)
        if not payload.get("name_zh"):
            payload.pop("name_zh", None)
        if not payload.get("recommendation_reason"):
            payload.pop("recommendation_reason", None)
        if payload.get("marketplace", "US") != "US":
            raise OpportunityError("UNSUPPORTED_MARKETPLACE", "机会研究当前只支持美国站")
        payload = {"category": "general", "user_scenario": "", "budget_usd": None,
                   "target_price_min": None, "target_price_max": None, "fulfillment": "UNKNOWN", **payload}
        signature, request_key = _hash(payload), _hash(["create", request_id])
        with self.db.write() as tx:
            if tx.get(PURGED_SELECTION, f"create:{request_key}"):
                raise OpportunityError("OPPORTUNITY_PURGED", "原机会已清空，请发起新的创建请求", 410)
            previous = tx.get(OPPORTUNITY_REQUESTS, request_key)
            if previous:
                if previous.payload["signature"] != signature or previous.payload.get("discovery_owner") != discovery_owner:
                    raise OpportunityError("OPPORTUNITY_REQUEST_CONFLICT", "同一请求不能提交不同内容", 409)
                row = tx.get(OPPORTUNITIES, previous.payload["opportunity_id"])
                if not row: raise OpportunityError("OPPORTUNITY_TRASHED", "原机会在回收站，请先恢复", 409)
                return {"opportunity": opportunity_from_document(row), "reused": True}
            identity, now = str(uuid.uuid4()), _now()
            data = {**{key: value for key, value in payload.items() if key not in {"selection", "page_observation"}}, "schema": SCHEMA, "opportunity_id": identity, "marketplace": "US", "scope_version": 1,
                    "status": "active", "references": [], "concepts": [], "sourcing_matches": [],
                    "demand_evidence": [], "research_results": [], "conversions": []}
            if payload.get("selection"):
                self._seed_discovery(tx, data, payload["selection"], request_id, now,
                                     discovery_owner=discovery_owner, queue=queue, page_observation=payload.get("page_observation"))
            record_written_state(data, 1, now, now, "create")
            row = tx.insert(OPPORTUNITIES, identity, data, created_at=now)
            request = {"opportunity_id": identity, "operation": "create",
                       "request_id": request_id, "signature": signature, "input": payload}
            if discovery_owner:
                request["discovery_owner"] = discovery_owner
            tx.insert(OPPORTUNITY_REQUESTS, request_key, request, created_at=now)
            return {"opportunity": opportunity_from_document(row), "reused": False}

    def _change(self, opportunity_id, expected_revision, operation, payload, change, *, request_id=None):
        payload = deepcopy(payload); payload.pop("request_id", None)
        signature = _hash(payload)
        request_key = _hash([opportunity_id, operation, request_id]) if request_id else None
        with self.db.write() as tx:
            document = tx.get(OPPORTUNITIES, opportunity_id)
            if not document: raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会不存在", 404)
            previous = tx.get(OPPORTUNITY_REQUESTS, request_key) if request_key else None
            if previous:
                if previous.payload["signature"] != signature:
                    raise OpportunityError("OPPORTUNITY_REQUEST_CONFLICT", "同一请求不能提交不同内容", 409)
                return {"opportunity": opportunity_from_document(document), "reused": True,
                        "entity_id": previous.payload.get("entity_id")}
            if document.revision != expected_revision:
                raise RevisionConflict(expected_revision, document.revision)
            value = opportunity_from_document(document, include_decision=False)
            observed_at = datetime.now(timezone.utc)
            elapsed_changes(value, observed_at)
            if not value["decision_history"]:
                record_system(value, build_opportunity_decision(value, now=observed_at), observed_at.isoformat(),
                              document.revision, "legacy_baseline")
            entity_id, changed = change(value, payload, tx)
            row = document
            now = _now()
            if changed:
                stored = opportunity_storage_payload(value)
                record_written_state(stored, document.revision + 1, document.created_at, now, operation)
                row = tx.replace(OPPORTUNITIES, opportunity_id, stored, expected_revision=document.revision, updated_at=now)
            if request_key:
                tx.insert(OPPORTUNITY_REQUESTS, request_key, {"opportunity_id": opportunity_id, "operation": operation,
                    "request_id": request_id, "signature": signature, "input": payload,
                    "based_on_revision": expected_revision, "entity_id": entity_id}, created_at=now)
            return {"opportunity": opportunity_from_document(row), "reused": not changed, "entity_id": entity_id}

    def follow_up(self, opportunity_id, payload, *, expected_revision, request_id):
        data = FollowUpWrite(**{**payload, "request_id":request_id}).model_dump(exclude={"request_id"})

        def change(value, submitted, _tx):
            previous = value["follow_up"]
            now = _now()
            event_id = str(uuid.uuid4())
            value["decision_history"].append({
                "kind": "manual", "event_id": event_id, "status": submitted["status"],
                "previous_status": previous["status"], "reason": submitted["reason"], "at": now,
                "revision": value["revision"]+1, "trigger": "follow_up",
            })
            value["follow_up"] = {**submitted, "updated_at": now}
            return event_id, True
        return self._change(opportunity_id, expected_revision, "follow_up", data, change, request_id=request_id)

    def update(self, opportunity_id, payload, *, expected_revision):
        def change(value, patch, _tx):
            for key in ("keyword", "category", "user_scenario", "fulfillment", "status"):
                if key in patch and patch[key] is None:
                    raise OpportunityError("INVALID_OPPORTUNITY_FIELD", "此字段不能清空为 null")
            updated = {**value, **patch}
            if (updated.get("target_price_min") is not None and updated.get("target_price_max") is not None
                    and updated["target_price_min"] > updated["target_price_max"]):
                raise OpportunityError("INVALID_PRICE_RANGE", "目标售价范围无效")
            changed = any(value.get(key) != item for key, item in patch.items())
            if any(key in patch and _key(value.get(key)) != _key(patch[key]) for key in ("keyword", "category")):
                value["scope_version"] += 1
            value.update(patch)
            return opportunity_id, changed
        return self._change(opportunity_id, expected_revision, "update", payload, change)

    def attach_research_result(self, opportunity_id, record, *, expected_revision):
        current = self.get(opportunity_id)
        if not current: raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会不存在", 404)
        if not record.get("snapshot_id"): raise OpportunityError("RESEARCH_RESULT_ID_REQUIRED", "研究结果缺少标识")
        existing = next((item for item in current["research_results"] if item["snapshot_id"] == record["snapshot_id"]), None)
        if existing:
            if _hash(existing) != _hash(record): raise OpportunityError("RESEARCH_RESULT_CONFLICT", "研究原件标识不可覆盖", 409)
            return current
        def change(value, data, _tx):
            if data.get("scope") != opportunity_research_scope(value):
                raise OpportunityError("OPPORTUNITY_SCOPE_CHANGED", "研究范围已变化，请保留原结果并核对", 409)
            old = next((item for item in value["research_results"] if item["snapshot_id"] == data["snapshot_id"]), None)
            if old:
                if _hash(old) != _hash(data): raise OpportunityError("RESEARCH_RESULT_CONFLICT", "研究原件不可覆盖", 409)
                return data["snapshot_id"], False
            value["research_results"].append(deepcopy(data))
            return data["snapshot_id"], True
        return self._change(opportunity_id, expected_revision, "attach_research", record, change)["opportunity"]

    @staticmethod
    def _reference_record(value, data, asin, scope, identity):
        facts = {"title": data.get("title"), "parent_asins": [], "child_asins": [], "variation_role": "unknown",
                 "source_type": "UNKNOWN", "relationship_verified": False, "is_demand_evidence": False}
        source_id = data.get("research_result_id")
        if source_id:
            result = next((r for r in value["research_results"] if r["snapshot_id"] == source_id), None)
            if result is None or result.get("scope") != scope:
                raise OpportunityError("RESEARCH_SCOPE_MISMATCH", "选择当前范围已归档的研究结果")
            item = next((r for r in result.get("references", []) if r.get("asin") == asin), None)
            if item is None:
                raise OpportunityError("ASIN_NOT_IN_RESEARCH", "该研究结果没有此 ASIN")
            facts = deepcopy(item)
            facts.pop("reference_id", None)
            facts["relationship_verified"] = bool(item.get("source_type") == "OBSERVED" and
                item.get("variation_role") in {"parent", "child"} and (item.get("parent_asins") or item.get("child_asins")))
            facts["is_demand_evidence"] = False
        return {**facts, "reference_id": identity, "asin": asin, "role": data.get("role", "direct"),
                "note": data.get("note", ""), "research_result_id": source_id, "scope": scope, "added_at": _now()}

    @staticmethod
    def _catalog_selection_snapshot(result, scope, asins, *, catalog=None):
        inputs = (catalog or {}).get("parameters", {})
        identifier_only = inputs.get("identifier_only") is True and bool(inputs.get("asins"))
        if scope["marketplace"] != "US" or (not identifier_only and scope["keyword"] != result["scope"]["keyword"]):
            raise OpportunityError("DISCOVERY_SCOPE_MISMATCH", "保存的关键词须与本次美国站研究一致")
        if not set(asins).issubset({item["asin"] for item in result["references"]}):
            raise OpportunityError("ASIN_NOT_IN_RESEARCH", "所选 ASIN 不在该批发现结果中")
        snapshot = scoped_catalog(result, scope)
        if catalog:
            snapshot["discovery_job_id"] = catalog["job_id"]
            snapshot["discovery_result_id"] = catalog["catalog"]["result_id"]
        return snapshot

    def _seed_discovery(self, tx, data, selection, request_id, stamp, *, discovery_owner=None, queue=None, page_observation=None):
        def record_request(operation, value, entity):
            token = _hash([request_id, operation, entity])
            key = _hash([data["opportunity_id"], operation, token])
            tx.insert(OPPORTUNITY_REQUESTS, key, {
                "opportunity_id": data["opportunity_id"], "operation": operation, "request_id": token,
                "signature": _hash(value), "input": value, "entity_id": entity, "based_on_revision": 1,
            }, created_at=stamp)
        if selection["kind"] == "report":
            metric = {key: selection[key] for key in ("import_id", "metric_id")}
            metric["source"] = "market_import"
            record = self._demand_record(data, metric, tx=tx)
            data["demand_evidence"].append(record)
            record_request("demand_evidence", metric, record["evidence_id"])
            return
        from app.services.opportunity_pool_pricing import attach_pool_pricing
        catalog = None
        if discovery_owner:
            from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs
            queue = queue or opportunity_discovery_jobs
            catalog, result = queue.keyword_catalog(discovery_owner, selection["discovery_job_id"], tx=tx, allow_asins=True)
            if catalog["catalog"]["result_id"] != selection["result_id"]:
                raise OpportunityError("DISCOVERY_SCOPE_MISMATCH", "所选目录与任务结果不一致")
        else:
            source = tx.get(CATALOG_DISCOVERIES, selection["result_id"])
            if not source or source.payload["expires_at"] <= stamp:
                raise OpportunityError("DISCOVERY_EXPIRED", "目录结果已过期，请重新查询", 409)
            if source.payload["keyword"] != _key(data["keyword"]):
                raise OpportunityError("DISCOVERY_SCOPE_MISMATCH", "保存的关键词须与本次研究一致")
            if not set(asin.upper() for asin in selection["asins"]).issubset(source.payload["allowed_asins"]):
                raise OpportunityError("ASIN_NOT_IN_RESEARCH", "所选 ASIN 不在该批发现结果中")
            result = source.payload["result"]
        asins = list(dict.fromkeys(asin.upper() for asin in selection["asins"]))
        scope = opportunity_research_scope(data)
        snapshot = self._catalog_selection_snapshot(result, scope, asins, catalog=catalog)
        data["research_results"].append(snapshot)
        for asin in asins:
            value = {"asin": asin, "role": "direct", "research_result_id": snapshot["snapshot_id"]}
            record = self._reference_record(data, value, asin, scope, str(uuid.uuid4()))
            data["references"].append(record)
            record_request("reference", value, record["reference_id"])
        if catalog:
            attach_pool_pricing(data, queue, catalog, selection, asins, scope, tx=tx)
        if page_observation:
            value = {"source": "amazon_badge", **page_observation}
            record = self._demand_record(data, value, tx=tx)
            data["demand_evidence"].append(record)
            record_request("demand_evidence", value, record["evidence_id"])

    @staticmethod
    def _replace_reference_evidence(previous, record):
        history = previous.get("evidence_history", [])
        history.append({key: deepcopy(item) for key, item in previous.items() if key != "evidence_history"})
        # Replace the prior evidence envelope so manual selections do not retain official fields.
        previous.clear()
        previous.update({**record, "evidence_history": history})

    def bind_catalog_selection(self, opportunity_id, payload, *, owner, expected_revision, request_id, queue=None):
        from app.schemas.opportunity import CatalogSelectionBinding
        from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs
        from app.services.opportunity_pool_pricing import attach_pool_pricing

        submitted = CatalogSelectionBinding(**{**payload, "request_id": request_id})
        data = {"discovery_job_id": submitted.discovery_job_id,
                "asins": sorted(set(asin.upper() for asin in submitted.asins)), "discovery_owner": owner}
        if submitted.pricing_job_id:
            data["pricing_job_id"] = submitted.pricing_job_id
        if submitted.pricing_jobs:
            data["pricing_jobs"] = list(dict.fromkeys(submitted.pricing_jobs))
        queue = queue or opportunity_discovery_jobs

        def change(value, selection, tx):
            if value.get("status") == "archived":
                raise OpportunityError("OPPORTUNITY_ARCHIVED", "请先恢复机会，再加入参考", 409)
            catalog, result = queue.keyword_catalog(owner, selection["discovery_job_id"], tx=tx)
            scope = opportunity_research_scope(value)
            asins = selection["asins"]
            snapshot = next((item for item in value["research_results"]
                             if item.get("discovery_job_id") == catalog["job_id"] and item.get("scope") == scope), None)
            changed = snapshot is None
            if changed:
                snapshot = self._catalog_selection_snapshot(result, scope, asins, catalog=catalog)
                value["research_results"].append(snapshot)
            elif not set(asins).issubset({item["asin"] for item in snapshot["references"]}):
                raise OpportunityError("ASIN_NOT_IN_RESEARCH", "所选 ASIN 不在该批发现结果中")
            by_asin = {item["asin"]: item for item in value["references"]}
            for asin in asins:
                previous = by_asin.get(asin)
                if previous and previous.get("research_result_id") == snapshot["snapshot_id"]:
                    continue
                source = {"research_result_id": snapshot["snapshot_id"]}
                if previous:
                    source.update(role=previous["role"], note=previous.get("note", ""))
                record = self._reference_record(value, source, asin, scope, previous["reference_id"] if previous else str(uuid.uuid4()))
                if previous:
                    self._replace_reference_evidence(previous, record)
                else:
                    value["references"].append(record)
                changed = True
            pricing_changed = attach_pool_pricing(
                value, queue, catalog, selection, asins, scope, tx=tx,
            )
            return snapshot["snapshot_id"], changed or pricing_changed

        return self._change(opportunity_id, expected_revision, "catalog_selection", data, change, request_id=request_id)

    def add_reference(self, opportunity_id, payload, *, expected_revision, request_id):
        from app.schemas.opportunity import ReferenceCreate
        payload = ReferenceCreate(**{**payload, "request_id": request_id}).model_dump(mode="json", exclude={"request_id"})
        def change(value, data, _tx):
            asin, scope = data["asin"].upper(), opportunity_research_scope(value)
            previous = next((r for r in value["references"] if r["asin"] == asin), None)
            record = self._reference_record(value, data, asin, scope, previous["reference_id"] if previous else str(uuid.uuid4()))
            if previous:
                self._replace_reference_evidence(previous, record)
            else:
                value["references"].append(record)
            return record["reference_id"], True
        return self._change(opportunity_id, expected_revision, "reference", payload, change, request_id=request_id)

    def reuse_historical_reference(self, opportunity_id, payload, *, expected_revision, request_id):
        def change(value, data, _tx):
            reference = next((row for row in value["references"] if row["reference_id"] == data["reference_id"]), None)
            scope = opportunity_research_scope(value)
            if not reference or reference.get("role") == "excluded":
                raise OpportunityError("REFERENCE_NOT_FOUND", "未找到可沿用的参考商品", 404)
            if reference.get("scope") == scope:
                return reference["reference_id"], False
            original = next((row for row in value["research_results"]
                             if row["snapshot_id"] == reference.get("research_result_id")), None)
            if not original or original.get("operation") != "catalog_search" or reference.get("source_type") != "OBSERVED":
                raise OpportunityError("REFERENCE_SOURCE_REQUIRED", "沿用参考须有原始 Amazon 目录证据")
            snapshot = scoped_catalog(original, scope, only_asin=reference["asin"])
            if not snapshot["references"]:
                raise OpportunityError("REFERENCE_SOURCE_REQUIRED", "原目录未包含该 ASIN")
            snapshot["reused_from"] = {"snapshot_id": original["snapshot_id"], "scope": original["scope"]}
            # Reuse the item facts only. The original query, demand and prices remain historical.
            snapshot.pop("discovery_job_id", None)
            snapshot.pop("discovery_result_id", None)
            value["research_results"].append(snapshot)
            record = self._reference_record(value, {"research_result_id": snapshot["snapshot_id"],
                "role": reference["role"], "note": reference.get("note", "")}, reference["asin"], scope, reference["reference_id"])
            self._replace_reference_evidence(reference, record)
            return record["reference_id"], True
        return self._change(opportunity_id, expected_revision, "reuse_historical_reference", payload, change, request_id=request_id)

    def update_reference(self, opportunity_id, reference_id, payload, *, expected_revision):
        def change(value, data, _tx):
            item = next((r for r in value["references"] if r["reference_id"] == reference_id), None)
            if item is None: raise OpportunityError("REFERENCE_NOT_FOUND", "参考商品不存在", 404)
            if any(item is None for item in data.values()): raise OpportunityError("INVALID_REFERENCE", "角色或备注不能为 null")
            changed = any(item.get(key) != entry for key, entry in data.items())
            item.update(data)
            return reference_id, changed
        return self._change(opportunity_id, expected_revision, "reference_update", payload, change)

    def add_concept(self, opportunity_id, payload, *, expected_revision, request_id, concept_id=None, owner_id=None):
        from app.schemas.opportunity import ConceptCreate
        payload = ConceptCreate(**{**payload, "request_id": request_id}).model_dump(mode="json", exclude={"request_id"})
        if payload.get("cloud_review_selections") is None:
            payload.pop("cloud_review_selections", None)
        def change(value, data, _tx):
            scope = opportunity_research_scope(value)
            reference_ids = list(dict.fromkeys(data.get("reference_ids", [])))
            selected = [item for item in value["references"] if item["reference_id"] in reference_ids and item["scope"] == scope and item["role"] != "excluded"]
            if len(selected) != len(reference_ids): raise OpportunityError("INVALID_CONCEPT_REFERENCES", "方案只能引用当前范围未排除的参考商品")
            comparable = set(data.get("comparable_reference_ids") or [])
            if not comparable <= {item["reference_id"] for item in selected if item["role"] == "direct"}:
                raise OpportunityError("INVALID_COMPARABLE_REFERENCES", "可比商品须是当前方案选定的直接竞品")
            from app.services.amazon_comparable import require_comparable, concept_attributes
            require_comparable(data, [r for r in selected if r["reference_id"] in comparable])
            concept = next((c for c in value["concepts"] if c["concept_id"] == concept_id), None) if concept_id else None
            if concept_id and concept is None: raise OpportunityError("CONCEPT_NOT_FOUND", "产品方案不存在", 404)
            if concept is None:
                concept = {"concept_id": str(uuid.uuid4()), "versions": []}
                value["concepts"].append(concept)
            selections = data.get("topic_selections")
            if selections is None:
                previous_version = concept["versions"][-1] if concept["versions"] else None
                if (previous_version and previous_version.get("scope") != scope
                        and previous_version.get("topic_evidence")):
                    raise OpportunityError("TOPIC_SCOPE_STALE", "研究范围已变化，请重新选择主题或显式移除旧依据", 409)
                topic_evidence = (deepcopy(previous_version.get("topic_evidence") or [])
                                  if previous_version and previous_version.get("scope") == scope else [])
                selections = [deepcopy(item["selection"]) for item in topic_evidence]
            else:
                topic_evidence = _concept_topic_evidence(value, selections, scope, {item["asin"] for item in selected})
            cloud_choices = data.get("cloud_review_selections")
            if cloud_choices is None:
                previous = concept["versions"][-1] if concept["versions"] else None
                cloud_choices = (previous.get("cloud_review_selections") or []) if previous else []
            cloud_evidence = _cloud_review_evidence(_tx, owner_id, scope, selected, cloud_choices)
            record = {**deepcopy(data), "reference_ids": reference_ids,
                      "reference_snapshots": [deepcopy({k:v for k,v in item.items() if k not in {"evidence_history", "comparison_group"}}) for item in selected],
                      "topic_selections": selections, "topic_evidence": topic_evidence, "scope": scope}
            record["comparison_attributes"] = concept_attributes(data)
            record.pop("cloud_review_selections", None)
            if cloud_evidence:
                record["cloud_review_selections"] = [dict(report_id=item["report_id"], finding_id=item["finding_id"]) for item in cloud_evidence]
                record["cloud_review_evidence"] = cloud_evidence
            if comparable:
                record["comparable_reference_ids"] = sorted(comparable)
            else:
                record.pop("comparable_reference_ids", None)
            if (not topic_evidence and selections in (None, [])
                    and not (concept["versions"] and "topic_selections" in concept["versions"][-1])):
                record.pop("topic_selections", None)
                record.pop("topic_evidence", None)
            signature = _hash(record)
            if concept["versions"] and concept["versions"][-1].get("content_hash") == signature:
                return concept["versions"][-1]["version_id"], False
            record.update(version_id=str(uuid.uuid4()), concept_id=concept["concept_id"], version=len(concept["versions"])+1,
                          content_hash=signature, created_at=_now())
            concept["versions"].append(record)
            concept["current_version_id"] = record["version_id"]
            concept["name"] = record["name"]
            return record["version_id"], True
        return self._change(opportunity_id, expected_revision, "concept:" + (concept_id or "new"), payload, change, request_id=request_id)

    def add_sourcing_match(self, opportunity_id, payload, *, expected_revision, request_id, verified_source=None):
        from app.schemas.opportunity import SourcingMatchCreate
        payload = SourcingMatchCreate(**{**payload, "request_id": request_id}).model_dump(mode="json", exclude={"request_id"})
        if payload["source"].get("detail_task_id") is None:
            payload["source"].pop("detail_task_id", None)
        def change(value, data, _tx):
            version = find_concept_version(value, data["concept_version_id"])
            if version is None or version["scope"] != opportunity_research_scope(value):
                raise OpportunityError("CONCEPT_SCOPE_STALE", "请选择当前研究范围的方案版本")
            source = deepcopy(data["source"])
            if source["kind"] == "OFFER_URL":
                try:
                    url = urlsplit(source["url"])
                    port = url.port
                except ValueError as exc:
                    raise OpportunityError("INVALID_1688_URL", "使用有效的 1688 商品详情链接") from exc
                match = re.fullmatch(r"/offer/([1-9][0-9]{0,24})\.html", url.path)
                if url.scheme not in {"http", "https"} or url.hostname != "detail.1688.com" or url.username or url.password or port not in (None, 80, 443) or not match:
                    raise OpportunityError("INVALID_1688_URL", "使用有效的 1688 商品详情链接")
                offer_id = match.group(1)
                source["url"] = f"https://detail.1688.com/offer/{offer_id}.html"
            else:
                offer_id = source["offer_id"]
                if (not isinstance(verified_source, dict) or verified_source.get("kind") != "CAPTURE"
                        or verified_source.get("offer_id") != offer_id
                        or verified_source.get("capture_task_id") != source["capture_task_id"]
                        or verified_source.get("offer_url") != f"https://detail.1688.com/offer/{offer_id}.html"):
                    raise OpportunityError("CAPTURE_SOURCE_UNVERIFIED", "须先核对已保存采集记录中的商品身份")
            if data.get("match_status") == "confirmed" and len(data.get("match_reason", "")) < 4:
                raise OpportunityError("MATCH_REASON_REQUIRED", "确认匹配需要规格核对说明")
            from app.services.evidence_quality import check_match
            if data.get("match_status") == "confirmed" and not check_match(data):
                raise OpportunityError("MATCH_ATTRIBUTES_REQUIRED", "请逐项核对用途、形态、材质、尺寸和套装")
            detail = (verified_source or {}).get("detail_observation")
            if source.get("detail_task_id") and (not detail or detail.get("task_id") != source["detail_task_id"]
                                                or detail.get("list_task_id") != source["capture_task_id"]
                                                or detail.get("offer_id") != offer_id):
                raise OpportunityError("DETAIL_SOURCE_UNVERIFIED", "商品详情未通过来源核对")
            identity = str(uuid.uuid4())
            value["sourcing_matches"].append({**deepcopy(data),
                "supplier_name": data.get("supplier_name") or (detail or {}).get("supplier_name"), "source": source, "match_id": identity,
                "offer_id": offer_id, "offer_url": f"https://detail.1688.com/offer/{offer_id}.html",
                "variant": deepcopy(version["variant"]), "sales_unit": deepcopy(version["sales_unit"]),
                "scope": deepcopy(version["scope"]), "source_type": "MANUAL", "is_supplier_verified": False,
                "capture_validated": source["kind"] == "CAPTURE",
                "source_evidence": {**deepcopy(verified_source), "validated_at": _now()} if source["kind"] == "CAPTURE" else None,
                "quotes": [], "created_at": _now(), "updated_at": _now()})
            return identity, True
        return self._change(opportunity_id, expected_revision, "sourcing_match", payload, change, request_id=request_id)

    def update_sourcing_match(self, opportunity_id, match_id, payload, *, expected_revision):
        def change(value, data, _tx):
            match = find_sourcing_match(value, match_id)
            if match is None: raise OpportunityError("SOURCE_MATCH_NOT_FOUND", "供货匹配不存在", 404)
            proposed = {**match, **data}
            if proposed.get("match_status") == "confirmed" and len(proposed.get("match_reason") or "") < 4:
                raise OpportunityError("MATCH_REASON_REQUIRED", "确认匹配需要规格核对说明")
            from app.services.evidence_quality import check_match
            if proposed.get("match_status") == "confirmed" and not check_match(proposed):
                raise OpportunityError("MATCH_ATTRIBUTES_REQUIRED", "请逐项核对用途、形态、材质、尺寸和套装")
            if "match_status" in data:
                match.pop("review_warning", None)
            if data.get("match_status", match["match_status"]) is None:
                raise OpportunityError("INVALID_MATCH_STATUS", "匹配状态不能为 null")
            if _key(match.get("supplier_name")) != _key(proposed.get("supplier_name")):
                for quote in match.get("quotes", []):
                    if quote.get("match_confirmed") and not _key(proposed.get("supplier_name")):
                        raise OpportunityError("QUOTE_SUPPLIER_MISMATCH", "已有核对报价，不能清空货源供应商")
                    check_quote_supplier(proposed, quote)
            changed = any(match.get(key) != item for key, item in data.items())
            match.update(data)
            if changed: match["updated_at"] = _now()
            return match_id, changed
        return self._change(opportunity_id, expected_revision, "match_update", payload, change)

    def add_quote(self, opportunity_id, match_id, payload, *, expected_revision, request_id):
        from app.schemas.opportunity import OpportunityQuoteCreate
        check_quote_supplier({}, payload)
        payload = OpportunityQuoteCreate(**{**payload, "request_id": request_id}).model_dump(mode="json", exclude={"request_id"})
        def change(value, data, _tx):
            match = find_sourcing_match(value, match_id)
            if match is None: raise OpportunityError("SOURCE_MATCH_NOT_FOUND", "供货匹配不存在", 404)
            if match["scope"] != opportunity_research_scope(value): raise OpportunityError("CONCEPT_SCOPE_STALE", "旧范围报价只能保留历史，请选择当前方案")
            check_quote_supplier(match, data)
            if data.get("match_confirmed") and not _key(match.get("supplier_name")):
                # Older URL-only matches may have no supplier recorded yet.
                for existing in match.get("quotes", []):
                    check_quote_supplier(data, existing)
                match["supplier_name"] = data["supplier_name"]
            quoted_unit = data.get("quote_sales_unit") or {}
            same_unit = (_key(quoted_unit.get("label")) == _key(match["sales_unit"]["label"])
                         and quoted_unit.get("units_per_sale") == match["sales_unit"]["units_per_sale"])
            if data.get("match_confirmed") and (match["match_status"] != "confirmed" or not same_unit):
                raise OpportunityError("QUOTE_UNIT_OR_MATCH_MISMATCH", "确认报价须对应已核对匹配及同一销售单位")
            if data.get("quantity_min") and data.get("moq") and data["quantity_min"] < data["moq"]:
                raise OpportunityError("QUOTE_QUANTITY_BELOW_MOQ", "报价数量档不能低于MOQ")
            if data.get("quantity_max") and data.get("moq") and data["quantity_max"] < data["moq"]:
                raise OpportunityError("QUOTE_QUANTITY_BELOW_MOQ", "报价数量上限不能低于MOQ")
            identity = str(uuid.uuid4())
            match["quotes"].append({**deepcopy(data), "quote_id": identity, "quote_version": len(match["quotes"])+1,
                "match_id": match_id, "concept_version_id": match["concept_version_id"], "offer_id": match["offer_id"],
                "variant": match["variant"]["name"], "scope": deepcopy(match["scope"]), "created_at": _now(),
                "source_type": "OBSERVED" if data.get("match_confirmed") else "UNKNOWN", "fact_kind": "SUPPLIER_QUOTE"})
            return identity, True
        return self._change(opportunity_id, expected_revision, "quote:"+match_id, payload, change, request_id=request_id)

    def _demand_record(self, value, data, *, tx=None):
        scope = opportunity_research_scope(value)
        record = deepcopy(data)
        if data["source"] == "market_import":
            from app.services.market_import_service import MarketImportStore
            store = MarketImportStore(self.db.path)
            if tx is None:
                imported = store.get(data["import_id"])
            else:
                from app.services.market_import_service import NAMESPACE
                row = tx.get(NAMESPACE, data["import_id"])
                imported = store._public(row.payload, row.id) if row else None
            if not imported or imported["marketplace"] != "US" or _key(imported["keyword"]) != scope["keyword"]:
                raise OpportunityError("IMPORT_SCOPE_MISMATCH", "具名报告须匹配当前美国站关键词")
            metric = next((item for item in imported.get("available_metrics", []) if item["metric_id"] == data["metric_id"]), None)
            if metric is None: raise OpportunityError("IMPORT_METRIC_MISSING", "报告中没有该指标")
            record.update(metric=metric["metric"], value=metric["value"], period=metric.get("period") or data.get("period", ""),
                data_mode=imported.get("data_mode", "unknown"), source_type=metric.get("source_type", "UNKNOWN"),
                source_reference=imported.get("source_reference", ""), captured_at=imported.get("captured_at"),
                import_snapshot=deepcopy(imported), metric_snapshot=deepcopy(metric))
        elif data["source"] == "amazon_badge":
            badge = record["amazon_badge"]
            badge["asin"] = badge["asin"].upper()
            if badge.get("label"):
                badge["label"] = badge["label"].upper()
            if not any(row["asin"] == badge["asin"] and row.get("scope") == scope and row["role"] != "excluded"
                       for row in value["references"]):
                raise OpportunityError("BADGE_REFERENCE_REQUIRED", "请选择当前范围内的参考商品")
            record.update(source_type="OBSERVED", data_mode="observed",
                          period="Amazon 商品页近一个月" if badge.get("label") else "Amazon 商品页当日",
                          source_reference=f"https://www.amazon.com/dp/{badge['asin']}", metric=None, value=None)
        else:
            record["source_type"] = {"observed": "OBSERVED", "estimated": "INFERRED", "unknown": "UNKNOWN"}[data.get("data_mode", "unknown")]
        record.update(evidence_id=str(uuid.uuid4()), scope=scope, recorded_at=_now(),
            is_demand_evidence=bool(record.get("source_type") == "OBSERVED" and record.get("value") is not None
                and record.get("metric") in {"SEARCH_VOLUME", "UNITS_SOLD", "CONVERSION_RATE"}
                and record.get("period") and record.get("captured_at") and record.get("source_reference")))
        return record

    def add_demand_evidence(self, opportunity_id, payload, *, expected_revision, request_id):
        from app.schemas.opportunity import OpportunityDemandCreate
        payload = OpportunityDemandCreate(**{**payload, "request_id": request_id}).model_dump(mode="json", exclude={"request_id"})
        if payload["amazon_badge"] is None:
            payload.pop("amazon_badge")
        elif payload["amazon_badge"].get("promo_price_usd") is None:
            payload["amazon_badge"].pop("promo_price_usd", None)
        def change(value, data, _tx):
            record = self._demand_record(value, data)
            value["demand_evidence"].append(record)
            return record["evidence_id"], True
        return self._change(opportunity_id, expected_revision, "demand_evidence", payload, change, request_id=request_id)

    def bind_demand_series(self, opportunity_id, payload, *, expected_revision, request_id):
        from app.services.opportunity_demand_series import build_demand_series
        def change(value, data, _tx):
            evidence = self._demand_record(value, {"source": "market_import", **data})
            series = build_demand_series(evidence)
            existing = value.setdefault("demand_series", [])
            if series in existing:
                return data["import_id"], False
            value["demand_series"] = [row for row in existing if not (
                row["scope"] == series["scope"] and row["metric"] == series["metric"]
            )] + [series]
            return data["import_id"], True
        return self._change(opportunity_id, expected_revision, "demand_series", payload, change, request_id=request_id)


market_opportunity_store = MarketOpportunityStore()
