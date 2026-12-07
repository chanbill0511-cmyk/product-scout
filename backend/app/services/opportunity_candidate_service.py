"""Atomic, replayable promotion of a frozen opportunity concept to a candidate.

No network work or inferred demand happens here. All copied facts keep their
original source/time/method; the candidate's existing decision gate still owns
sampling, cash, risk and execution eligibility.
"""
from copy import deepcopy
import uuid

from app.services.amazon_comparable import guard_benchmark
from app.services.opportunity_concept_analysis import build_concept_benchmark

from app.core.selection_db import SelectionDB, RevisionConflict, SelectionDatabaseError
from app.services.market_opportunity_service import (
    OPPORTUNITIES, OpportunityError, _hash, _now, opportunity_from_document,
    opportunity_storage_payload, opportunity_research_scope, find_concept_version,
    find_sourcing_match, find_opportunity_quote, check_quote_supplier,
)
from app.services.candidate_project_service import (
    CandidateProjectStore, CANDIDATE_NAMESPACE, CANDIDATE_SOURCE_INDEX,
    CandidateSourceConflict, _attach_source, _source_index_key,
    _set_candidate_index_owner, _project_from_document, project_evidence_scope,
    _storage_payload, _refresh_assessment, _append_assessment_snapshot, _ensure_assessment_snapshot,
)

from app.services.selection_trash import trash_status

REQUESTS = "opportunity_candidate_requests"
REUSE_REQUESTS = "opportunity_candidate_reuse_requests"


def _research_refs(opportunity, reference, *, scope_override=None, allowed_snapshot_ids=None):
    """Freeze scoped research as read-only context, never as candidate cost or clearance."""
    if not reference:
        return []
    asin = reference["asin"]
    scope = scope_override or opportunity_research_scope(opportunity)
    refs = []
    for record in opportunity.get("research_results", []):
        if allowed_snapshot_ids is not None and record.get("snapshot_id") not in allowed_snapshot_ids:
            continue
        if record.get("scope") != scope or record.get("operation") not in {"pricing", "fees", "restrictions"}:
            continue
        for key, component in (record.get("components") or {}).items():
            inputs = component.get("inputs") or {}
            operation = record["operation"]
            if operation == "pricing" and asin not in (inputs.get("asins") or []):
                continue
            if operation == "fees" and not any(q.get("asin") == asin for q in inputs.get("quotes") or []):
                continue
            if operation == "restrictions" and key != "restrictions_" + asin:
                continue
            evidence = component.get("last_success") or {}
            refs.append({"snapshot_id": record["snapshot_id"], "operation": operation, "component_key": key,
                         "status": component.get("status"), "asin": asin, "marketplace": "US",
                         "inputs": deepcopy(inputs), "observed_at": evidence.get("observed_at"),
                         "source_evidence_id": evidence.get("source_evidence_id"), "payload_hash": evidence.get("payload_hash"),
                         "account_scope": {"seller_id": inputs["seller_id"], "marketplace": "US"}
                                          if inputs.get("seller_id") else None,
                         "limitations": deepcopy(record.get("limitations") or []),
                         "payload": deepcopy(evidence.get("payload")), "interpretation": "REFERENCE_ONLY",
                         "is_cost_fact": False, "is_risk_clearance": False})
    return refs


def _origin_selection(origin):
    return {"concept_version_id": origin.get("concept_version_id"),
            "match_id": (origin.get("match_snapshot") or {}).get("match_id"),
            "quote_id": (origin.get("quote_snapshot") or {}).get("quote_id"),
            "primary_reference_id": (origin.get("primary_reference_snapshot") or {}).get("reference_id")}


def _legacy_research_refs(opportunity, project, origin):
    evidence = ((project.get("sections") or {}).get("evidence") or {}).get("opportunity_research_results") or []
    allowed = {item.get("snapshot_id") for item in evidence if item.get("scope") == origin.get("opportunity_scope")
               and item.get("snapshot_id")}
    archived = {item.get("snapshot_id") for item in opportunity.get("research_results") or []}
    refs = _research_refs(opportunity, origin.get("primary_reference_snapshot"),
                          scope_override=origin.get("opportunity_scope"), allowed_snapshot_ids=allowed)
    return refs, sorted(allowed - archived)


