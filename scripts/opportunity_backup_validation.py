"""Stdlib-only frozen-ledger checks. Never import the app, credentials, or network."""
import base64
import gzip
import io
import hashlib
import importlib.util
from pathlib import Path

# Both a checkout and verify_local's isolated backend contain the same pure rule.
_root = Path(__file__).resolve().parents[1]
_budget = _root / ("app" if Path(__file__).parent.name == "support_scripts" else "backend/app") / "core/research_budget.py"
_spec = importlib.util.spec_from_file_location("research_budget", _budget)
_rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_rules)
import json
import unicodedata
import re
from copy import deepcopy
from datetime import datetime


def hashed(value, compact=False):
    options=dict(sort_keys=True,ensure_ascii=False,allow_nan=False)
    if compact:options['separators']=(',',':')
    return hashlib.sha256(json.dumps(value,**options).encode()).hexdigest()

def require(condition,message):
    if not condition:raise ValueError(message)

def timestamp(value):
    try:
        parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        require(parsed.utcoffset() is not None,'Research observation time is naive')
        return parsed
    except (ValueError,TypeError):raise ValueError('Research observation time invalid')

def keyed(items,key):
    require(isinstance(items,list) and all(isinstance(item,dict) and isinstance(item.get(key),str) and item[key] for item in items),'Opportunity collection identity invalid: '+key)
    result={item[key]:item for item in items}
    require(len(result)==len(items),'Duplicate opportunity identity: '+key)
    return result

def scope_ok(scope,owner):
    return isinstance(scope,dict) and scope.get('opportunity_id')==owner and scope.get('marketplace')=='US' and isinstance(scope.get('keyword'),str) and type(scope.get('scope_version')) is int and scope['scope_version']>=1

def topic_in_original_component(bundle,topic):
    endpoint=topic.get('endpoint')
    component=(bundle.get('components') or {}).get(endpoint) if isinstance(bundle,dict) else None
    if not isinstance(component,dict) or component.get('status')!='available':return False
    evidence=component.get('last_success') or {}
    if topic.get('source_evidence_id')!=evidence.get('source_evidence_id'):return False
    payload=evidence.get('payload') or {}
    if not isinstance(payload,dict):return False
    root=payload.get('topics',payload)
    if not isinstance(root,dict):root=payload
    if topic.get('kind')=='review':keys=('positiveTopics',) if topic.get('sentiment')=='positive' else ('negativeTopics',)
    elif topic.get('kind')=='return':keys=('returnTopics','returnsTopics','topics')
    else:return False
    return any(isinstance(root.get(key),list) and topic.get('raw') in root[key] for key in keys)

def evidence_objects(record):
    for component in (record.get('components') or {}).values():
        if not isinstance(component,dict):raise ValueError('Invalid research component')
        for name in ('last_success','last_response'):
            evidence=component.get(name)
            if evidence:
                require(isinstance(evidence,dict) and 'payload' in evidence,'Missing frozen evidence payload')
                expected=hashed(evidence['payload'],True)
                require(evidence.get('payload_hash')==expected and evidence.get('evidence_version')==expected,'Research payload hash mismatch')
                yield evidence
                payload=evidence['payload']
                if isinstance(payload,dict) and isinstance(payload.get('components'),dict):yield from evidence_objects(payload)
        checkpoint=component.get('checkpoint')
        if checkpoint:
            require(isinstance(checkpoint,dict),'Invalid nested research checkpoint')
            yield from evidence_objects(checkpoint)

def research_record(record,owner):
    require(isinstance(record,dict) and isinstance(record.get('snapshot_id'),str) and scope_ok(record.get('scope'),owner),'Invalid research snapshot identity or scope')
    require(isinstance(record.get('components'),dict) and isinstance(record.get('references'),list),'Invalid research frozen collections')
    evidence={item['source_evidence_id']:item for item in evidence_objects(record) if item.get('source_evidence_id')}
    references=keyed(record['references'],'reference_id')
    for identity,item in references.items():
        require(item.get('is_demand_evidence') is False and item.get('source_type')=='OBSERVED','Catalog reference may not claim demand')
        require(identity=='ref_'+hashed([record['scope'],item.get('asin')],True)[:24],'Research reference identity mismatch')
        original=evidence.get(item.get('source_evidence_id'))
        require(original is not None and item.get('evidence_version')==original.get('evidence_version') and item.get('observed_at')==original.get('observed_at'),'Research reference evidence cannot be resolved')
        payload=original['payload']
        items=payload.get('items') if isinstance(payload,dict) else None
        if items is None and isinstance(payload,dict):items=[payload.get('payload') or payload]
        require(isinstance(items,list) and any(isinstance(value,dict) and value.get('asin')==item.get('asin') for value in items),'Reference ASIN absent from original Catalog')
    return references


