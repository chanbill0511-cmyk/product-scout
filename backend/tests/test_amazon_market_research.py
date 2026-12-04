"""Synthetic official-shaped HTTP + real SQLite research queue, never live Amazon."""
import asyncio
import json
from copy import deepcopy
from pathlib import Path
import httpx
import pytest
from app.integrations import sp_api as module
from app.services.integration_runtime_service import IntegrationRuntime,AMAZON_SP
from app.services.amazon_market_research_service import AmazonMarketResearchService
from app.services.amazon_research_jobs import AmazonResearchJobs,ResearchJobError
from app.services.market_opportunity_service import MarketOpportunityStore,opportunity_research_scope

FIXTURE=json.loads((Path(__file__).parent/'fixtures/amazon_market_research/contracts.json').read_text())

@pytest.fixture
async def research(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'_load_sp_credentials',lambda:('synthetic-app','synthetic-secret','synthetic-refresh'))
    client=module.SPAPIClient();await client._client.aclose()
    runtime=IntegrationRuntime(tmp_path/'selection.sqlite3');runtime.update_policy(AMAZON_SP,{'enabled':True,'daily_limit':100},expected_revision=0)
    monkeypatch.setattr(module,'integration_runtime',runtime)
    calls=[]
    async def respond(request):
        calls.append(request)
        if request.method=='POST' and request.url.path=='/auth/o2/token':return httpx.Response(200,json={'access_token':'SYNTHETIC_TOKEN'})
        if request.url.path.startswith('/catalog/'):return httpx.Response(200,json=FIXTURE['catalog'])
        if '/competitiveSummary' in request.url.path:return httpx.Response(200,json=FIXTURE['pricing'])
        if '/feesEstimate' in request.url.path:return httpx.Response(200,json=FIXTURE['fees'])
        if '/restrictions' in request.url.path:return httpx.Response(200,json=FIXTURE['restrictions'])
        return httpx.Response(404)
    client._client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    account={'seller_id':'SYNTHETICSELLER','marketplace':'US','currency':'USD'}
    store=MarketOpportunityStore(tmp_path/'selection.sqlite3')
    opportunity=store.create({'keyword':'desk fan','category':'general','user_scenario':'small desk'},request_id='create')['opportunity']
    service=AmazonMarketResearchService(tmp_path/'selection.sqlite3',client=client,account_loader=lambda:dict(account))
    jobs=AmazonResearchJobs(tmp_path/'selection.sqlite3',store=store,service=service,client=client)
    try:yield client,runtime,calls,store,opportunity,service,jobs,account
    finally:await client._client.aclose()

async def test_new_client_shapes_are_official_and_never_mock_fallback(research):
    client,runtime,calls,*_=research
    await client.search_catalog_official(keyword='desk fan')
    await client.search_catalog_official(identifiers=['B012345678'])
    await client.get_competitive_summary_official(['B012345678'])
    await client.get_product_fees_official([dict(quote_id='quote-1',asin='B012345678',currency='USD',selling_price=20,shipping_price=0,fulfillment='FBA')])
    await client.get_listings_restrictions_official('B012345678',seller_id='SYNTHETICSELLER')
    assert len(calls)==6
    pricing=json.loads(calls[3].content)['requests'][0]
    assert pricing['uri']=='/products/pricing/2022-05-01/items/competitiveSummary' and pricing['method']=='GET'
    fees=json.loads(calls[4].content)
    assert isinstance(fees,list) and fees[0]['FeesEstimateRequest']['IsAmazonFulfilled'] is True
    assert fees[0]['FeesEstimateRequest']['PriceToEstimateFees']['ListingPrice']=={'CurrencyCode':'USD','Amount':20}
    assert calls[5].url.params['sellerId']=='SYNTHETICSELLER'
    assert calls[1].url.params.get('keywords')=='desk fan' and 'identifiers' not in calls[1].url.params
    assert calls[2].url.params.get('identifiersType')=='ASIN' and 'keywords' not in calls[2].url.params
    runtime.update_policy(AMAZON_SP,{'enabled':False},expected_revision=1)
    with pytest.raises(Exception):await client.search_catalog_official(keyword='new')
    assert len(calls)==6