class OpportunityCandidateStore:
    def __init__(self, path=None):
        self.db = SelectionDB(path)
        self.candidates = CandidateProjectStore(self.db.path)

    def research_refs(self, opportunity_id, candidate_id):
        with self.db.read() as tx:
            candidate_doc = tx.get(CANDIDATE_NAMESPACE, candidate_id)
            if candidate_doc is None:
                raise OpportunityError("REUSE_CANDIDATE_NOT_FOUND", "候选不存在", 404)
            project = _project_from_document(candidate_doc)
            origin = project.get("opportunity_origin") or {}
            if origin.get("opportunity_id") != opportunity_id:
                raise OpportunityError("REUSE_CANDIDATE_OWNER_MISMATCH", "候选不属于该机会", 409)
            if "opportunity_research_refs" in project:
                return {"candidate_id": candidate_id, "candidate_revision": candidate_doc.revision,
                        "origin_conversion_id": origin.get("conversion_id"),
                        "refs": deepcopy(project["opportunity_research_refs"]),
                        "missing_snapshot_ids": [], "hydrated_legacy": False}
            opportunity_doc = tx.get(OPPORTUNITIES, opportunity_id)
            if opportunity_doc is None:
                raise OpportunityError("ORIGIN_UNAVAILABLE", "来源机会已删除，仍可查看候选内已保存的证据", 404)
            opportunity = opportunity_from_document(opportunity_doc)
            refs, missing = _legacy_research_refs(opportunity, project, origin)
            return {"candidate_id": candidate_id, "candidate_revision": candidate_doc.revision,
                    "origin_conversion_id": origin.get("conversion_id"), "refs": refs,
                    "missing_snapshot_ids": missing, "hydrated_legacy": True}

    def reuse_preview(self, opportunity_id, payload, *, expected_revision):
        from app.api.v1.opportunity_candidates import OpportunityCandidateReusePreview
        data = OpportunityCandidateReusePreview(**payload).model_dump(mode="json")
        with self.db.read() as tx:
            return self._reuse_plan(tx, opportunity_id, data, expected_revision=expected_revision)

    def reuse(self, opportunity_id, payload, *, request_id, expected_revision):
        from app.api.v1.opportunity_candidates import OpportunityCandidateReuse
        data = OpportunityCandidateReuse(**{**payload, "request_id": request_id}).model_dump(mode="json", exclude={"request_id"})
        signature = _hash(data)
        request_key = _hash([opportunity_id, "reuse", request_id])
        with self.db.write() as tx:
            previous = tx.get(REUSE_REQUESTS, request_key)
            if previous:
                if previous.payload["signature"] != signature:
                    raise OpportunityError("REUSE_REQUEST_CONFLICT", "同一请求不能提交不同内容", 409)
                opportunity_doc = tx.get(OPPORTUNITIES, opportunity_id)
                if opportunity_doc is None:
                    raise SelectionDatabaseError("Reuse request references missing opportunity")
                replay = self._replay(tx, previous.payload["candidate_id"], opportunity_from_document(opportunity_doc))
                current_origin = replay["project"].get("opportunity_origin") or {}
                if _origin_selection(current_origin) != {key: previous.payload["input"].get(key)
                        for key in ("concept_version_id", "match_id", "quote_id", "primary_reference_id")}:
                    raise OpportunityError("REUSE_SELECTION_NEEDS_REVIEW", "历史请求已提交成功，但后续复核改变了当前来源；请重新预览", 409,
                        project_id=previous.payload["candidate_id"], requested_selection={key: previous.payload["input"].get(key)
                        for key in ("concept_version_id", "match_id", "quote_id", "primary_reference_id")},
                        current_selection=_origin_selection(current_origin),
                        selection_current=False, request_replayed=True)
                replay.update(request_replayed=True, selection_current=True,
                              original_conversion_id=previous.payload["conversion_id"],
                              current_conversion_id=current_origin.get("conversion_id"))
                return replay
            plan = self._reuse_plan(tx, opportunity_id, data, expected_revision=expected_revision)
            if data["preview_token"] != plan["preview_token"]:
                raise OpportunityError("REUSE_PREVIEW_STALE", "预览已失效，请重新核对", 409)
            candidate_doc = tx.get(CANDIDATE_NAMESPACE, data["candidate_id"])
            opportunity_doc = tx.get(OPPORTUNITIES, opportunity_id)
            project = _project_from_document(candidate_doc)
            opportunity = opportunity_from_document(opportunity_doc)
            selection = plan["new_selection"]
            if not any(plan["changes"].values()):
                tx.insert(REUSE_REQUESTS, request_key, {"signature": signature, "candidate_id": data["candidate_id"],
                    "conversion_id": project["opportunity_origin"]["conversion_id"], "request_id": request_id,
                    "opportunity_id": opportunity_id, "input": data, "based_on_revision": opportunity_doc.revision}, created_at=_now())
                return {"project": project, "opportunity": opportunity, "reused": True, "invalidated": []}
            now = _now()
            old_origin = deepcopy(project["opportunity_origin"])
            if "opportunity_research_refs" in project:
                old_origin["research_refs"] = deepcopy(project["opportunity_research_refs"])
            else:
                old_origin["research_refs"], old_origin["research_refs_missing_snapshot_ids"] = _legacy_research_refs(
                    opportunity, project, old_origin)
            _append_assessment_snapshot(project, kind="opportunity_reuse_baseline", created_at=now)
            project.setdefault("opportunity_origin_history", []).append(old_origin)
            version, match, quote, reference = plan["_entities"]
            project.update(keyword=opportunity["keyword"], category=opportunity["category"],
                           asin=reference["asin"] if reference else "", target_price=version.get("target_price_usd"),
                           variant=deepcopy(version["variant"]), sales_unit=deepcopy(version["sales_unit"]))
            project["source"] = deepcopy(plan["_source"])
            project["source_1688_url"] = match["offer_url"]
            project["sections"]["cost"] = {}
            project["quote_selection_generation"] = int(project.get("quote_selection_generation") or 0) + 1
            supply = project["sections"].get("supply_chain") or {}
            for key in ("contactable_supplier", "purchase_cost", "moq", "confirmed_primary_supplier"):
                supply.pop(key, None)
            project["user_decision"] = None
            origin = self._origin(opportunity_id, opportunity_doc.revision, opportunity, version, match, quote, reference, project, now)
            project["opportunity_origin"] = origin
            project["opportunity_research_refs"] = _research_refs(opportunity, reference)
            if quote:
                self._append_quote(project, opportunity_id, version, match, quote)
            project["updated_at"] = now
            _refresh_assessment(project)
            _ensure_assessment_snapshot(project, kind="opportunity_reuse_change")
            saved_candidate = tx.replace(CANDIDATE_NAMESPACE, data["candidate_id"], _storage_payload(project),
                                         expected_revision=candidate_doc.revision, updated_at=now)
            project["revision"] = saved_candidate.revision
            conversion = {**selection, "conversion_id": origin["conversion_id"], "selection_hash": _hash(selection),
                          "project_id": data["candidate_id"], "based_on_revision": opportunity_doc.revision,
                          "scope": opportunity_research_scope(opportunity), "created_at": now}
            opportunity["conversions"].append(conversion)
            saved_opportunity = tx.replace(OPPORTUNITIES, opportunity_id, opportunity_storage_payload(opportunity),
                                           expected_revision=opportunity_doc.revision, updated_at=now)
            tx.insert(REUSE_REQUESTS, request_key, {"signature": signature, "candidate_id": data["candidate_id"],
                "conversion_id": origin["conversion_id"], "request_id": request_id,
                "opportunity_id": opportunity_id, "input": data, "based_on_revision": opportunity_doc.revision}, created_at=now)
            return {"project": project, "opportunity": opportunity_from_document(saved_opportunity),
                    "reused": True, "invalidated": plan["invalidated"]}

    def _reuse_plan(self, tx, opportunity_id, data, *, expected_revision):
        opportunity_doc = tx.get(OPPORTUNITIES, opportunity_id)
        if opportunity_doc is None:
            raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会不存在", 404)
        if opportunity_doc.revision != expected_revision:
            raise RevisionConflict(expected_revision, opportunity_doc.revision)
        candidate_doc = tx.get(CANDIDATE_NAMESPACE, data["candidate_id"])
        if candidate_doc is None:
            raise OpportunityError("REUSE_CANDIDATE_NOT_FOUND", "候选不存在", 404)
        if data.get("candidate_revision") is not None and candidate_doc.revision != data["candidate_revision"]:
            raise OpportunityError("REUSE_CANDIDATE_CHANGED", "候选已更新，请重新预览", 409)
        opportunity = opportunity_from_document(opportunity_doc)
        project = _project_from_document(candidate_doc)
        if (project.get("opportunity_origin") or {}).get("opportunity_id") != opportunity_id:
            raise OpportunityError("REUSE_CANDIDATE_OWNER_MISMATCH", "只能复用本机会建立的候选", 409)
        prior_origin = project["opportunity_origin"]
        prior_match = prior_origin.get("match_snapshot") or {}
        prior_version = prior_origin.get("concept_snapshot") or {}
        if prior_match:
            prior_physical = deepcopy(project)
            prior_physical.update(source={"offer_id": prior_match.get("offer_id")},
                                  variant=deepcopy(prior_version.get("variant")),
                                  sales_unit=deepcopy(prior_version.get("sales_unit")))
            if _source_index_key(prior_physical) != _source_index_key(project):
                raise OpportunityError("REUSE_CANDIDATE_SOURCE_DRIFT", "候选实物来源已独立变更，请核对后另行关联", 409)
        scope = opportunity_research_scope(opportunity)
        version = find_concept_version(opportunity, data["concept_version_id"])
        current = next((c for c in opportunity["concepts"] if c.get("current_version_id") == data["concept_version_id"]), None)
        selection = {key: data.get(key) for key in ("concept_version_id", "match_id", "quote_id", "primary_reference_id")}
        if not version or not current or version.get("scope") != scope:
            raise OpportunityError("CONCEPT_SCOPE_STALE", "请选择当前范围的最新方案版本")
        reference = None
        if data.get("primary_reference_id"):
            reference = next((r for r in version.get("reference_snapshots") or [] if r.get("reference_id") == data["primary_reference_id"]), None)
            live = next((r for r in opportunity["references"] if r.get("reference_id") == data["primary_reference_id"]), None)
            if not reference or not live or live.get("scope") != scope or live.get("role") == "excluded":
                raise OpportunityError("PRIMARY_REFERENCE_MISMATCH", "主参考须属于当前方案且未被排除")
        guard_benchmark(version, opportunity, reference)
        match = find_sourcing_match(opportunity, data.get("match_id")) if data.get("match_id") else None
        if not match or match.get("concept_version_id") != version["version_id"] or match.get("scope") != scope or match.get("match_status") == "rejected":
            raise OpportunityError("SOURCE_MATCH_MISMATCH", "复用须选择当前方案未排除的同一实物货源")
        quote = find_opportunity_quote(opportunity, data.get("quote_id")) if data.get("quote_id") else None
        if data.get("quote_id") and (not quote or quote.get("match_id") != match["match_id"] or quote.get("concept_version_id") != version["version_id"] or quote.get("scope") != scope):
            raise OpportunityError("QUOTE_SCOPE_MISMATCH", "报价须属于所选方案与货源匹配")
        check_quote_supplier(match, quote)
        source = {"kind": "OFFER_URL", "offer_id": match["offer_id"], "offer_url": match["offer_url"]}
        if match["source"]["kind"] == "CAPTURE":
            source = deepcopy(match.get("source_evidence") or {})
            if (not match.get("capture_validated") or source.get("kind") != "CAPTURE"
                    or source.get("offer_id") != match["offer_id"]
                    or source.get("capture_task_id") != match["source"]["capture_task_id"]
                    or source.get("offer_url") != match["offer_url"]):
                raise OpportunityError("CAPTURE_SOURCE_UNVERIFIED", "采集来源缺少有效的归档核对记录")
        target = deepcopy(project)
        target.update(source=source, variant=deepcopy(version["variant"]), sales_unit=deepcopy(version["sales_unit"]))
        if _source_index_key(target) != _source_index_key(project):
            raise OpportunityError("REUSE_SOURCE_IDENTITY_CHANGED", "实物货源或规格不同，请建立独立候选", 409)
        index = tx.get(CANDIDATE_SOURCE_INDEX, _source_index_key(project))
        if not index or index.payload.get("project_id") != data["candidate_id"]:
            raise SelectionDatabaseError("Candidate source index owner mismatch")
        old = _origin_selection(project.get("opportunity_origin") or {})
        changes = {"concept_version": old["concept_version_id"] != selection["concept_version_id"],
                   "match": old["match_id"] != selection["match_id"], "quote": old["quote_id"] != selection["quote_id"],
                   "primary_reference": old["primary_reference_id"] != selection["primary_reference_id"],
                   "target_price": project.get("target_price") != version.get("target_price_usd"),
                   "keyword": project.get("keyword") != opportunity["keyword"], "category": project.get("category") != opportunity["category"]}
        token = _hash([opportunity_id, opportunity_doc.revision, data["candidate_id"], candidate_doc.revision, selection,
                       _source_index_key(project), old])
        invalidated = ["cost", "user_decision"] if any(changes.values()) else []
        if changes["primary_reference"] or changes["keyword"] or changes["category"]:
            invalidated.append("candidate_scope_evidence")
        return {"candidate_id": data["candidate_id"], "candidate_revision": candidate_doc.revision,
                "opportunity_revision": opportunity_doc.revision, "preview_token": token, "same_source_identity": True,
                "old_selection": old, "new_selection": selection, "changes": changes, "invalidated": invalidated,
                "current_origin": deepcopy(project["opportunity_origin"]),
                "next_origin": {"concept_snapshot": deepcopy(version), "match_snapshot": deepcopy(match),
                                "quote_snapshot": deepcopy(quote), "primary_reference_snapshot": deepcopy(reference)},
                "research_refs": _research_refs(opportunity, reference), "_entities": (version, match, quote, reference), "_source": source}

    @staticmethod
    def _origin(opportunity_id, revision, opportunity, version, match, quote, reference, project, now):
        return {"opportunity_id": opportunity_id, "opportunity_revision": revision,
                "opportunity_scope": opportunity_research_scope(opportunity), "conversion_id": str(uuid.uuid4()),
                "concept_version_id": version["version_id"], "concept_snapshot": deepcopy(version),
                "match_snapshot": deepcopy(match), "quote_snapshot": deepcopy(quote),
                "primary_reference_snapshot": deepcopy(reference), "converted_at": now,
                "budget_usd": opportunity.get("budget_usd"), "fulfillment": opportunity.get("fulfillment"),
                "candidate_scope": project_evidence_scope(project),
                "concept_benchmark": build_concept_benchmark(opportunity, version, reference=reference)}

    def _append_quote(self, project, opportunity_id, version, match, quote):
        transferred = {**deepcopy(quote), "role": "PRIMARY",
            "match_confirmed": bool(quote["match_confirmed"] and match["match_status"] == "confirmed"),
            "original_supplier_moq": quote.get("moq"),
            "moq": max(quote.get("moq") or 0, quote.get("quantity_min") or 0) or None,
            "opportunity_origin": {"opportunity_id": opportunity_id, "concept_version_id": version["version_id"],
                                   "match_id": match["match_id"], "quote_id": quote["quote_id"]}}
        self.candidates._append_supplier_confirmation(project, transferred)

    def convert(self, opportunity_id, payload, *, request_id, expected_revision):
        # Validation is also enforced for internal callers, before taking a lock.
        from app.api.v1.opportunity_candidates import OpportunityCandidateCreate
        payload = OpportunityCandidateCreate(**{**payload, "request_id": request_id}).model_dump(
            mode="json", exclude={"request_id"})
        signature = _hash(payload)
        request_key = _hash([opportunity_id, request_id])
        selection = {key: payload.get(key) for key in (
            "concept_version_id", "match_id", "quote_id", "primary_reference_id")}
        identity = _hash(selection)
        with self.db.write() as tx:
            document = tx.get(OPPORTUNITIES, opportunity_id)
            if not document:
                raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会不存在", 404)
            opportunity = opportunity_from_document(document)
            previous = tx.get(REQUESTS, request_key)
            if previous:
                if previous.payload["signature"] != signature:
                    raise OpportunityError("CONVERSION_REQUEST_CONFLICT", "同一请求不能提交不同内容", 409)
                replay = self._replay(tx, previous.payload["project_id"], opportunity)
                current_origin = replay["project"].get("opportunity_origin") or {}
                if _origin_selection(current_origin) != selection:
                    raise OpportunityError("CONVERSION_SELECTION_NEEDS_REVIEW", "历史请求已提交成功，但后续复核改变了当前来源；请预览后显式重新采用", 409,
                        project_id=previous.payload["project_id"], requested_selection=selection,
                        current_selection=_origin_selection(current_origin),
                        selection_current=False, request_replayed=True)
                replay.update(request_replayed=True, selection_current=True,
                              original_conversion_id=previous.payload["conversion_id"],
                              current_conversion_id=current_origin.get("conversion_id"))
                return replay
            if document.revision != expected_revision:
                raise RevisionConflict(expected_revision, document.revision)
            # A fresh request for the same frozen selection reuses its candidate.
            conversion = next((c for c in reversed(opportunity["conversions"]) if c["selection_hash"] == identity
                               and trash_status(tx, CANDIDATE_NAMESPACE, c["project_id"]) != "purged"), None)
            now = _now()
            if conversion:
                result = self._replay(tx, conversion["project_id"], opportunity)
                if (result["project"].get("opportunity_origin") or {}).get("conversion_id") != conversion["conversion_id"]:
                    raise OpportunityError("CONVERSION_SELECTION_NEEDS_REVIEW", "该历史选择已被后续复核替换，请预览后显式重新采用", 409,
                        project_id=conversion["project_id"], requested_selection=selection,
                        current_selection=_origin_selection(result["project"]["opportunity_origin"]),
                        selection_current=False, request_replayed=False)
                self._request(tx, request_key, request_id, signature, payload, opportunity_id,
                              expected_revision, conversion["project_id"], conversion["conversion_id"], now)
                return result
            scope = opportunity_research_scope(opportunity)
            version = find_concept_version(opportunity, payload["concept_version_id"])
            current = next((c for c in opportunity["concepts"] if c["current_version_id"] == payload["concept_version_id"]), None)
            if not version or not current or version["scope"] != scope:
                raise OpportunityError("CONCEPT_SCOPE_STALE", "请选择当前范围的最新方案版本")
            reference = None
            if payload["primary_reference_id"]:
                reference = next((r for r in version.get("reference_snapshots", [])
                                  if r["reference_id"] == payload["primary_reference_id"]), None)
                live = next((r for r in opportunity["references"] if r["reference_id"] == payload["primary_reference_id"]), None)
                if not reference or not live or live["scope"] != scope or live["role"] == "excluded":
                    raise OpportunityError("PRIMARY_REFERENCE_MISMATCH", "主参考须属于当前方案且未被排除")
            guard_benchmark(version, opportunity, reference)
            match = find_sourcing_match(opportunity, payload["match_id"]) if payload["match_id"] else None
            if payload["match_id"] and (not match or match["concept_version_id"] != version["version_id"]
                    or match["scope"] != scope or match["match_status"] == "rejected"):
                raise OpportunityError("SOURCE_MATCH_MISMATCH", "供货匹配须属于所选方案且未被排除")
            quote = find_opportunity_quote(opportunity, payload["quote_id"]) if payload["quote_id"] else None
            if payload["quote_id"] and (not quote or not match or quote["match_id"] != match["match_id"]
                    or quote["concept_version_id"] != version["version_id"] or quote["scope"] != scope):
                raise OpportunityError("QUOTE_SCOPE_MISMATCH", "报价须属于所选方案与供货匹配")
            check_quote_supplier(match, quote)
            project = self.candidates._new_project({"name": payload["name"] or version["name"],
                "keyword": opportunity["keyword"], "category": opportunity["category"], "target_market": "US",
                "asin": reference["asin"] if reference else "", "target_price": version.get("target_price_usd")})
            project.update(variant=deepcopy(version["variant"]), sales_unit=deepcopy(version["sales_unit"]))
            if match:
                source = {"kind": "OFFER_URL", "offer_id": match["offer_id"], "offer_url": match["offer_url"]}
                if match["source"]["kind"] == "CAPTURE":
                    source = deepcopy(match.get("source_evidence") or {})
                    if (not match.get("capture_validated") or source.get("kind") != "CAPTURE"
                            or source.get("offer_id") != match["offer_id"]
                            or source.get("capture_task_id") != match["source"]["capture_task_id"]
                            or source.get("offer_url") != match["offer_url"]):
                        raise OpportunityError("CAPTURE_SOURCE_UNVERIFIED", "采集来源缺少有效的归档核对记录")
                _attach_source(project, source, version["variant"], version["sales_unit"])
                project["source_generation"] = 1
                key = _source_index_key(project)
                existing = tx.get(CANDIDATE_SOURCE_INDEX, key)
                owner = existing.payload.get("project_id") if existing else None
                if owner:
                    raise CandidateSourceConflict(owner)
                _set_candidate_index_owner(tx, CANDIDATE_SOURCE_INDEX, key, project["project_id"], previous_owner=None, now=now)
            origin = self._origin(opportunity_id, document.revision, opportunity, version, match, quote, reference, project, now)
            project["opportunity_origin"] = origin
            project["opportunity_research_refs"] = _research_refs(opportunity, reference)
            from app.services.opportunity_profit_screen import active_profit_screen, inherited_cost
            trial = active_profit_screen(opportunity, version["version_id"])
            if trial and (not quote or quote["quote_id"] in trial["context"]["quotes"]):
                cost = inherited_cost(trial, project_evidence_scope(project))
                if cost:
                    project["sections"]["cost"] = cost
            if quote:
                transferred = {**deepcopy(quote), "role": "PRIMARY",
                    "match_confirmed": bool(quote["match_confirmed"] and match["match_status"] == "confirmed"),
                    "original_supplier_moq": quote.get("moq"),
                    "moq": max(quote.get("moq") or 0, quote.get("quantity_min") or 0) or None,
                    "opportunity_origin": {"opportunity_id": opportunity_id, "concept_version_id": version["version_id"],
                                           "match_id": match["match_id"], "quote_id": quote["quote_id"]}}
                self.candidates._append_supplier_confirmation(project, transferred)
            self._transfer_evidence(project, opportunity, reference)
            saved = self.candidates._insert_project(tx, project)
            conversion = {**selection, "conversion_id": origin["conversion_id"], "selection_hash": identity,
                "project_id": saved["project_id"], "based_on_revision": document.revision, "scope": scope, "created_at": now}
            opportunity["conversions"].append(conversion)
            updated = tx.replace(OPPORTUNITIES, opportunity_id, opportunity_storage_payload(opportunity),
                                 expected_revision=document.revision, updated_at=now)
            self._request(tx, request_key, request_id, signature, payload, opportunity_id,
                          expected_revision, saved["project_id"], conversion["conversion_id"], now)
            return {"project": saved, "opportunity": opportunity_from_document(updated), "reused": False}

    @staticmethod
    def _request(tx, key, request_id, signature, payload, opportunity_id, revision, project_id, conversion_id, now):
        tx.insert(REQUESTS, key, {"request_id": request_id, "signature": signature, "input": payload,
            "opportunity_id": opportunity_id, "based_on_revision": revision,
            "project_id": project_id, "conversion_id": conversion_id}, created_at=now)

    @staticmethod
    def _replay(tx, project_id, opportunity):
        document = tx.get(CANDIDATE_NAMESPACE, project_id)
        if not document:
            status = trash_status(tx, CANDIDATE_NAMESPACE, project_id)
            if status == "trashed":
                raise OpportunityError("CANDIDATE_TRASHED", "该候选在回收站，请先恢复或清空后重新创建", 409)
            if status == "purged":
                raise OpportunityError("CANDIDATE_PURGED", "该请求原先创建的候选已清空，请使用新的请求", 410)
            raise SelectionDatabaseError("Opportunity conversion references a missing candidate")
        return {"project": _project_from_document(document), "opportunity": opportunity, "reused": True}

    def _transfer_evidence(self, project, opportunity, reference):
        scope = opportunity_research_scope(opportunity)
        records = [deepcopy(e) for e in opportunity["demand_evidence"] if e["scope"] == scope]
        project["sections"]["evidence"]["opportunity_demand_records"] = records
        for record in records:
            provenance = {"opportunity_id": opportunity["opportunity_id"], "evidence_id": record["evidence_id"]}
            candidate_scope = project_evidence_scope(project)
            if record["source"] == "market_import":
                imported, metric = record["import_snapshot"], record["metric_snapshot"]
                binding = {key: imported.get(key) for key in ("import_id", "display_name", "platform", "marketplace",
                    "report_date", "captured_at", "imported_at", "raw_file_hash", "raw_download_url", "parser_version",
                    "import_type", "data_mode", "source_reference")}
                binding.update(keyword=candidate_scope["keyword"], metric=deepcopy(metric), period=record.get("period"),
                    period_source="IMPORT" if metric.get("period") else "USER_REVIEW", competition_summary=None,
                    review_reason=record.get("summary", ""), competition_observation=record.get("competition_observation", ""),
                    opportunity_origin=provenance)
                self.candidates._append_market_import_binding(project, binding)
            elif record.get("captured_at") and not record.get("review_warning") and record.get("source") != "amazon_badge":
                self.candidates._append_demand_evidence(project, {"source": "MANUAL", "data_mode": record["data_mode"],
                    "reference": record["source_reference"], "captured_at": record["captured_at"], "marketplace": "US",
                    "keyword": candidate_scope["keyword"], "observations": {key: record.get(key) for key in (
                        "summary", "metric", "value", "period", "competition_sample_size", "competition_observation")},
                    "review_reason": record.get("summary", ""), "limitations": "适用范围及来源方法沿用机会原记录",
                    "opportunity_origin": provenance})
        # Only the chosen reference's original v2 bundle belongs on this candidate.
        # Other references, price observations and fee estimates remain research evidence.
        project["sections"]["evidence"]["opportunity_research_results"] = [
            {"snapshot_id": r["snapshot_id"], "operation": r["operation"], "scope": deepcopy(r["scope"])}
            for r in opportunity["research_results"] if r["scope"] == scope]
        if reference:
            for result in opportunity["research_results"]:
                if result["scope"] != scope or result.get("operation") != "reference_enrichment":
                    continue
                bundle = ((result.get("components", {}).get("reference_" + reference["asin"]) or {}).get("last_success") or {}).get("payload")
                if bundle and bundle.get("asin") == reference["asin"] and bundle.get("marketplace") == "US":
                    self.candidates._attach_amazon_api_snapshot(project, deepcopy(bundle), [])


opportunity_candidate_store = OpportunityCandidateStore()