def validate_pool_pricing(record, payloads):
    origin = record.get("pool_pricing_origin")
    if origin is None:
        return
    component = (record.get("components") or {}).get("competitive_summary") or {}
    evidence = component.get("last_success") or {}
    rows = (evidence.get("payload") or {}).get("responses") or []
    asins = record.get("reference_asins")
    require(record.get("operation") == "pricing" and isinstance(origin, dict)
            and isinstance(origin.get("job_id"), str) and isinstance(origin.get("snapshot_id"), str)
            and isinstance(origin.get("payload_hash"), str) and bool(re.fullmatch(r"[0-9a-f]{64}", origin["payload_hash"]))
            and origin.get("status") in {"succeeded", "partial"}
            and isinstance(asins, list) and 1 <= len(asins) <= 20 and all(isinstance(asin, str) for asin in asins)
            and asins == sorted(set(asins)) and len(rows) == len(asins)
            and component.get("status") == "available" and component.get("marketplace") == "US"
            and (component.get("inputs") or {}).get("asins") == asins
            and evidence.get("valid_result_indices") == list(range(len(asins))),
            "Opportunity pool pricing snapshot scope is invalid")
    for asin, row in zip(asins, rows):
        body, request = row.get("body") or {}, row.get("request") or {}
        require((body.get("asin") or request.get("asin")) == asin and request.get("asin", asin) == asin
                and (body.get("marketplaceId") or request.get("marketplaceId")) == "ATVPDKIKX0DER"
                and (row.get("status") or {}).get("statusCode") == 200,
                "Opportunity pool pricing row scope is invalid")
    job = payloads.get(("opportunity_discovery_jobs", origin["job_id"]))
    if job:
        original = next((item for item in [job.get("result") or {}, *job.get("pricing_prior_results", [])]
                         if item.get("snapshot_id") == origin.get("snapshot_id")), {})
        success = ((original.get("components") or {}).get("competitive_summary") or {}).get("last_success") or {}
        source_rows = (success.get("payload") or {}).get("responses") or []
        verified = [source_rows[i] for i in success.get("valid_result_indices") or []
                    if type(i) is int and 0 <= i < len(source_rows)]
        require(original.get("snapshot_id") == origin["snapshot_id"] and success.get("payload_hash") == origin["payload_hash"]
                and evidence.get("source_evidence_id") == success.get("source_evidence_id")
                and evidence.get("observed_at") == success.get("observed_at")
                and evidence.get("expires_at") == success.get("expires_at")
                and all((job.get("scope") or {}).get(key) == record["scope"].get(key) for key in ("marketplace", "keyword"))
                and all(row in verified for row in rows), "Opportunity pool pricing differs from the official observation")


def resolved_request(request,job):
    parameters=deepcopy(request['submitted_parameters']);operation=request['operation']
    if operation=='catalog_search':
        parameters={key:value for key,value in parameters.items() if value is not None}
        if not parameters.get('asins'):
            keyword=parameters.get('keyword') or job['scope']['keyword']
            parameters['keyword']=' '.join(unicodedata.normalize('NFKC',keyword).casefold().split())
        parameters.setdefault('page_size',20)
    if 'asins' in parameters:
        parameters['asins']=list(dict.fromkeys(str(value).strip().upper() for value in parameters['asins']))
        require(all(re.fullmatch(r'[A-Z0-9]{10}',value) for value in parameters['asins']),'Invalid research request ASIN')
    if operation=='fees':
        for quote in parameters['quotes']:quote['asin']=str(quote['asin']).strip().upper()
    limit=request['submitted_max_attempts']
    if limit is None:
        limit=_rules.default_attempts(operation, parameters)
    return parameters,limit


def normalized_recorded_parameters(job):
    value=deepcopy(job['parameters'])
    if job['operation']=='catalog_search':
        value={key:item for key,item in value.items() if item is not None}
        if value.get('keyword'):value['keyword']=' '.join(unicodedata.normalize('NFKC',value['keyword']).casefold().split())
        value.setdefault('page_size',20)
    return value


def derive_missing_research_input_hash(job,request_records):
    """Pure one-time repair plan for terminal pre-index jobs; performs no writes.

    Existing submissions must still verify. Only input_hash is derived from the
    original stored execution fields; no payload, timestamp, scope or quota is
    normalized or changed by this plan.
    """
    require(job.get('status') in {'succeeded','partial','failed','cancelled','interrupted','conflict'},'Only terminal research metadata may be derived')
    required=('job_id','opportunity_id','expected_revision','scope','credential_generation','account_scope','operation','parameters','max_attempts','signature','submitted_parameters','submitted_max_attempts','request_id')
    require(all(key in job for key in required),'Frozen research fields missing; cannot derive safely')
    signature=hashed(dict(operation=job['operation'],parameters=job['submitted_parameters'],max_attempts=job['submitted_max_attempts']),True)
    require(job['signature']==signature,'Original research submission signature changed')
    primary=next((record for record in request_records if record.get('job_id')==job['job_id'] and record.get('request_id')==job['request_id']),None)
    require(primary is not None and primary.get('signature')==signature and all(primary.get(key)==job[key] for key in ('opportunity_id','expected_revision','operation','submitted_parameters','submitted_max_attempts')),'Original research request index differs')
    resolved,limit=resolved_request(primary,job)
    require(resolved==normalized_recorded_parameters(job) and limit==job['max_attempts'],'Original execution parameters differ from signed submission')
    expected=hashed([job['opportunity_id'],job['expected_revision'],job['scope'],job['credential_generation'],job['account_scope'],job['operation'],job['parameters'],job['max_attempts']],True)
    require(job.get('input_hash') in (None,expected),'Existing research execution hash is inconsistent')
    return {} if job.get('input_hash')==expected else {'input_hash':expected}