async def test_catalog_cache_preserves_time_unknown_variations_and_no_demand_claim(research):
    client,runtime,calls,store,op,service,jobs,account=research
    scope=opportunity_research_scope(op)
    first=await service.research('catalog_search',{'keyword':'desk fan'},scope)
    before=len(calls)
    second=await service.research('catalog_search',{'keyword':'desk fan'},scope)
    assert len(calls)==before and second['observed_at']==first['observed_at']
    reference=second['references'][0]
    assert reference['variation_role']=='unknown' and reference['is_demand_evidence'] is False
    assert reference['main_image_url']=='https://m.media-amazon.com/images/I/synthetic.jpg'
    assert reference['sales_ranks'][0]['classificationRanks'][0]['rank']==100
    assert 'monthly_sales' not in reference
    caps=service.capabilities()['operations'];catalog=next(x for x in caps if x['operation']=='catalog_search')
    assert catalog['status']=='available' and catalog['role_status']=='unverified'
    account['seller_id']='OTHERSYNTHETIC'
    assert next(x for x in service.capabilities()['operations'] if x['operation']=='catalog_search')['status']=='unverified'

async def test_jobs_idempotent_result_before_bind_and_revision_conflict_keeps_result(research):
    client,runtime,calls,store,op,service,jobs,_=research
    row=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='search-1')
    assert jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='search-1')['job_id']==row['job_id']
    store.update(op['opportunity_id'],{'budget_usd':300},expected_revision=1)
    result=await jobs.run_one(row['job_id'])
    assert result['status']=='conflict' and result['result_available'] is True
    assert all(x['project_id'] is None and x['job_id']==row['job_id'] for x in runtime.history(AMAZON_SP,20))
    raw=jobs.result(op['opportunity_id'],row['job_id']);assert raw['references'][0]['asin']=='B012345678'
    before=len(calls)
    assert jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='search-1')['job_id']==row['job_id']
    assert len(calls)==before
    rebound=jobs.bind(op['opportunity_id'],row['job_id'],2)
    assert rebound['opportunity']['revision']==3
    assert rebound['opportunity']['research_results'][0]['snapshot_id']==raw['snapshot_id']
    assert jobs.bind(op['opportunity_id'],row['job_id'],2)['opportunity']['revision']==3

async def test_new_scope_or_credentials_stop_before_spending_and_restart_never_replays(research):
    client,runtime,calls,store,op,service,jobs,_=research
    row=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='scope')
    store.update(op['opportunity_id'],{'keyword':'another'},expected_revision=1)
    result=await jobs.run_one(row['job_id'])
    assert result['error_code']=='RESEARCH_SCOPE_CHANGED' and not calls
    op=store.get(op['opportunity_id'])
    row=jobs.submit(op['opportunity_id'],op['revision'],'pricing',{'asins':['B012345678']},request_id='restart')
    jobs._patch(row['job_id'],status='running')
    jobs.recover_interrupted()
    assert jobs.get(op['opportunity_id'],row['job_id'])['status']=='interrupted'
    assert await jobs.run_one(row['job_id']) is None and not calls

async def test_queue_cancel_and_missing_seller_are_local_and_keep_budget(research):
    client,runtime,calls,store,op,service,jobs,account=research
    row=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='cancel')
    assert (await jobs.cancel(op['opportunity_id'],row['job_id']))['status']=='cancelled'
    assert jobs.peek_queued() is None and not calls
    account['seller_id']=None
    result=await service.research('restrictions',{'asins':['B012345678']},opportunity_research_scope(op))
    assert result['components']['listings_restrictions']['last_attempt']['error_code']=='SELLER_ID_REQUIRED'
    assert result['status']=='unavailable' and not calls

async def test_fees_are_scenarios_and_bind_exact_usd_inputs(research):
    client,runtime,calls,store,op,service,jobs,account=research
    quotes=[dict(quote_id='quote-1',asin='B012345678',currency='USD',selling_price=20,shipping_price=0,fulfillment='FBM')]
    record=await service.research('fees',{'quotes':quotes},opportunity_research_scope(op))
    evidence=record['components']['product_fees']['last_success']
    assert evidence['source_type']=='INFERRED' and evidence['is_confirmed_fee'] is False
    assert record['components']['product_fees']['inputs']['quotes']==quotes
    with pytest.raises(ResearchJobError):jobs.submit(op['opportunity_id'],1,'fees',{'quotes':[dict(quotes[0],currency='CNY')]},request_id='bad')

