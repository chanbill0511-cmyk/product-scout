"""Account-scoped read-only Amazon research; cached observations never become sales evidence."""
from __future__ import annotations
import asyncio
import hashlib
import math
from email.utils import parsedate_to_datetime
import json
import re
import uuid
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from app.core.selection_db import SelectionDB
from app.integrations.sp_api import sp_api,sp_api_error_code,SPAPIError
from app.services.integration_runtime_service import RuntimeDenied
from app.services.product_presentation import catalog_product_image

CACHE='opportunity_research_cache'
US='ATVPDKIKX0DER'
OPERATIONS={'catalog_search','reference_enrichment','pricing','fees','restrictions'}
LIMITATIONS={
 'catalog_search':['Catalog 返回顺序不是零售搜索排名；目录数量和 BSR 均不是销量或需求量。'],
 'reference_enrichment':['官方评价和目录用于参考商品研究，不能代替目标关键词的需求观测。'],
 'pricing':['竞争报价是观察时点价格，不保证可赢得 Featured Offer，不证明销量或利润。'],
 'fees':['费用为输入 USD 售价、运费与履约方式下的平台估算，不能当作已确认最终费用。'],
 'restrictions':['限制结果仅适用于此卖家、ASIN、US 与当前 New 条件；空列表不是全量合规保证。'],
}

def now():return datetime.now(timezone.utc).isoformat()
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def valid_catalog_items(payload):
    items = payload.get("items")
    return isinstance(items, list) and all(
        isinstance(item, dict) and isinstance(item.get("asin"), str)
        and re.fullmatch(r"[A-Z0-9]{10}", item["asin"]) for item in items
    )


def catalog_quantities(item, summary=None):
    if summary is None:
        summary = next((entry for entry in item.get("summaries") or []
                        if isinstance(entry, dict) and entry.get("marketplaceId") in (None, US)), {})
    package_quantity = summary.get("packageQuantity")
    attributes = item.get("attributes")
    entries = attributes.get("number_of_items") if isinstance(attributes, dict) else None
    counts = {entry["value"] for entry in entries if isinstance(entry, dict) and entry.get("marketplace_id") == US
              and type(entry.get("value")) is int and entry["value"] > 0} if isinstance(entries, list) else set()
    return {
        "package_quantity": package_quantity if type(package_quantity) is int and package_quantity > 0 else None,
        "item_count": next(iter(counts)) if len(counts) == 1 else None,
    }


def normalize_references(payload,evidence,scope):
    references=[]
    for position,item in enumerate(payload.get('items') or [],1):
        if not isinstance(item,dict) or not isinstance(item.get('asin'),str):continue
        asin=item['asin']
        summary=next((x for x in item.get('summaries') or [] if isinstance(x,dict) and x.get('marketplaceId') in (None,US)),{})
        main=catalog_product_image(item)
        parent,child=[],[]
        for group in item.get('relationships') or []:
            if not isinstance(group,dict) or group.get('marketplaceId') not in (None,US):continue
            for relation in group.get('relationships') or []:
                if not isinstance(relation, dict) or relation.get('type') != 'VARIATION': continue
                parent.extend(relation.get('parentAsins') or []);child.extend(relation.get('childAsins') or [])
        references.append(dict(reference_id='ref_'+digest([scope,asin])[:24],asin=asin,title=summary.get('itemName'),brand=summary.get('brand'),
            main_image_url=main,parent_asins=sorted(set(parent)),child_asins=sorted(set(child)),
            variation_role='child' if parent else 'parent' if child else 'unknown',
            product_type=next((x.get('productType') for x in item.get('productTypes') or [] if x.get('marketplaceId') in (None,US)),None),
            browse_nodes=deepcopy(item.get('classifications') or []),catalog_classification=deepcopy(summary.get('browseClassification')),sales_ranks=deepcopy(item.get('salesRanks') or []),
            dimensions=deepcopy(item.get('dimensions') or []),retrieval_position=position,
            source_evidence_id=evidence['source_evidence_id'],evidence_version=evidence['evidence_version'],observed_at=evidence['observed_at'],
            marketplace='US',source_type='OBSERVED',is_demand_evidence=False, **catalog_quantities(item, summary)))
    return references