def validate_test_quarantine(payloads):
    # Only explicitly inventoried legacy test data may be detached. New orphans
    # remain subject to the normal owner checks below.
    manifest = payloads.get(("test_quarantine_manifest", "opportunity_requests_v1"))
    rows = {key: value for (ns, key), value in payloads.items()
            if ns == "test_unresolved_opportunity_requests"}
    if not rows and manifest is None:
        return
    require(manifest and manifest.get("reason") == "missing_test_owner"
            and manifest.get("entries") == {k: hashed(v) for k, v in rows.items()}
            and rows, "Test quarantine inventory mismatch")
    owners = set()
    for key, row in rows.items():
        owner, operation, token = (row.get(k) for k in ("opportunity_id", "operation", "request_id"))
        require(all(isinstance(v, str) and v for v in (owner, operation, token))
                and ("market_opportunities", owner) not in payloads
                and ("market_opportunity_requests", key) not in payloads
                and isinstance(row.get("input"), dict)
                and row.get("signature") == hashed(row["input"])
                and key == hashed(["create", token] if operation == "create" else [owner, operation, token]),
                "Invalid detached test request")
        owners.add(owner)
    require(owners == {r["opportunity_id"] for r in rows.values() if r["operation"] == "create"},
            "Missing detached test creation record")