async def test_shared_sp_queue_and_auth_singleflight_count_only_sent_http(research):
    client,runtime,calls,*_=research
    active=0;peak=0
    async def respond(request):
        nonlocal active,peak
        calls.append(request);active+=1;peak=max(peak,active)
        try:
            await asyncio.sleep(0.02)
            return httpx.Response(200,json={'access_token':'SYNTHETIC_TOKEN'} if request.method=='POST' and request.url.path=='/auth/o2/token' else FIXTURE['catalog'] if request.url.path.startswith('/catalog/') else FIXTURE['pricing'])
        finally:active-=1
    await client._client.aclose();client._client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    await asyncio.gather(client.search_catalog_official(keyword='desk fan'),client.get_competitive_summary_official(['B012345678']))
    assert len(calls)==3 and sum(r.url.path=='/auth/o2/token' for r in calls)==1 and peak==1
    assert len(runtime.history(AMAZON_SP,20))==3

async def test_nested_insights_checkpoint_survives_cancel_without_replaying(research):
    client,runtime,calls,store,op,service,jobs,_=research
    ready=asyncio.Event()
    class Official:
        async def refresh(self,*,asin,marketplace,on_component):
            item=deepcopy(FIXTURE['catalog']['items'][0])
            bundle=dict(schema='amazon_official_bundle.v2',snapshot_id='official-1',asin=asin,marketplace='US',captured_at='2026-11-01T00:00:00+00:00',status='partial',components={
                'catalog':{'status':'available','last_success':{'payload':{'payload':item},'observed_at':'2026-11-01T00:00:00+00:00','source_evidence_id':'catalog-evidence','evidence_version':'catalog-version'}}})
            await on_component(bundle);ready.set();await asyncio.Future()
    service.official_service=Official()
    row=jobs.submit(op['opportunity_id'],1,'reference_enrichment',{'asins':['B012345678']},request_id='insights')
    running=asyncio.create_task(jobs.run_one(row['job_id']));await ready.wait()
    await jobs.cancel(op['opportunity_id'],row['job_id']);await running
    job=jobs.get(op['opportunity_id'],row['job_id']);raw=jobs.result(op['opportunity_id'],row['job_id'])
    assert job['status']=='cancelled' and raw['observed_at']=='2026-11-01T00:00:00+00:00'
    assert raw['components']['reference_B012345678']['checkpoint']['snapshot_id']=='official-1'
    assert raw['references'][0]['source_evidence_id']=='catalog-evidence'
    assert await jobs.run_one(row['job_id']) is None and not calls

async def test_research_http_version_contract_and_pure_capabilities(research,monkeypatch):
    from fastapi import FastAPI
    from importlib import import_module
    from app.api.v1.auth import require_owner
    client,runtime,calls,store,op,service,jobs,_=research
    api=import_module('app.api.v1.opportunity_research')
    monkeypatch.setattr(api,'amazon_research_jobs',jobs)
    app=FastAPI();app.include_router(api.router,prefix='/opportunities');app.dependency_overrides[require_owner]=lambda:object()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as http:
        path='/opportunities/'+op['opportunity_id']
        assert (await http.get(path+'/research-capabilities')).status_code==200 and not calls
        body={'request_id':'http-1','operation':'catalog_search','parameters':{}}
        assert (await http.post(path+'/research-jobs',json=body)).status_code==428
        response=await http.post(path+'/research-jobs',headers={'If-Match':'1'},json=body)
        assert response.status_code==200,response.text
        job=response.json()['data']['job'];await jobs.run_one(job['job_id'])
        result=await http.get(path+'/research-jobs/'+job['job_id']+'/result')
        assert result.json()['data']['result']['references'][0]['asin']=='B012345678'
        assert (await http.post(path+'/research-jobs',headers={'If-Match':'1'},json=body)).json()['data']['job']['job_id']==job['job_id']
        assert (await http.post(path+'/research-jobs',headers={'If-Match':'1'},json={**body,'request_id':'http-2'})).status_code==409