def catalog_observations(record):
    """Return the frozen item and its evidence for each distinct ASIN, in page order."""
    items = {}
    for key, component in record.get("components", {}).items():
        if key != "catalog_search" and not key.startswith("catalog_search_page_"):
            continue
        evidence = component.get("last_success")
        if not evidence:
            continue
        for item in evidence["payload"].get("items", []):
            if isinstance(item, dict) and isinstance(item.get("asin"), str):
                items.setdefault(item["asin"], (item, evidence))
    return list(items.values())


def pricing_retry_seconds(value):
    try:
        delay = float(value)
    except (ValueError, TypeError):
        try:
            delay = (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0, delay) if math.isfinite(delay) else None


class ResearchCheckpointError(RuntimeError):
    pass


class AmazonMarketResearchService:
    def __init__(self,path=None,*,client=None,account_loader=None,official_service=None):
        self.db=SelectionDB(path);self.client=client or sp_api
        self.account_loader=account_loader;self.official_service=official_service;self._locks={}
    def account(self):
        if self.account_loader:return self.account_loader()
        from app.services.credential_store import load_sp_account_settings
        return load_sp_account_settings()
    def _cache(self,key):
        with self.db.read() as tx:
            row=tx.get(CACHE,key)
            return deepcopy(row.payload) if row else None
    def _store(self,key,value):
        with self.db.write() as tx:
            row=tx.get(CACHE,key)
            if row:tx.replace(CACHE,key,value,expected_revision=row.revision,updated_at=now())
            else:tx.insert(CACHE,key,value,created_at=now())
    def capabilities(self):
        account=self.account();generation=self.client.credential_scope
        roles={'catalog_search':['Product Listing'],'reference_enrichment':['Product Listing','Selling Partner Insights'],
               'pricing':['Pricing'],'fees':['Pricing'],'restrictions':['Product Listing']}
        result=[]
        for operation in sorted(OPERATIONS):
            saved=self._cache('cap:'+digest([operation,generation,account])) or {}
            result.append(dict(operation=operation,configured=self.client.is_configured,required_roles=roles[operation],
                role_status='unverified',status='unconfigured' if not self.client.is_configured else
                'blocked' if operation=='restrictions' and not account.get('seller_id') else saved.get('capability','unverified'),
                blocking_reason='SELLER_ID_REQUIRED' if operation=='restrictions' and not account.get('seller_id') else None,
                last_attempt=saved.get('last_attempt'),last_success=saved.get('last_success')))
        return dict(marketplace='US',currency='USD',operations=result)
    async def research(self,operation,parameters,scope,*,on_component=None,managed_pricing=False):
        if operation not in OPERATIONS:raise ValueError('Unsupported research operation')
        generation=self.client.credential_scope;account=self.account()
        record=dict(schema='amazon_market_research.v1',snapshot_id=str(uuid.uuid4()),operation=operation,scope=deepcopy(scope),
            observed_at=None,assembled_at=now(),components={},references=[],limitations=LIMITATIONS[operation],is_demand_evidence=False)
        if operation=='catalog_search': names=['catalog_search']
        elif operation=='pricing': names=['competitive_summary']
        elif operation=='fees': names=['product_fees']
        elif operation=='restrictions': names=['restrictions_'+asin for asin in parameters['asins']]
        else:names=['reference_'+asin for asin in parameters['asins']]
        record['components']={name:dict(operation=name,marketplace='US',status='not_attempted',last_attempt=None,last_success=None,cache_hit=False) for name in names}
        def guard():
            if self.client.credential_scope!=generation or self.account()!=account:raise SPAPIError('CREDENTIAL_SCOPE_CHANGED')
        async def emit():
            guard()
            success=[x['last_success'] for x in record['components'].values() if x.get('status') in {'available','empty','partial'} and (x.get('last_success') or {}).get('observed_at')]
            times=[x['observed_at'] for x in success]+[x['checkpoint']['captured_at'] for x in record['components'].values() if (x.get('checkpoint') or {}).get('captured_at')]
            record['observed_at']=min(times,default=None)
            states=[x['status'] for x in record['components'].values()]
            record['status']='complete' if states and all(x in {'available','empty'} for x in states) else 'partial' if times else 'unavailable'
            if on_component:
                try:await on_component(deepcopy(record))
                except Exception as exc:raise ResearchCheckpointError('RESEARCH_CHECKPOINT_FAILED') from exc
            guard()
        async def collect(name,inputs,fetcher,ttl):
            key=digest([name,inputs,generation,account])
            component=dict(operation=name,inputs=deepcopy(inputs),marketplace='US',status='not_attempted',last_attempt=None,last_success=None,cache_hit=False)
            record['components'][name]=component
            async with self._locks.setdefault(key,asyncio.Lock()):
                guard();cached=self._cache(key)
                if cached and cached['expires_at']>now() and (
                    operation != 'catalog_search' or valid_catalog_items(cached['evidence']['payload'])
                ):
                    component.update(status=cached['status'],last_success=deepcopy(cached['evidence']),valid_result_indices=deepcopy(cached['evidence'].get('valid_result_indices')),cache_hit=True)
                else:
                    component['status']='running';await emit()
                    try:
                        value=await fetcher();guard()
                        if operation == 'catalog_search' and not valid_catalog_items(value):
                            raise SPAPIError('CATALOG_RESPONSE_INVALID')
                        payload_hash=digest(value);observed_at=now()
                        evidence=dict(source_evidence_id='amazon_'+digest([name,inputs,generation,account,payload_hash])[:24],evidence_version=payload_hash,payload_hash=payload_hash,payload=deepcopy(value),observed_at=observed_at,
                            expires_at=(datetime.now(timezone.utc)+ttl).isoformat(),source_type='INFERRED' if operation=='fees' else 'OBSERVED',is_confirmed_fee=False if operation=='fees' else None)
                        metadata=getattr(value,'response_metadata',{})
                        valid_indices=metadata.get('valid_result_indices')
                        component['valid_result_indices']=deepcopy(valid_indices)
                        evidence['valid_result_indices']=deepcopy(valid_indices)
                        status='available'
                        if operation=='reference_enrichment':
                            evidence['observed_at']=value.get('captured_at')
                            status='available' if value.get('status')=='complete' else 'partial' if value.get('status')=='partial' else 'failed'
                        elif operation=='pricing':
                            count=len(valid_indices or [])
                            if count!=len(inputs.get('asins') or []):status='partial' if count else 'failed'
                        elif operation=='fees':
                            count=len(valid_indices or [])
                            if count!=len(inputs.get('quotes') or []):status='partial' if count else 'failed'
                        component.update(status=status,last_response=evidence,last_success=evidence if status in {'available','partial'} else None,last_attempt=dict(attempted=True,status=status,at=observed_at,error_code='BATCH_NO_USABLE_RESULTS' if status=='failed' else 'PARTIAL_RESULT' if status=='partial' else None))
                        if status=='available':self._store(key,dict(schema='amazon_research_cache.v1',cache_identity=[name,inputs,generation,account],status='available',evidence=evidence,expires_at=evidence['expires_at']))
                        object_restricted=operation=='restrictions' and bool(value.get('restrictions'))
                        capability_key='cap:'+digest([operation,generation,account])
                        prior=self._cache(capability_key) or {}
                        self._store(capability_key,dict(schema='amazon_research_cache.v1',cache_identity=[operation,generation,account],record_type='capability',operation=operation,
                            capability='object-restricted' if object_restricted else 'available' if status=='available' else 'error',
                            last_success=dict(at=observed_at,scope=deepcopy(inputs),marketplace='US') if status=='available' else prior.get('last_success'),last_attempt=deepcopy(component['last_attempt'])))
                    except ResearchCheckpointError:
                        raise
                    except Exception as exc:
                        guard();code=sp_api_error_code(exc)
                        component.update(status='forbidden' if code=='HTTP_403' else 'rate_limited' if code=='HTTP_429' or 'BUDGET' in code else 'failed',
                            last_attempt=dict(at=now(),attempted=False if isinstance(exc,RuntimeDenied) else None,status='failed',error_code=code))
                        if code == 'HTTP_429' and managed_pricing:
                            response = getattr(exc, "response", None)
                            if response is not None:
                                component['last_attempt']['retry_after_seconds'] = pricing_retry_seconds(response.headers.get("Retry-After"))
                        capability_key='cap:'+digest([operation,generation,account]);prior=self._cache(capability_key) or {}
                        self._store(capability_key,dict(schema='amazon_research_cache.v1',cache_identity=[operation,generation,account],record_type='capability',operation=operation,capability='error',
                            last_success=prior.get('last_success'),last_attempt=deepcopy(component['last_attempt'])))
                        await emit()
                        if isinstance(exc,RuntimeDenied):raise
            await emit()
            return component
        if operation=='catalog_search':
            component=await collect('catalog_search',parameters,lambda:self.client.search_catalog_official(keyword=parameters.get('keyword'),identifiers=parameters.get('asins'),page_token=parameters.get('page_token'),page_size=parameters.get('page_size',20),**({'include_attributes':True} if parameters.get('include_attributes') else {})),timedelta(days=1))
            if component.get('last_success'):
                payload=component['last_success']['payload'];record['references']=normalize_references(payload,component['last_success'],scope)
                record['pagination']=deepcopy(payload.get('pagination') or {})
                record['api_result_total']=payload.get('numberOfResults');record['result_count']=len(record['references'])
        elif operation=='pricing':
            await collect('competitive_summary',parameters,lambda:self.client.get_competitive_summary_official(parameters['asins'],
                **({'single_attempt': True} if managed_pricing else {})),timedelta(minutes=15))
        elif operation=='fees':
            await collect('product_fees',parameters,lambda:self.client.get_product_fees_official(parameters['quotes']),timedelta(days=1))
        elif operation=='restrictions':
            if not account.get('seller_id'):
                record['components']['listings_restrictions']=dict(operation='listings_restrictions',status='blocked',last_success=None,last_attempt=dict(attempted=False,error_code='SELLER_ID_REQUIRED'))
            else:
                for asin in parameters['asins']:
                    await collect('restrictions_'+asin,dict(asin=asin,seller_id=account['seller_id']),lambda asin=asin:self.client.get_listings_restrictions_official(asin,seller_id=account['seller_id']),timedelta(days=1))
        else:
            if self.official_service is None:
                from app.services.amazon_official_evidence_service import amazon_official_evidence_service
                self.official_service=amazon_official_evidence_service
            for asin in parameters['asins']:
                review_options = {'include_review_impact': True} if parameters.get('include_review_impact') else {}
                async def enrich(asin=asin):
                    async def nested(bundle):
                        record['components']['reference_'+asin]['checkpoint']=deepcopy(bundle)
                        catalog=((bundle.get('components') or {}).get('catalog') or {}).get('last_success')
                        if catalog:
                            references=normalize_references({'items':[(catalog.get('payload') or {}).get('payload') or {}]},catalog,scope)
                            existing={x['reference_id']:x for x in record['references']}
                            existing.update({x['reference_id']:x for x in references});record['references']=list(existing.values())
                        await emit()
                    return await self.official_service.refresh(asin=asin,marketplace='US',on_component=nested,**review_options)
                component=await collect('reference_'+asin,dict(asin=asin,**review_options),enrich,timedelta(hours=1))
                evidence=component.get('last_success')
                if evidence:
                    bundle=evidence['payload']
                    catalog=((bundle.get('components') or {}).get('catalog') or {}).get('last_success')
                    if catalog:
                        existing={x['reference_id']:x for x in record['references']};existing.update({x['reference_id']:x for x in normalize_references({'items':[(catalog.get('payload') or {}).get('payload') or {}]},catalog,scope)});record['references']=list(existing.values())
        await emit()
        return record
