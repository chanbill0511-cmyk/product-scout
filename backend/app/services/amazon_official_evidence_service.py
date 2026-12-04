"""Amazon 官方目录、评价/退货与上架约束证据聚合。"""
from __future__ import annotations

import json
import asyncio
import sqlite3
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any, Optional

from app.integrations.sp_api import sp_api, sp_api_error_code, SPAPIError, EmptySPAPIResponse
from app.services.integration_runtime_service import RuntimeDenied
from app.services.amazon_official_normalizer import content_hash, normalize_topics, schema_requirements


DEFAULT_CACHE_PATH = Path(__file__).resolve().parents[3] / "data" / "amazon_official_cache.db"
MARKETPLACE_IDS = {
    "US": "ATVPDKIKX0DER",
    "CA": "A2EUQ1WTGCTBG2",
    "MX": "A1AM78C64UM0Y8",
    "UK": "A1F83G8C2ARO7P",
    "DE": "A1PA6795UKMFR9",
    "FR": "A13V1IB3VIYZZH",
    "IT": "APJ6JRA9NG5V4",
    "ES": "A1RKKUPIHCS9HS",
    "JP": "A1VC38T7YXB528",
}
MARKETPLACE_LOCALES = {
    "US": "en_US",
    "CA": "en_CA",
    "MX": "es_MX",
    "UK": "en_GB",
    "DE": "de_DE",
    "FR": "fr_FR",
    "IT": "it_IT",
    "ES": "es_ES",
    "JP": "ja_JP",
}