async def test_all_item_errors_do_not_verify_batch_or_become_available_fees(research):
    client,runtime,calls,store,op,service,jobs,account=research
    async def respond(request):
        calls.append(request)
        if request.url.path=='/auth/o2/token':return httpx.Response(200,json={'access_token':'SYNTHETIC_TOKEN'})
        return httpx.Response(200,json=[{'Status':'ClientError','Error':{'Code':'Forbidden'}}])
    await client._client.aclose();client._client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    quotes=[dict(quote_id='quote-1',asin='B012345678',currency='USD',selling_price=20,shipping_price=0,fulfillment='FBA')]
    record=await service.research('fees',{'quotes':quotes},opportunity_research_scope(op))
    component=record['components']['product_fees']
    assert record['status']=='unavailable' and component['last_success'] is None
    assert component['last_response']['payload'][0]['Status']=='ClientError'
    assert component['last_attempt']['error_code']=='BATCH_NO_USABLE_RESULTS'
    [attempt]=[x for x in runtime.history(AMAZON_SP,10) if x['operation']=='product_fees']
    assert attempt['status']=='failed' and attempt['error_code']=='BATCH_NO_USABLE_RESULTS'
    assert next(x for x in service.capabilities()['operations'] if x['operation']=='fees')['status']=='error'

async def test_real_official_service_partial_budget_keeps_primary_bundle_and_original_time(research,monkeypatch,tmp_path):
    from app.services import amazon_official_evidence_service as official
    client,runtime,calls,store,op,service,jobs,account=research
    runtime.update_policy(AMAZON_SP,{'daily_limit':3},expected_revision=1)
    async def respond(request):
        calls.append(request)
        if request.url.path=='/auth/o2/token':return httpx.Response(200,json={'access_token':'SYNTHETIC_TOKEN'})
        if request.url.path.startswith('/catalog/'):
            return httpx.Response(200,json=FIXTURE['catalog']['items'][0])
        return httpx.Response(200,json={'asin':'B012345678','marketplaceId':'ATVPDKIKX0DER','topics':{'positiveTopics':[],'negativeTopics':[]}})
    await client._client.aclose();client._client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(official,'sp_api',client)
    service.official_service=official.AmazonOfficialEvidenceService(tmp_path/'official.sqlite3')
    row=jobs.submit(op['opportunity_id'],1,'reference_enrichment',{'asins':['B012345678']},request_id='partial-insights')
    result=await jobs.run_one(row['job_id']);raw=jobs.result(op['opportunity_id'],row['job_id'])
    assert result['status']=='partial' and len(calls)==3
    bundle=raw['components']['reference_B012345678']['last_success']['payload']
    assert bundle['schema']=='amazon_official_bundle.v2' and bundle['status']=='partial'
    assert bundle['components']['item_review_trends']['last_attempt']['attempted'] is False
    assert raw['observed_at']==bundle['captured_at']
    assert store.get(op['opportunity_id'])['research_results'][0]['snapshot_id']==raw['snapshot_id']

async def test_accepted_cross_process_cancel_prevents_binding_and_binding_phase_refuses_cancel(research):
    client,runtime,calls,store,op,service,jobs,account=research
    row=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='cancel-barrier')
    record=await service.research('catalog_search',{'keyword':'desk fan'},opportunity_research_scope(op))
    jobs._patch(row['job_id'],status='running',result=record,result_available=True)
    cancelled=await jobs.cancel(op['opportunity_id'],row['job_id'])
    assert cancelled['cancelled'] is True
    jobs._patch(row['job_id'],status='succeeded')
    result=jobs.bind(op['opportunity_id'],row['job_id'],1,automatic=True)
    assert result['opportunity'] is None and not store.get(op['opportunity_id'])['research_results']
    # Explicit later manual archival may be requested, but cancellation cannot race its transaction.
    assert jobs._enter_binding(row['job_id'],automatic=False)
    jobs._patch(row['job_id'],status='running')
    assert (await jobs.cancel(op['opportunity_id'],row['job_id']))['cancelled'] is False

async def test_archived_exact_replay_recovers_after_scope_and_credentials_change(research):
    client,runtime,calls,store,op,service,jobs,account=research
    row=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='bound-history')
    await jobs.run_one(row['job_id'])
    bound=store.get(op['opportunity_id'])
    changed=store.update(op['opportunity_id'],{'keyword':'different direction'},expected_revision=bound['revision'])['opportunity']
    client._refresh_token='changed-synthetic-refresh'
    count=len(calls)
    recovered=jobs.bind(op['opportunity_id'],row['job_id'],1)
    assert recovered['opportunity']['revision']==changed['revision'] and len(calls)==count
    assert jobs.submit(op['opportunity_id'],changed['revision'],'catalog_search',{},request_id='bound-history')['job_id']==row['job_id']