def validate_opportunity_ledger(payloads,revisions):
    validate_test_quarantine(payloads)
    pages = {key: data for (ns,key),data in payloads.items() if ns == "amazon_search_observations"}
    files = {key: data for (ns,key),data in payloads.items() if ns == "amazon_search_observation_html"}
    require(set(pages) == set(files), "Search observation file index mismatch")
    for key, page in pages.items():
        require(page.get("snapshot_id") == key and page.get("marketplace") == "US"
                and page.get("keyword") and page.get("source_url"), "Search observation identity mismatch")
        timestamp(page.get("captured_at"))
        products = page.get("products")
        require(isinstance(products, list) and 0 < len(products) == page.get("count")
                and all(row.get("position") == n and row.get("is_demand_evidence") is False
                        and row.get("is_scoring_eligible") is False and re.fullmatch(r"[A-Z0-9]{10}", row.get("asin",""))
                        for n,row in enumerate(products, 1)), "Invalid search observation products")
        try:
            compressed = base64.b64decode(files[key]["gzip_base64"], validate=True)
            with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
                raw = stream.read(12*1024*1024+1)
        except Exception as exc:
            raise ValueError("Invalid search observation archive") from exc
        require(len(raw) <= 12*1024*1024 and hashlib.sha256(raw).hexdigest() == key, "Search observation hash mismatch")
    def purged_link(kind, identity, counterpart_id, conversion_id):
        marker=payloads.get(('purged_selection',kind+':'+str(identity))) or {}
        return {'counterpart_id':counterpart_id,'conversion_id':conversion_id} in marker.get('links',[])
    opportunities={key:value for (ns,key),value in payloads.items() if ns=='market_opportunities'}
    jobs={key:value for (ns,key),value in payloads.items() if ns=='opportunity_research_jobs'}
    requests={key:value for (ns,key),value in payloads.items() if ns=='opportunity_research_requests'}
    lookup={}
    manual_events = {}
    for identity,value in opportunities.items():
        follow = value.get("follow_up")
        history = value.get("decision_history", [])
        stages = {"pending_inquiry", "pending_quote", "pending_sample", "pending_review", "watch", "closed"}
        require(isinstance(history,list), "Invalid opportunity decision history")
        last = {"manual": "pending_review", "automatic": None}
        last_step = None
        last_manual = None
        for event in history:
            kind = event.get("kind")
            require(kind in last and event.get("previous_status") == last[kind]
                    and isinstance(event.get("reason"),str) and event["reason"].strip()
                    and type(event.get("revision")) is int and 1 <= event["revision"] <= revisions[("market_opportunities",identity)],
                    "Invalid opportunity decision change")
            timestamp(event.get("at"))
            if kind == "manual":
                event_id = event.get("event_id")
                require(event.get("status") in stages and isinstance(event_id,str)
                        and (identity,event_id) not in manual_events, "Invalid manual opportunity change")
                last_manual = event
                manual_events[(identity,event_id)] = event
            else:
                require(event.get("status") in {"needs_evidence","watch","continue","archived"}
                        and event.get("previous_step") == last_step and event.get("next_step"),
                        "Invalid automatic opportunity change")
                last_step = event["next_step"]
            last[kind] = event["status"]
        if follow is not None or last_manual:
            require(follow and follow.get("status") == last["manual"]
                    and follow.get("reason") == (last_manual["reason"] if last_manual else "")
                    and (not last_manual or follow.get("updated_at") == last_manual["at"]),
                    "Opportunity follow-up does not match history")
            timestamp(follow.get("updated_at"))
        require(value.get('schema')=='market_opportunity.v1' and value.get('opportunity_id')==identity and value.get('marketplace')=='US','Invalid opportunity document')
        require(type(value.get('scope_version')) is int and value['scope_version']>=1,'Invalid opportunity scope version')
        results=keyed(value.get('research_results'),'snapshot_id')
        for record in results.values():
            research_record(record,identity)
            validate_pool_pricing(record,payloads)
            if record.get('reused_from'):
                provenance = record['reused_from']
                original = results.get(provenance.get('snapshot_id'))
                require(original is not None and original['scope'] == provenance.get('scope')
                        and original['scope'] != record['scope'] and record.get('operation') == 'catalog_search',
                        'Reused reference original missing')
        references=keyed(value.get('references'),'reference_id')
        def reference(item):
            require(scope_ok(item.get('scope'),identity),'Reference scope mismatch')
            for observed in item.get("search_observations", []):
                page = pages.get(observed.get("snapshot_id"))
                pos = observed.get("position")
                require(page and page["keyword"] == item["scope"]["keyword"] and type(pos) is int
                        and 1 <= pos <= page["count"] and item["asin"] == observed.get("asin")
                        and observed == dict(page["products"][pos-1], snapshot_id=page["snapshot_id"],
                            captured_at=page["captured_at"], source_url=page["source_url"], marketplace="US"),
                        "Search observation reference mismatch")
            result_id=item.get('research_result_id')
            if result_id:
                original=results.get(result_id)
                require(original is not None and item['scope']==original['scope'],'Missing reference research snapshot')
                source=next((r for r in original['references'] if r.get('asin')==item.get('asin')),None)
                require(source is not None,'Reference ASIN absent from research')
                for key in ('source_evidence_id','evidence_version','title','parent_asins','child_asins','variation_role','source_type'):
                    require(item.get(key)==source.get(key),'Reference observation changed: '+key)
        for item in references.values():
            reference(item)
            for historical in item.get('evidence_history',[]):reference(historical)
        concepts=keyed(value.get('concepts'),'concept_id');versions={}
        for concept in concepts.values():
            local=keyed(concept.get('versions'),'version_id')
            require(concept.get('current_version_id') in local,'Current concept version missing')
            for version_id,version in local.items():
                require(version_id not in versions and version.get('concept_id')==concept['concept_id'] and scope_ok(version.get('scope'),identity),'Invalid immutable concept owner')
                frozen={key:item for key,item in version.items() if key not in {'version_id','concept_id','version','content_hash','created_at'}}
                require(version.get('content_hash')==hashed(frozen),'Concept content hash mismatch')
                snapshots=keyed(version.get('reference_snapshots'),'reference_id')
                require(set(snapshots)==set(version.get('reference_ids') or []),'Concept reference snapshot set mismatch')
                for ref_id,item in snapshots.items():
                    require(ref_id in references and references[ref_id]['asin']==item.get('asin'),'Concept references missing reference identity')
                    reference(item)
                selections=version.get('topic_selections') or []
                topics=version.get('topic_evidence') or []
                require(isinstance(selections,list) and isinstance(topics,list) and len(selections)==len(topics),'Concept topic selection ledger mismatch')
                for selection,frozen_topic in zip(selections,topics):
                    require(isinstance(selection,dict) and isinstance(frozen_topic,dict) and frozen_topic.get('selection')==selection,
                            'Concept topic selection differs from frozen evidence')
                    original=results.get(selection.get('snapshot_id'))
                    require(original is not None and original.get('scope')==version['scope'] and original.get('operation')=='reference_enrichment',
                            'Concept topic original research missing')
                    component=(original.get('components') or {}).get(selection.get('component_key')) or {}
                    bundle=((component.get('last_success') or {}).get('payload') or {})
                    collection=bundle.get(selection.get('collection'))
                    index=selection.get('index')
                    require(isinstance(collection,list) and type(index) is int and 0<=index<len(collection)
                            and frozen_topic.get('topic')==collection[index], 'Concept topic original content changed')
                    topic=collection[index]
                    require(not selection.get('topic_id') or selection['topic_id']==topic.get('topic_id'),
                            'Concept topic identity changed')
                    require(topic_in_original_component(bundle,topic),'Concept topic source component missing')
                versions[version_id]=version
        matches=keyed(value.get('sourcing_matches'),'match_id');quotes={}
        for match in matches.values():
            version=versions.get(match.get('concept_version_id'))
            require(version is not None and all(match.get(key)==version.get(key) for key in ('variant','sales_unit','scope')),'Sourcing match differs from immutable concept')
            require(match.get('offer_url')=='https://detail.1688.com/offer/'+str(match.get('offer_id'))+'.html','Sourcing offer identity mismatch')
            if (match.get('source') or {}).get('kind')=='CAPTURE':
                proof=match.get('source_evidence') or {}
                require(match.get('capture_validated') is True and proof.get('offer_id')==match.get('offer_id') and proof.get('capture_task_id')==match['source'].get('capture_task_id') and proof.get('offer_url')==match['offer_url'],'Capture source proof mismatch')
                if match["source"].get("detail_task_id"):
                    detail = proof.get("detail_observation") or {}
                    require(detail.get("task_id") == match["source"]["detail_task_id"]
                            and detail.get("list_task_id") == match["source"]["capture_task_id"]
                            and detail.get("offer_id") == match["offer_id"], "1688 detail source proof mismatch")
                    timestamp(detail["observed_at"])
            for quote_id,quote in keyed(match.get('quotes'),'quote_id').items():
                require(quote_id not in quotes and quote.get('match_id')==match['match_id'] and all(quote.get(key)==match.get(key) for key in ('concept_version_id','offer_id','scope')) and quote.get('variant')==match['variant']['name'],'Quote identity differs from frozen match')
                quotes[quote_id]=quote
        demand=keyed(value.get('demand_evidence'),'evidence_id')
        for item in demand.values():
            require(scope_ok(item.get('scope'),identity),'Demand source scope mismatch')
            if item.get('source') == 'amazon_badge':
                badge = item.get('amazon_badge') or {}
                require(item.get('source_reference') == 'https://www.amazon.com/dp/' + str(badge.get('asin'))
                        and item.get('metric') is None and item.get('value') is None
                        and item.get('is_demand_evidence') is False, 'Amazon badge has invalid source or scoring eligibility')
            if item.get('source')=='market_import':
                original=payloads.get(('market_imports',item.get('import_id')))
                public={key:value for key,value in (original or {}).items() if key!='raw_archive_path'}
                public['raw_download_url']='/api/v1/import/market/'+str((original or {}).get('import_id'))+'/raw'
                require(original is not None and item.get('import_snapshot')==public,'Demand import snapshot differs from catalog')
                metric=next((x for x in original.get('available_metrics',[]) if x.get('metric_id')==item.get('metric_id')),None)
                require(metric is not None and item.get('metric_snapshot')==metric,'Demand metric original missing')
                for key,source in (('value',metric.get('value')),('metric',metric.get('metric')),('source_type',metric.get('source_type','UNKNOWN')),('captured_at',original.get('captured_at')),('data_mode',original.get('data_mode','unknown'))):
                    require(item.get(key)==source,'Demand original changed: '+key)
        conversions=keyed(value.get('conversions'),'conversion_id')
        for conversion in conversions.values():
            selection={key:conversion.get(key) for key in ('concept_version_id','match_id','quote_id','primary_reference_id')}
            require(conversion.get('selection_hash')==hashed(selection),'Conversion selection hash mismatch')
            project=payloads.get(('candidates',conversion.get('project_id')))
            if project is None and purged_link('candidates',conversion.get('project_id'),identity,conversion['conversion_id']):
                continue
            origins=([project.get('opportunity_origin')] + (project.get('opportunity_origin_history') or [])) if project else []
            matching=[item for item in origins if isinstance(item,dict) and item.get('conversion_id')==conversion['conversion_id']]
            require(len(matching)==1,'Conversion candidate origin missing or duplicated')
            origin=matching[0]
            version=versions.get(conversion.get('concept_version_id'))
            require(project is not None and version is not None and origin.get('concept_snapshot')==version,'Conversion candidate or immutable concept original missing')
            require(origin.get('opportunity_id')==identity and origin.get('conversion_id')==conversion['conversion_id'] and origin.get('concept_version_id')==version['version_id'] and origin.get('opportunity_scope')==conversion.get('scope')==version.get('scope') and origin.get('opportunity_revision')==conversion.get('based_on_revision'),'Conversion origin differs from frozen selection')
            match=matches.get(conversion.get('match_id'));quoted=quotes.get(conversion.get('quote_id'))
            if conversion.get('match_id'):
                frozen=origin.get('match_snapshot') or {}
                require(match is not None and frozen.get('match_id')==match['match_id'] and all(frozen.get(key)==match.get(key) for key in ('concept_version_id','variant','sales_unit','offer_id','scope')),'Conversion sourcing original mismatch')
            else:require(origin.get('match_snapshot') is None,'Unexpected conversion sourcing original')
            require(origin.get('quote_snapshot')==quoted,'Conversion quote original mismatch')
            primary=conversion.get('primary_reference_id')
            if primary:
                frozen=next((x for x in version.get('reference_snapshots',[]) if x.get('reference_id')==primary),None)
                require(frozen is not None and origin.get('primary_reference_snapshot')==frozen,'Conversion primary reference original mismatch')
            else:require(origin.get('primary_reference_snapshot') is None,'Unexpected conversion primary reference')
        lookup[identity]=dict(results=results,references=references,versions=versions,matches=matches,quotes=quotes,demand=demand,conversions=conversions)
        for version_id, screen in value.get("profit_screens", {}).items():
            context = screen["context"]
            require(scope_ok(context.get("scope"), identity) and (context.get("version_id") or "draft") == version_id
                    and (version_id == "draft" or version_id in versions), "Opportunity profit estimate scope mismatch")
            timestamp(screen["at"])
        for key, estimate in value.get("profit_thresholds", {}).items():
            context = estimate["context"]
            require(scope_ok(context.get("scope"), identity) and (context.get("version_id") or "draft") == key
                    and (key == "draft" or key in versions), "Opportunity cost threshold scope mismatch")
            timestamp(estimate["at"])
        for series in value.get("demand_series", []):
            original = payloads.get(("market_imports", series.get("import_id")), {})
            require(scope_ok(series.get("scope"), identity) and original.get("keyword") == series["scope"]["keyword"]
                    and original.get("marketplace") == "US" and any(
                        item.get("metric_id") == series.get("metric_id") and item.get("metric") == series.get("metric")
                        for item in original.get("available_metrics", [])
                    ), "Opportunity demand series source mismatch")
    covered={owner:{'create':False,'references':set(),'versions':set(),'matches':set(),'quotes':set(),'demand':set(),'conversions':set()} for owner in opportunities}
    for (namespace,key),record in payloads.items():
        if namespace!='market_opportunity_requests':continue
        owner=record.get('opportunity_id');registry=lookup.get(owner)
        require(registry is not None and isinstance(record.get('input'),dict) and isinstance(record.get('request_id'),str),'Opportunity request owner or input missing')
        operation=record.get('operation');request_key=['create',record['request_id']] if operation=='create' else [owner,operation,record['request_id']]
        require(key==hashed(request_key) and record.get('signature')==hashed(record['input']),'Opportunity request key/signature mismatch')
        entity=record.get('entity_id')
        if operation=='create':covered[owner]['create']=True;continue
        if operation == "follow_up":
            event = manual_events.pop((owner,entity), None)
            require(event and record["input"] == {k:event[k] for k in ("status","reason")}
                    and event["revision"] == record.get("based_on_revision",0)+1, "Follow-up request mismatch")
            continue
        if operation == "search_observation":
            page = pages.get(entity)
            positions = record["input"].get("positions")
            require(page and entity == record["input"].get("snapshot_id") and isinstance(positions, list)
                    and 0 < len(positions) <= 50, "Invalid search observation request")
            for pos in positions:
                require(type(pos) is int and 1 <= pos <= page["count"], "Invalid search observation position")
                ref = next((item for item in registry["references"].values()
                            if item["asin"] == page["products"][pos-1]["asin"]), {})
                require(any(obs.get("snapshot_id") == entity and obs.get("position") == pos
                            for item in [ref, *ref.get("evidence_history", [])]
                            for obs in item.get("search_observations", [])), "Search observation request target missing")
                covered[owner]["references"].add(ref["reference_id"])
            continue
        if operation == "profit_screen":
            require(entity == (record["input"].get("concept_version_id") or "draft")
                    and entity in opportunities[owner].get("profit_screens", {}), "Profit screen request target missing")
            continue
        if operation == "profit_threshold":
            require(entity == (record["input"].get("concept_version_id") or "draft")
                    and entity in opportunities[owner].get("profit_thresholds", {}), "Cost threshold request target missing")
            continue
        if operation == "demand_series":
            report = payloads.get(("market_imports", entity), {})
            require(entity == record["input"].get("import_id") and any(
                row.get("metric_id") == record["input"].get("metric_id") for row in report.get("available_metrics", [])
            ), "Demand series request source missing")
            continue
        if operation == "catalog_selection":
            submitted = record["input"]
            source = registry["results"].get(entity) or {}
            asins = submitted.get("asins")
            require(source.get("operation") == "catalog_search"
                    and isinstance(submitted.get("discovery_job_id"), str)
                    and source.get("discovery_job_id") == submitted["discovery_job_id"]
                    and isinstance(source.get("discovery_result_id"), str)
                    and isinstance(submitted.get("discovery_owner"), str) and bool(submitted["discovery_owner"])
                    and isinstance(asins, list) and 1 <= len(asins) <= 20
                    and all(isinstance(asin, str) for asin in asins) and asins == sorted(set(asins))
                    and type(record.get("based_on_revision")) is int
                    and 1 <= record["based_on_revision"] <= revisions[("market_opportunities", owner)],
                    "Catalog selection request has an invalid snapshot or selection")
            by_asin = {item["asin"]: item for item in registry["references"].values()}
            for asin in asins:
                reference = by_asin.get(asin) or {}
                require(any(item.get("asin") == asin and item.get("research_result_id") == entity
                            and item.get("scope") == source["scope"]
                            for item in [reference, *reference.get("evidence_history", [])]),
                        "Catalog selection reference missing from current evidence or history")
                covered[owner]["references"].add(reference["reference_id"])
            continue
        if operation=='reuse_historical_reference':
            require(entity in registry['references'] and entity == record['input'].get('reference_id'), 'Reused reference request target missing')
            covered[owner]['references'].add(entity)
            continue
        if operation=='reference':collection=registry['references']
        elif isinstance(operation,str) and operation.startswith('concept:'):collection=registry['versions']
        elif operation=='sourcing_match':collection=registry['matches']
        elif isinstance(operation,str) and operation.startswith('quote:'):
            collection=registry['quotes'];require(collection.get(entity,{}).get('match_id')==operation.split(':',1)[1],'Quote request match mismatch')
        elif operation=='demand_evidence':collection=registry['demand']
        else:raise ValueError('Unknown opportunity indexed operation')
        require(entity in collection,'Opportunity request entity cannot be resolved')
        category='references' if operation=='reference' else 'versions' if operation.startswith('concept:') else 'matches' if operation=='sourcing_match' else 'quotes' if operation.startswith('quote:') else 'demand'
        covered[owner][category].add(entity)
    require(not manual_events, "Unindexed manual follow-up decision")
    for (namespace,key),record in payloads.items():
        if namespace in {'opportunity_candidate_requests','opportunity_candidate_reuse_requests'}:
            owner=record.get('opportunity_id');registry=lookup.get(owner)
            require(registry is not None and isinstance(record.get('input'),dict),'Conversion request owner or input missing')
            request_key=[owner,record.get('request_id')] if namespace=='opportunity_candidate_requests' else [owner,'reuse',record.get('request_id')]
            require(key==hashed(request_key) and record.get('signature')==hashed(record['input']),'Conversion request key/signature mismatch')
            conversion=registry['conversions'].get(record.get('conversion_id'))
            candidate_id=record.get('project_id') if namespace=='opportunity_candidate_requests' else record.get('candidate_id')
            require(conversion is not None and candidate_id==conversion.get('project_id'),'Conversion request target missing')
            covered[owner]['conversions'].add(record['conversion_id'])
            require(all(record['input'].get(field)==conversion.get(field) for field in ('concept_version_id','match_id','quote_id','primary_reference_id')),'Conversion request selected identities differ')
            if namespace=='opportunity_candidate_reuse_requests':
                require(record['input'].get('candidate_id')==candidate_id and type(record['input'].get('candidate_revision')) is int
                        and isinstance(record['input'].get('preview_token'),str) and len(record['input']['preview_token'])==64,
                        'Reuse request preview or candidate identity missing')
            require(type(record.get('based_on_revision')) is int and 1<=record['based_on_revision']<=revisions[('market_opportunities',owner)],'Conversion request base revision invalid')
        elif namespace=='candidates' and record.get('opportunity_origin'):
            origin=record['opportunity_origin'];registry=lookup.get(origin.get('opportunity_id'))
            require((registry is not None and registry['conversions'].get(origin.get('conversion_id'),{}).get('project_id')==key)
                    or (registry is None and purged_link('market_opportunities',origin.get('opportunity_id'),key,origin.get('conversion_id'))),
                    'Candidate opportunity origin missing conversion')
            history=record.get('opportunity_origin_history') or []
            require(isinstance(history,list) and all(isinstance(item,dict) for item in history),'Candidate origin history invalid')
            identities=[item.get('conversion_id') for item in [origin,*history]]
            require(len(identities)==len(set(identities)),'Duplicate candidate conversion origin')
            for prior in history:
                prior_registry=lookup.get(prior.get('opportunity_id'))
                require((prior_registry is not None and prior_registry['conversions'].get(prior.get('conversion_id'),{}).get('project_id')==key)
                        or (prior_registry is None and purged_link('market_opportunities',prior.get('opportunity_id'),key,prior.get('conversion_id'))),
                        'Historical candidate origin missing conversion')
            for candidate_origin,refs in [(origin,record.get('opportunity_research_refs'))]+[(item,item.get('research_refs')) for item in history]:
                if refs is None:continue  # Historical candidates predate frozen research refs.
                require(isinstance(refs,list) and all(isinstance(item,dict) for item in refs),'Candidate research refs invalid')
                owner=candidate_origin['opportunity_id']
                if owner not in lookup and purged_link('market_opportunities',owner,key,candidate_origin.get('conversion_id')):
                    continue
                related=lookup[owner]['results']
                for item in refs:
                    original=related.get(item.get('snapshot_id'))
                    component=(original.get('components') or {}).get(item.get('component_key')) if original else None
                    evidence=(component or {}).get('last_success') or {}
                    inputs=(component or {}).get('inputs') or {}
                    account_scope={'seller_id':inputs['seller_id'],'marketplace':'US'} if inputs.get('seller_id') else None
                    require(original is not None and original.get('scope')==candidate_origin.get('opportunity_scope')
                            and original.get('operation')==item.get('operation')
                            and item.get('operation') in {'pricing','fees','restrictions'}
                            and component is not None and item.get('asin')==((candidate_origin.get('primary_reference_snapshot') or {}).get('asin'))
                            and item.get('payload')==evidence.get('payload')
                            and item.get('payload_hash')==evidence.get('payload_hash')
                            and item.get('source_evidence_id')==evidence.get('source_evidence_id')
                            and item.get('observed_at')==evidence.get('observed_at')
                            and item.get('inputs')==inputs and item.get('status')==component.get('status')
                            and item.get('limitations')==(original.get('limitations') or [])
                            and item.get('account_scope')==account_scope and item.get('marketplace')=='US'
                            and item.get('interpretation')=='REFERENCE_ONLY'
                            and item.get('is_cost_fact') is False and item.get('is_risk_clearance') is False,
                            'Candidate research ref differs from frozen original')
    for owner,registry in lookup.items():
        require(covered[owner]['create'],'Opportunity missing creation request index')
        for category in ('references','versions','matches','quotes','demand','conversions'):
            require(covered[owner][category]==set(registry[category]),'Opportunity entity missing request index: '+category)
    aliases=set()
    for identity,request in requests.items():
        job=jobs.get(request.get('job_id'))
        require(job is not None,'Research request job missing')
        frozen=dict(operation=request.get('operation'),parameters=request.get('submitted_parameters'),max_attempts=request.get('submitted_max_attempts'))
        require(identity==hashed([request.get('opportunity_id'),request.get('request_id')],True) and request.get('signature')==hashed(frozen,True),'Research request key/signature mismatch')
        require(request.get('expected_revision')==job.get('expected_revision') and request.get('opportunity_id')==job.get('opportunity_id') and request.get('operation')==job.get('operation'),'Research alias frozen scope mismatch')
        require(isinstance(request.get('submitted_parameters'),dict) and 'submitted_max_attempts' in request,'Research submitted parameters missing')
        resolved,limit=resolved_request(request,job)
        require(resolved==normalized_recorded_parameters(job) and limit==job.get('max_attempts'),'Research alias parameters differ from frozen execution')
        aliases.add(request['job_id'])
    require(aliases==set(jobs),'Research job missing idempotency index')
    for identity,job in jobs.items():
        owner=job.get('opportunity_id');require(owner in lookup and identity==job.get('job_id') and scope_ok(job.get('scope'),owner),'Research job owner/scope invalid')
        require(type(job.get('expected_revision')) is int and 1<=job['expected_revision']<=revisions[('market_opportunities',owner)],'Research base revision invalid')
        require(job.get('status') in {'queued','running','succeeded','partial','failed','cancelled','interrupted','conflict'},'Research job status invalid')
        require(type(job.get('max_attempts')) is int and 1<=job['max_attempts']<=50 and 0<=job.get('attempts_used',0)<=job['max_attempts'],'Research attempt bounds invalid')
        require(job.get('input_hash')==hashed([owner,job['expected_revision'],job['scope'],job.get('credential_generation'),job.get('account_scope'),job.get('operation'),job.get('parameters'),job['max_attempts']],True),'Research frozen execution hash mismatch')
        require(job.get('signature')==hashed(dict(operation=job.get('operation'),parameters=job.get('submitted_parameters'),max_attempts=job.get('submitted_max_attempts')),True),'Research primary submission signature mismatch')
        primary=next((r for r in requests.values() if r.get('job_id')==identity and r.get('request_id')==job.get('request_id')),None)
        require(primary is not None and primary.get('signature')==job.get('signature'),'Research primary request missing or different')
        result=job.get('result')
        require(job.get('result_available') is (result is not None),'Research result flag mismatch')
        if result:
            research_record(result,owner);require(result['scope']==job['scope'] and result.get('operation')==job.get('operation'),'Research result differs from frozen job scope')
        if job.get('binding_status')=='bound':
            archived=lookup[owner]['results'].get((result or {}).get('snapshot_id'))
            require(archived is not None and archived==result,'Bound research original differs from opportunity archive')
    for (namespace,key),cache in payloads.items():
        if namespace!='opportunity_research_cache':continue
        require(cache.get('schema')=='amazon_research_cache.v1' and isinstance(cache.get('cache_identity'),list),'Research cache identity missing')
        require(key==('cap:' if cache.get('record_type')=='capability' else '')+hashed(cache['cache_identity'],True),'Research cache identity hash mismatch')
        if cache.get('record_type')=='capability':
            require(len(cache['cache_identity'])==3 and cache['cache_identity'][0]==cache.get('operation') and cache.get('capability') in {'available','error','object-restricted'},'Research capability cache invalid')
            if cache.get('last_success'):timestamp(cache['last_success'].get('at'))
        else:
            require(len(cache['cache_identity'])==4 and cache.get('status')=='available','Research successful cache shape invalid')
            evidence=cache.get('evidence') or {};require(evidence.get('payload_hash')==hashed(evidence.get('payload'),True) and evidence.get('evidence_version')==evidence.get('payload_hash'),'Research cache payload hash mismatch')
            require(cache.get('expires_at')==evidence.get('expires_at') and isinstance(evidence.get('payload'),(dict,list)) and isinstance(evidence.get('source_evidence_id'),str),'Research cache expiry or payload invalid')
            require(timestamp(evidence.get('expires_at'))>timestamp(evidence.get('observed_at')),'Research cache expiry precedes observation')
    return lookup