class AmazonOfficialEvidenceService:
    def __init__(self, cache_path: Optional[Path] = None):
        self.cache_path = Path(cache_path or DEFAULT_CACHE_PATH)
        self._component_locks = {}

    async def refresh(self, *, asin: str, marketplace: str = "US", seller_account_alias: str = "default",
                      browse_node_id: str = "", product_type: str = "", force_refresh: bool = False,
                      on_component=None, include_review_impact: bool = False) -> dict:
        marketplace = str(marketplace or "US").strip().upper()
        marketplace_id = MARKETPLACE_IDS.get(marketplace, marketplace)
        alias = str(seller_account_alias or "default").strip().replace("|", "_")[:100] or "default"
        asin, browse_node_id, product_type = str(asin or "").strip().upper(), str(browse_node_id or "").strip(), str(product_type or "").strip()
        if not asin and not browse_node_id:
            raise ValueError("拉取 Amazon 官方证据前必须填写 ASIN 或 Browse Node")
        generation = sp_api.credential_scope
        stop_code = None
        snapshot = dict(schema="amazon_official_bundle.v2", snapshot_id=str(uuid.uuid4()),
            source_type="AMAZON_OFFICIAL_API_BUNDLE", source_mode="SP_API", asin=asin,
            marketplace=marketplace, marketplace_id=marketplace_id, seller_account_alias=alias,
            locale=MARKETPLACE_LOCALES.get(marketplace, "unknown"), browse_node_id=browse_node_id,
            product_type=product_type, captured_at=None, assembled_at=_now_iso(), components={},
            cache_policy=dict(catalog_hours=24, customer_feedback_days=7, product_type_days=7,
                              customer_feedback_keying="credential+seller_account+marketplace+endpoint+entity"),
            cache_hits={}, errors=[], warnings=[], catalog=None, customer_feedback=None, product_type_definition=None)
        definitions = {
            "catalog": ("asin", asin, timedelta(hours=24)),
            "item_review_topics": ("asin", asin, timedelta(days=7)),
            **({"item_review_topics_impact": ("asin", asin, timedelta(days=7))} if include_review_impact else {}),
            "item_review_trends": ("asin", asin, timedelta(days=7)),
            "browse_node_review_topics": ("browse_node", browse_node_id, timedelta(days=7)),
            "browse_node_review_trends": ("browse_node", browse_node_id, timedelta(days=7)),
            "browse_node_return_topics": ("browse_node", browse_node_id, timedelta(days=7)),
            "browse_node_return_trends": ("browse_node", browse_node_id, timedelta(days=7)),
            "product_type_definition": ("product_type", product_type, timedelta(days=7)),
        }
        for name, (entity_type, entity_id, _) in definitions.items():
            snapshot['components'][name] = dict(operation=name, entity_type=entity_type, entity_id=entity_id,
                marketplace=marketplace_id, requested=bool(entity_id), status="not_attempted" if entity_id else "not_requested",
                last_attempt=None, last_success=None, cache_hit=False)

        def check_scope():
            if sp_api.credential_scope != generation:
                raise SPAPIError("CREDENTIAL_SCOPE_CHANGED")

        async def emit():
            check_scope()
            self._project_components(snapshot)
            if on_component:
                await on_component(deepcopy(snapshot))
            check_scope()

        async def collect(name, entity_type, entity_id, ttl, fetcher):
            nonlocal stop_code
            component = snapshot['components'][name]
            component.update(entity_type=entity_type, entity_id=entity_id, requested=bool(entity_id))
            if not entity_id:
                component['status'] = 'not_requested'
                await emit()
                return
            key = self._cache_key(name, alias, marketplace_id, entity_id, generation)
            lock = self._component_locks.setdefault(key, asyncio.Lock())
            # Single flight per exact account/market/endpoint/entity. No DB transaction spans IO.
            async with lock:
                check_scope()
                previous = self._get_cache_record(key, allow_expired=True)
                stored = deepcopy((previous or {}).get('value') or {})
                success = stored.get('last_success')
                if success:
                    component['last_success'] = success
                fresh = success and success.get('expires_at') and success['expires_at'] > _now_iso()
                # Only successful endpoints receive a seven-day reuse window; failures remain retryable.
                may_reuse = fresh and (stored.get('status') in {'available', 'empty'} or (stored.get('status') == 'unresolved' and ((success.get('payload') or {}).get('schema_resolution') or {}).get('checksum_verified') is True))
                if may_reuse and (not force_refresh or name not in {'catalog', 'product_type_definition'}):
                    component.update(status=stored['status'], last_attempt=stored.get('last_attempt'), cache_hit=True)
                elif stop_code:
                    component.update(status='not_attempted', cache_hit=False,
                        last_attempt=dict(attempted_at=_now_iso(), status='not_attempted',
                                          attempted=False, error_code=stop_code, http_status=None))
                else:
                    component.update(status='running', cache_hit=False)
                    await emit()
                    attempted_at = _now_iso()
                    try:
                        value = await fetcher()
                        check_scope()
                        observed_at = _now_iso()
                        empty = isinstance(value, EmptySPAPIResponse)
                        payload_hash = content_hash(value)
                        transport = getattr(value, 'response_metadata', None) or getattr(value.get('payload') if isinstance(value, dict) else None, 'response_metadata', None) or {}
                        resolution = (value.get('schema_resolution') or {}) if isinstance(value, dict) else {}
                        status = 'unresolved' if name == 'product_type_definition' and resolution.get('status') != 'resolved' else 'empty' if empty else 'available'
                        component.update(status=status, last_success=dict(
                            source_evidence_id='evidence_'+content_hash([name, marketplace_id, entity_id, generation, payload_hash])[:24],
                            evidence_version=payload_hash, payload_hash=payload_hash, payload=deepcopy(value),
                            parser_version='amazon-official-normalizer.v2', http_status=transport.get('http_status'), request_id=transport.get('request_id'),
                            observed_at=observed_at, report_period=extract_feedback_report_periods({name: value}) or None,
                            expires_at=(datetime.now(timezone.utc)+ttl).isoformat()),
                            last_attempt=dict(attempted_at=attempted_at, status=status, attempted=True, error_code=None,
                                              http_status=transport.get('http_status', 204 if empty else 200), request_id=transport.get('request_id'), parser_version='amazon-official-normalizer.v2'))
                    except Exception as exc:
                        check_scope()
                        code = sp_api_error_code(exc)
                        if isinstance(exc, RuntimeDenied):
                            stop_code = code
                        status = ('forbidden' if code == 'HTTP_403' else 'rate_limited' if code in {'HTTP_429', 'INTEGRATION_BUDGET_EXHAUSTED', 'INTEGRATION_BUSY', 'OPERATION_BUDGET_EXHAUSTED', 'INTEGRATION_JOB_BUDGET_EXHAUSTED'}
                                  else 'unsupported' if code in {'HTTP_404', 'HTTP_501'} else 'failed')
                        component.update(status=status, last_attempt=dict(attempted_at=attempted_at,
                            status=status, error_code=code, attempted=False if isinstance(exc, RuntimeDenied) else True if code.startswith('HTTP_') else None,
                            http_status=int(code[5:]) if code.startswith('HTTP_') and code[5:].isdigit() else None))
                    self._set_cache(key, dict(value=component, cached_at=_now_iso(),
                        cache_expires_at=(component.get('last_success') or {}).get('expires_at') or _now_iso()))
            # Callback failures are outside fetch handling: stop immediately, never turn them into provider errors.
            await emit()

        async def catalog():
            return await sp_api.get_catalog_item_official(asin, marketplace_id)
        await collect('catalog', 'asin', asin, timedelta(hours=24), catalog)
        catalog_component = snapshot['components']['catalog']
        if catalog_component['status'] == 'available':
            identity = _catalog_identity(((catalog_component.get('last_success') or {}).get('payload') or {}).get('payload') or {})
            browse_node_id = browse_node_id or identity.get('browse_node_id') or ''
            product_type = product_type or identity.get('product_type') or ''
            snapshot.update(browse_node_id=browse_node_id, product_type=product_type)
            for name, component in snapshot['components'].items():
                inferred_id = browse_node_id if name.startswith('browse_node_') else product_type if name == 'product_type_definition' else None
                if inferred_id and not component['requested']:
                    component.update(entity_id=inferred_id, requested=True, status='not_attempted')
            await emit()
        for name in definitions:
            if name in {'catalog', 'product_type_definition'}:
                continue
            entity_type = 'asin' if name.startswith('item_') else 'browse_node'
            entity_id = asin if entity_type == 'asin' else browse_node_id
            async def feedback(name=name, entity_id=entity_id):
                return await sp_api.get_customer_feedback_component_official(name, marketplace_id=marketplace_id, entity_id=entity_id)
            await collect(name, entity_type, entity_id, timedelta(days=7), feedback)

        async def definition():
            value = await sp_api.get_product_type_definition_official(product_type, marketplace_id)
            check_scope()
            descriptor = (value.get('payload') or {}).get('schema') or {}
            try:
                document = await sp_api.download_product_type_schema(descriptor, marketplace_id=marketplace_id)
                check_scope()
                value['schema_document'] = document
                value['schema_document_hash'] = content_hash(document)
                value['schema_resolution'] = schema_requirements(document)
                value['schema_resolution']['checksum_verified'] = True
            except Exception as exc:
                check_scope()
                value['schema_resolution'] = dict(status='unresolved', requirements=[], checksum_verified=False,
                    limitations=[sp_api_error_code(exc)])
            # Presigned URL credentials are transport-only; never archive their query.
            for name in ('schema', 'metaSchema'):
                link = ((value.get('payload') or {}).get(name) or {}).get('link') or {}
                if isinstance(link.get('resource'), str):
                    parsed = urlsplit(link['resource'])
                    link['resource'] = parsed._replace(query='', fragment='').geturl()
            return value
        await collect('product_type_definition', 'product_type', product_type, timedelta(days=7), definition)
        await emit()
        return snapshot

    @staticmethod
    def _project_components(snapshot):
        components = snapshot['components']
        success_status = {'available', 'empty'}
        available = {key: (value.get('last_success') or {}).get('payload')
                     for key, value in components.items() if value['status'] in success_status}
        snapshot['catalog'] = available.get('catalog')
        snapshot['product_type_definition'] = available.get('product_type_definition')
        ptd = components['product_type_definition']
        snapshot['schema_resolution'] = (((ptd.get('last_success') or {}).get('payload') or {}).get('schema_resolution')
            or dict(status='unresolved', requirements=[], limitations=['PRODUCT_TYPE_SCHEMA_UNAVAILABLE']))
        feedback = {key: value for key, value in available.items() if key not in {'catalog', 'product_type_definition'}}
        expected = [key for key, value in components.items() if value['requested']]
        failures = {key: ((value.get('last_attempt') or {}).get('error_code') or value['status'].upper())
                    for key, value in components.items() if value['requested'] and value['status'] not in success_status}
        feedback_failures = {key: value for key, value in failures.items() if key not in {'catalog', 'product_type_definition'}}
        feedback_components = [value for key, value in components.items() if key not in {'catalog', 'product_type_definition'} and value['requested']]
        feedback_successes = [value['last_success'] for value in feedback_components if value['status'] in success_status]
        snapshot['customer_feedback'] = dict(source='AMAZON_CUSTOMER_FEEDBACK_API', asin=snapshot['asin'],
            browse_node_id=snapshot['browse_node_id'], marketplace_id=snapshot['marketplace_id'], results=feedback,
            errors=feedback_failures, complete=bool(feedback_components) and not feedback_failures,
            available_endpoints=sorted(feedback), failed_endpoints=sorted(feedback_failures),
            coverage_limitations=['部分 Customer Feedback 端点不可用'] if feedback_failures else [],
            refresh_interval_days=7, cached_at=min((x['observed_at'] for x in feedback_successes), default=None),
            next_refresh_at=min((x['expires_at'] for x in feedback_successes), default=None),
            report_periods=extract_feedback_report_periods(feedback)) if feedback_successes else None
        snapshot['errors'] = [dict(source=key, message=value) for key, value in failures.items()]
        snapshot['expected_components'] = expected
        snapshot['status'] = ('complete' if expected and not failures else 'partial' if available else 'unavailable')
        snapshot['is_scoring_eligible'] = False
        snapshot['available_for_research'] = any(value['status'] == 'available' and bool((value.get('last_success') or {}).get('payload')) for value in components.values())
        times = [value['last_success']['observed_at'] for value in components.values()
                 if value['status'] in success_status and value.get('last_success')]
        snapshot['captured_at'] = min(times) if times else None
        snapshot['cache_hits'] = {key: value['cache_hit'] for key, value in components.items() if value['requested']}
        snapshot['cache_hits']['customer_feedback_asin'] = all(components[key]['cache_hit'] for key in ('item_review_topics', 'item_review_trends')) if snapshot['asin'] else False
        if snapshot.get('browse_node_id'):
            snapshot['cache_hits']['customer_feedback_browse_node'] = all(components[key]['cache_hit'] for key in components if key.startswith('browse_node_'))
        snapshot['review_topics'] = normalize_topics(components, 'review')
        snapshot['return_topics'] = normalize_topics(components, 'return')
        snapshot['listing_requirements'] = deepcopy(snapshot['schema_resolution'].get('requirements') or [])

    async def _get_or_fetch(self, key: str, *, credential_scope, ttl: timedelta, force_refresh: bool, fetcher):
        if sp_api.credential_scope != credential_scope:
            raise RuntimeError("SP-API 凭证已变更，请重新发起请求")
        if not force_refresh and credential_scope:
            cached = self._get_cache_record(key)
            if cached is not None:
                return deepcopy(cached["value"]), True, {
                    "cached_at": cached["cached_at"],
                    "expires_at": cached["expires_at"],
                }
        value = await fetcher()
        if sp_api.credential_scope != credential_scope:
            raise RuntimeError("SP-API 凭证已变更，请重新发起请求")
        cached_at = _now_iso()
        expires_at = (datetime.now(timezone.utc) + ttl).isoformat()
        self._set_cache(
            key,
            {
                "value": value,
                "cached_at": cached_at,
                "cache_expires_at": expires_at,
            },
        )
        return value, False, {"cached_at": cached_at, "expires_at": expires_at}

    def _cache_key(self, namespace: str, seller_account_alias: str, marketplace_id: str, entity_id: str, credential_scope: Optional[str]) -> str:
        return "|".join((namespace, seller_account_alias, marketplace_id, entity_id, credential_scope or "unconfigured"))

    def _get_cache(self, key: str) -> Optional[dict]:
        record = self._get_cache_record(key)
        return deepcopy(record["value"]) if record else None

    def historical_us_topics(self, entities: set[tuple[str, str]]) -> dict:
        """Summarize previously observed topics under the current credential scope."""
        generation = sp_api.credential_scope
        if not generation or not self.cache_path.is_file():
            return {}
        keys = {self._cache_key(endpoint, "default", MARKETPLACE_IDS["US"], entity, generation): (endpoint, entity)
                for endpoint, entity in entities if endpoint in {"item_review_topics", "browse_node_return_topics"}}
        if not keys:
            return {}
        pending = sorted(keys)
        result = {}
        with sqlite3.connect(self.cache_path.resolve().as_uri() + "?mode=ro", uri=True) as connection:
            if not connection.execute("SELECT 1 FROM sqlite_schema WHERE name = 'amazon_official_cache'").fetchone():
                return {}
            for offset in range(0, len(pending), 200):
                batch = pending[offset:offset + 200]
                placeholders = ",".join("?" for _ in batch)
                for key, raw in connection.execute(
                    f"SELECT cache_key, value_json FROM amazon_official_cache WHERE cache_key IN ({placeholders})", batch,
                ):
                    endpoint, entity = keys[key]
                    try:
                        component = json.loads(raw)
                    except (TypeError, ValueError):
                        continue
                    evidence = component.get("last_success") or {}
                    if not evidence.get("source_evidence_id") or not evidence.get("report_period"):
                        continue
                    kind = "review" if endpoint == "item_review_topics" else "return"
                    topics = normalize_topics({endpoint: {**component, "status": "available"}}, kind)
                    result[endpoint, entity] = [
                        {name: topic[name] for name in ("topic", "kind", "entity_id", "source_evidence_id", "report_period")}
                        for topic in topics if topic["sentiment"] in {"negative", "return"}
                    ]
        return result if sp_api.credential_scope == generation else {}

    def _get_cache_record(self, key: str, *, allow_expired: bool = False) -> Optional[dict]:
        self._ensure_cache_table()
        with sqlite3.connect(self.cache_path) as connection:
            row = connection.execute(
                "SELECT value_json, cached_at, expires_at FROM amazon_official_cache WHERE cache_key=?",
                (key,),
            ).fetchone()
        record = {
            "value": json.loads(row[0]),
            "cached_at": row[1],
            "expires_at": row[2],
        } if row else None
        if not record:
            return None
        try:
            expires = datetime.fromisoformat(str(record.get("expires_at")).replace("Z", "+00:00"))
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if not allow_expired and datetime.now(timezone.utc) >= expires:
                return None
        except (TypeError, ValueError):
            return None
        return record

    def _set_cache(self, key: str, value: dict) -> None:
        self._ensure_cache_table()
        namespace, _seller_account_alias, marketplace_id, entity_id = (
            key.split("|", 4) + ["", "", "", ""]
        )[:4]
        with sqlite3.connect(self.cache_path) as connection:
            connection.execute(
                """
                INSERT INTO amazon_official_cache (
                    cache_key, namespace, marketplace_id, entity_id,
                    value_json, cached_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    value_json=excluded.value_json,
                    cached_at=excluded.cached_at,
                    expires_at=excluded.expires_at
                """,
                (
                    key,
                    namespace,
                    marketplace_id,
                    entity_id,
                    json.dumps(value.get("value"), ensure_ascii=False),
                    value.get("cached_at"),
                    value.get("cache_expires_at"),
                ),
            )

    def _ensure_cache_table(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.cache_path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS amazon_official_cache (
                    cache_key TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    marketplace_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    cached_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_amazon_cache_due ON amazon_official_cache(namespace, expires_at)"
            )


def _catalog_identity(payload: dict) -> dict:
    product_type = ""
    product_types = payload.get("productTypes") or []
    if product_types:
        product_type = str(product_types[0].get("productType") or "")

    browse_node_id = ""
    classifications = payload.get("classifications") or []
    for group in classifications:
        nodes = group.get("classifications") or []
        if nodes:
            node = nodes[-1]
            browse_node_id = str(
                node.get("classificationId")
                or node.get("browseNodeId")
                or node.get("classificationId")
                or ""
            )
            if browse_node_id:
                break
    return {"product_type": product_type, "browse_node_id": browse_node_id}


def extract_feedback_topics(payload: dict, topic_kind: str) -> list[dict]:
    """Compatibility pure projection; retain endpoint/entity/polarity identities."""
    components = {}
    for endpoint, data in payload.items():
        if not isinstance(data, dict):
            continue
        entity_type = 'asin' if endpoint.startswith('item_') else 'browse_node'
        entity_id = data.get('asin') if entity_type == 'asin' else data.get('browseNodeId')
        digest = content_hash(data)
        components[endpoint] = dict(status='available', entity_type=entity_type,
            entity_id=entity_id, marketplace=data.get('marketplaceId'), last_success=dict(payload=data,
                payload_hash=digest, evidence_version=digest,
                source_evidence_id='evidence_'+content_hash([endpoint, entity_id, digest])[:24],
                report_period=extract_feedback_report_periods({endpoint:data}) or None))
    return normalize_topics(components, 'return' if topic_kind == 'return' else 'review')


def extract_feedback_report_periods(payload: dict) -> list[dict]:
    """从各 Customer Feedback 原始响应中提取可展示的报告周期。"""
    periods: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for endpoint, data in payload.items():
        candidates: list[dict] = []
        _collect_period_objects(data, candidates)
        for candidate in candidates:
            start = str(
                candidate.get("startDate")
                or candidate.get("start_date")
                or candidate.get("fromDate")
                or ""
            )
            end = str(
                candidate.get("endDate")
                or candidate.get("end_date")
                or candidate.get("toDate")
                or ""
            )
            label = str(
                candidate.get("reportPeriod")
                or candidate.get("reportingPeriod")
                or candidate.get("period")
                or ""
            )
            key = (str(endpoint), start, end or label)
            if key in seen:
                continue
            seen.add(key)
            periods.append({
                "endpoint": endpoint,
                "start_date": start or None,
                "end_date": end or None,
                "label": label or None,
            })
    return periods[:30]


def extract_listing_requirements(payload: dict) -> list[dict]:
    schema = payload.get("schema") or {}
    required = schema.get("required") or []
    properties = schema.get("properties") or {}
    requirements = []
    for name in required:
        metadata = properties.get(name) or {}
        requirements.append({
            "field": name,
            "title": metadata.get("title") or name,
            "description": metadata.get("description") or "",
            "required": True,
        })
    return requirements[:100]


def build_official_followup_tasks(snapshot: dict) -> list[dict]:
    tasks = []
    def details(topic, deliverable):
        return dict(source_snapshot_id=snapshot.get('snapshot_id'), source_evidence_id=topic.get('source_evidence_id'),
            evidence_version=topic.get('evidence_version'), topic_id=topic.get('topic_id'), kind=topic.get('kind'),
            sentiment=topic.get('sentiment'), deliverable=deliverable, topic=deepcopy(topic))
    for topic in snapshot.get('return_topics') or []:
        tasks.append(dict(type='QC', title=f"针对退货原因制定验货项：{topic.get('topic')}", details=details(topic, 'inspection_check')))
    for topic in [x for x in snapshot.get('review_topics') or [] if x.get('sentiment') == 'negative'][:3]:
        for task_type, label, deliverable in (
            ('PRODUCT_SPEC', '定义评价痛点的改良规格', 'product_requirement'),
            ('SUPPLIER_INQUIRY', '向供应商询问痛点解决方案', 'supplier_question'),
            ('QC', '把评价痛点写入样品验收项', 'inspection_check')):
            tasks.append(dict(type=task_type, title=f"{label}：{topic.get('topic')}", details=details(topic, deliverable)))
    if snapshot.get('listing_requirements'):
        evidence = ((snapshot.get('components') or {}).get('product_type_definition') or {}).get('last_success') or {}
        tasks.append(dict(type='COMPLIANCE', title='核对已解析的 Amazon 上架必填属性与供应商资料', details=dict(
            source_snapshot_id=snapshot.get('snapshot_id'), source_evidence_id=evidence.get('source_evidence_id'),
            evidence_version=evidence.get('evidence_version'), topic_id=None, kind='listing', sentiment=None,
            deliverable='listing_requirements', schema_resolution=deepcopy(snapshot.get('schema_resolution') or {}), required_fields=[x['field'] for x in snapshot['listing_requirements']])))
    return tasks


def _collect_topic_objects(value: Any, output: list[dict]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_topic_objects(item, output)
    elif isinstance(value, dict):
        if any(key in value for key in ("topic", "topicName")):
            output.append(value)
        for nested in value.values():
            _collect_topic_objects(nested, output)


def _collect_period_objects(value: Any, output: list[dict]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_period_objects(item, output)
    elif isinstance(value, dict):
        if (
            any(key in value for key in ("startDate", "start_date", "fromDate"))
            and any(key in value for key in ("endDate", "end_date", "toDate"))
        ) or any(key in value for key in ("reportPeriod", "reportingPeriod")):
            output.append(value)
        for nested in value.values():
            _collect_period_objects(nested, output)


def _number_from(payload: dict, *keys: str) -> Optional[float]:
    for key in keys:
        value = payload.get(key)
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


amazon_official_evidence_service = AmazonOfficialEvidenceService()