async def test_recovery_marks_nested_running_checkpoint_incomplete(research):
    _,_,calls,_,op,_,jobs,_=research
    row=jobs.submit(op['opportunity_id'],1,'reference_enrichment',{'asins':['B012345678']},request_id='nested-restart')
    partial={'snapshot_id':'outer','observed_at':'2026-11-01T00:00:00Z','components':{'reference_B012345678':{'status':'running','checkpoint':{'captured_at':'2026-11-01T00:00:00Z','components':{'item_review_topics':{'status':'running'}}}}}}
    jobs._patch(row['job_id'],status='running',result=partial,result_available=True)
    jobs.recover_interrupted()
    recovered=jobs.result(op['opportunity_id'],row['job_id'])
    assert recovered['components']['reference_B012345678']['status']=='failed'
    assert recovered['components']['reference_B012345678']['checkpoint']['components']['item_review_topics']['status']=='failed'
    assert not calls

async def test_binding_crash_keeps_exact_archived_record_for_replay(research):
    client,runtime,calls,store,op,service,jobs,account=research
    row=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='bind-crash')
    record=await service.research('catalog_search',{'keyword':'desk fan'},opportunity_research_scope(op))
    jobs._patch(row['job_id'],status='succeeded',phase='binding',binding_status='binding',result=record,result_available=True)
    stored=store.attach_research_result(op['opportunity_id'],record,expected_revision=1)
    before=json.dumps(record,sort_keys=True)
    jobs.recover_interrupted()
    assert json.dumps(jobs.result(op['opportunity_id'],row['job_id']),sort_keys=True)==before
    client._refresh_token='different-synthetic-refresh'
    recovered=jobs.bind(op['opportunity_id'],row['job_id'],1)
    assert recovered['opportunity']['revision']==stored['revision']
    assert recovered['job']['binding_status']=='bound'

async def test_only_same_base_scope_inputs_active_jobs_are_shared_by_new_request_ids(research):
    _,_,calls,store,op,_,jobs,_=research
    first=jobs.submit(op['opportunity_id'],1,'catalog_search',{},request_id='first-active')
    alias=jobs.submit(op['opportunity_id'],1,'catalog_search',{'keyword':'Desk Fan'},request_id='second-active')
    assert alias['job_id']==first['job_id'] and alias['reused'] is True
    assert jobs._get(first['job_id'])['request_id']=='first-active'
    assert not calls
    store.update(op['opportunity_id'],{'budget_usd':200},expected_revision=1)
    newer=jobs.submit(op['opportunity_id'],2,'catalog_search',{},request_id='new-base')
    assert newer['job_id']!=first['job_id']
    jobs._patch(newer['job_id'],status='failed')
    after_done=jobs.submit(op['opportunity_id'],2,'catalog_search',{},request_id='new-after-failed')
    assert after_done['job_id']!=newer['job_id']

async def test_partial_batch_verification_names_only_successful_asins(research):
    client,runtime,calls,store,op,service,jobs,account=research
    async def respond(request):
        if request.url.path=='/auth/o2/token':return httpx.Response(200,json={'access_token':'SYNTHETIC_TOKEN'})
        good=deepcopy(FIXTURE['pricing']['responses'][0])
        return httpx.Response(200,json={'responses':[good,{'request':{'asin':'B099999999','marketplaceId':'ATVPDKIKX0DER'},'status':{'statusCode':403},'body':{}}]})
    await client._client.aclose();client._client=httpx.AsyncClient(transport=httpx.MockTransport(respond))
    await client.get_competitive_summary_official(['B012345678','B099999999'])
    config={key:(True,client.credential_scope if key==AMAZON_SP else 'fixture') for key in ('amazon_sp','scraper_1688','candidate_summary_ai')}
    verified=next(x for x in runtime.status(config)['providers'] if x['provider']==AMAZON_SP)['verification']
    assert verified['entity_id']=='B012345678'
