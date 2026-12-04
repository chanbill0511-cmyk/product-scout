"""Real client -> component cache -> normalization; all HTTP uses MockTransport."""
import asyncio
import base64
import hashlib
import json
from copy import deepcopy
from importlib import import_module

import httpx
import pytest

from app.integrations import sp_api as module
from app.services import amazon_official_evidence_service as evidence
from app.services.integration_runtime_service import IntegrationRuntime, AMAZON_SP
from app.services.amazon_official_normalizer import schema_requirements


@pytest.fixture
def client_runtime(tmp_path, monkeypatch):
    credentials = ['synthetic-app', 'synthetic-secret', 'synthetic-refresh']
    monkeypatch.setattr(module, '_load_sp_credentials', lambda: tuple(credentials))
    client = module.SPAPIClient()
    runtime = IntegrationRuntime(tmp_path/'selection.sqlite3')
    runtime.update_policy(AMAZON_SP, {'enabled':True, 'daily_limit':100}, expected_revision=0)
    monkeypatch.setattr(module, 'integration_runtime', runtime)
    monkeypatch.setattr(evidence, 'sp_api', client)
    # Avoid real one-second pacing in adapter tests; requests still use real runtime accounting.
    async def feedback(path, **kwargs):
        return await client._official_request('GET', path, **kwargs)
    monkeypatch.setattr(client, '_feedback_request', feedback)
    return client, runtime, credentials


async def transport_for(client, handler):
    await client._client.aclose()
    client._client=httpx.AsyncClient(transport=httpx.MockTransport(handler))


def token_or_catalog(request):
    if request.method == 'POST':
        return httpx.Response(200,json={'access_token':'synthetic-token'})
    if request.url.path.startswith('/catalog/'):
        return httpx.Response(200,json={'asin':'B012345678','summaries':[]})


async def test_partial_component_recovery_preserves_observed_at_and_versions(client_runtime,tmp_path):
    client,runtime,_=client_runtime
    counts={}
    broken=True
    def respond(request):
        standard=token_or_catalog(request)
        if standard is not None:return standard
        name=request.url.path.rsplit('/',1)[-1];counts[name]=counts.get(name,0)+1
        if name=='trends' and broken:return httpx.Response(403,json={'errors':[{'code':'Unauthorized'}]})
        return httpx.Response(200,json={'asin':'B012345678','dateRange':{'startDate':'2026-10-01','endDate':'2026-11-01'},'topics':{'positiveTopics':[{'topic':'Easy','asinMetrics':{'numberOfMentions':7}}],'negativeTopics':[{'topic':'Hot','asinMetrics':{'numberOfMentions':3,'starRatingImpact':-0.2}}]}})
    await transport_for(client,respond)
    service=evidence.AmazonOfficialEvidenceService(tmp_path/'cache.sqlite3')
    checkpoints=[]
    async def checkpoint(value):checkpoints.append(deepcopy(value))
    async with client._client:
        first=await service.refresh(asin='B012345678',on_component=checkpoint)
        assert first['status']=='partial'
        assert first['components']['item_review_trends']['status']=='forbidden'
        good=first['components']['item_review_topics']['last_success']
        broken=False
        second=await service.refresh(asin='B012345678',force_refresh=True)
        assert second['status']=='complete'
        assert counts=={'topics':1,'trends':2}
        assert second['components']['item_review_topics']['last_success']==good
        assert second['captured_at']==good['observed_at'] or second['captured_at']<good['observed_at']
        assert checkpoints and checkpoints[-1]['status']=='partial'
        assert all(x['snapshot_id']==first['snapshot_id'] for x in checkpoints)
        assert second['review_topics'][0]['mentions']==7
        assert {x['sentiment'] for x in second['review_topics']}=={'positive','negative'}
        tasks=evidence.build_official_followup_tasks(second)
        assert len(tasks)==3 and all('Hot' in x['title'] for x in tasks)
        assert all(x['details']['source_evidence_id'] in {v['last_success']['source_evidence_id'] for v in second['components'].values() if v.get('last_success')} for x in tasks)


async def test_204_is_empty_access_not_fabricated_observation(client_runtime,tmp_path):
    client,runtime,_=client_runtime
    def respond(request):
        standard=token_or_catalog(request)
        return standard if standard is not None else httpx.Response(204)
    await transport_for(client,respond)
    async with client._client:
        result=await evidence.AmazonOfficialEvidenceService(tmp_path/'cache.sqlite3').refresh(asin='B012345678')
    assert result['status']=='complete'
    assert result['components']['item_review_topics']['status']=='empty'
    assert result['review_topics']==[]
    assert client.get_status()['insights_verified'] is True
    assert all(x['status']=='succeeded' for x in runtime.history(AMAZON_SP,10))


async def test_batch_scope_change_never_reverifies_new_credentials(client_runtime,monkeypatch):
    client,_,credentials=client_runtime
    n=0
    async def respond(path,**kwargs):
        nonlocal n
        n+=1
        if n==1:return {'topics':[]}
        credentials[-1]='new-synthetic-refresh';client.reload_credentials()
        raise module.SPAPIError('CREDENTIAL_SCOPE_CHANGED')
    monkeypatch.setattr(client,'_feedback_request',respond)
    try:
        with pytest.raises(module.SPAPIError,match='CREDENTIAL_SCOPE_CHANGED'):
            await client.get_customer_feedback_official(marketplace_id='ATVPDKIKX0DER',asin='B012345678')
        assert client.get_status()['insights_verified'] is False
    finally:await client._client.aclose()


async def test_callback_failure_stops_before_next_component(client_runtime,tmp_path):
    client,_,_=client_runtime
    calls=[]
    def respond(request):calls.append(request.url.path);return token_or_catalog(request)
    await transport_for(client,respond)
    async def checkpoint(snapshot):
        if snapshot['components']['catalog']['status']=='available':raise ValueError('checkpoint rejected')
    async with client._client:
        with pytest.raises(ValueError,match='checkpoint rejected'):
            await evidence.AmazonOfficialEvidenceService(tmp_path/'cache.sqlite3').refresh(asin='B012345678',on_component=checkpoint)
    assert len(calls)==2


async def test_schema_checksum_bounds_no_lwa_header_and_no_external_refs(client_runtime):
    client,runtime,_=client_runtime
    document={'required':['item_name'],'properties':{'item_name':{'title':'商品名'}},'allOf':[{'if':{'required':['battery']},'then':{'required':['battery_type']}}]}
    body=json.dumps(document).encode()
    descriptor={'link':{'resource':'https://selling-partner-definitions-prod-iad.s3.amazonaws.com/schema.json?synthetic=1'},'checksum':base64.b64encode(hashlib.md5(body).digest()).decode()}
    calls=[]
    def respond(request):calls.append(request);return httpx.Response(200,content=body)
    await transport_for(client,respond)
    async with client._client:
        result=await client.download_product_type_schema(descriptor,marketplace_id='ATVPDKIKX0DER')
        assert result==document and 'x-amz-access-token' not in calls[0].headers
        assert schema_requirements(result)['status']=='unresolved'
        assert schema_requirements(result)['requirements'][0]['field']=='item_name'
        with pytest.raises(module.SPAPIError,match='CHECKSUM'):
            await client.download_product_type_schema({**descriptor,'checksum':'invalid'},marketplace_id='ATVPDKIKX0DER')
        for url in ('http://127.0.0.1/schema','https://example.org/schema','https://selling-partner-definitions-x.s3.amazonaws.com.evil.org/schema'):
            with pytest.raises(module.SPAPIError,match='RESOURCE_INVALID'):
                await client.download_product_type_schema({**descriptor,'link':{'resource':url}},marketplace_id='ATVPDKIKX0DER')
    assert len(calls)==2 and len(runtime.history(AMAZON_SP,10))==2


def test_all_return_topics_have_separate_qc_and_missing_metrics_stay_null():
    raw={'browseNodeId':'2425149011','marketplaceId':'ATVPDKIKX0DER','dateRange':{'startDate':'2026-10-01','endDate':'2026-11-01'},'topics':[{'topic':str(i),'browseNodeMetrics':{'occurrencePercentage':i}} for i in range(10)]}
    topics=evidence.extract_feedback_topics({'browse_node_return_topics':raw},'return')
    assert len(topics)==10 and all(x['mentions'] is None for x in topics)
    assert topics[0]['metrics']['browse_node']=={'occurrencePercentage':0}
    assert len(evidence.build_official_followup_tasks({'snapshot_id':'s','return_topics':topics}))==10


@pytest.mark.parametrize('case,expected', [('redirect','SCHEMA_REDIRECT_REJECTED'),('oversize','SCHEMA_TOO_LARGE'),('complexity','SCHEMA_COMPLEXITY_LIMIT')])
async def test_schema_download_limits(client_runtime,case,expected):
    client,_,_=client_runtime
    body=(b'x'*(1024*1024+1)) if case=='oversize' else json.dumps({'a':[[[[[]]]]]}).encode()
    if case=='complexity':
        nested={}
        for _ in range(70):nested={'nested':nested}
        body=json.dumps(nested).encode()
    descriptor={'link':{'resource':'https://selling-partner-definitions-prod-iad.s3.amazonaws.com/schema'},'checksum':base64.b64encode(hashlib.md5(body).digest()).decode()}
    def respond(request):return httpx.Response(302,headers={'Location':'https://example.org'}) if case=='redirect' else httpx.Response(200,content=body)
    await transport_for(client,respond)
    async with client._client:
        with pytest.raises(module.SPAPIError,match=expected):
            await client.download_product_type_schema(descriptor,marketplace_id='ATVPDKIKX0DER')


@pytest.mark.parametrize('entries,accepted', [(23000, True), (100001, False)])
async def test_realistic_large_schema_is_parsed_but_node_budget_remains_bounded(client_runtime, entries, accepted):
    client, _, _ = client_runtime
    document = {'required': ['item_name'], 'properties': {'item_name': {'type': 'string'}},
                '$defs': {'allowed_values': {'enum': list(range(entries))}}}
    body = json.dumps(document).encode()
    assert len(body) < 1024 * 1024
    descriptor = {'link': {'resource': 'https://selling-partner-definitions-prod-iad.s3.amazonaws.com/schema'},
                  'checksum': base64.b64encode(hashlib.md5(body).digest()).decode()}
    await transport_for(client, lambda request: httpx.Response(200, content=body))
    async with client._client:
        if accepted:
            parsed = await client.download_product_type_schema(descriptor, marketplace_id='ATVPDKIKX0DER')
            resolution = schema_requirements(parsed)
            assert resolution['status'] == 'resolved'
            assert [item['field'] for item in resolution['requirements']] == ['item_name']
        else:
            with pytest.raises(module.SPAPIError, match='SCHEMA_COMPLEXITY_LIMIT'):
                await client.download_product_type_schema(descriptor, marketplace_id='ATVPDKIKX0DER')
            assert 'SCHEMA_RESOLUTION_LIMIT' in schema_requirements(document)['limitations']


async def test_component_cache_singleflight_does_not_duplicate_http(client_runtime,tmp_path):
    client,runtime,_=client_runtime
    calls=[]
    async def respond(request):
        calls.append(request.url.path)
        await asyncio.sleep(0)
        standard=token_or_catalog(request)
        return standard if standard is not None else httpx.Response(200,json={'topics':{'negativeTopics':[],'positiveTopics':[]}})
    await transport_for(client,respond)
    service=evidence.AmazonOfficialEvidenceService(tmp_path/'cache.sqlite3')
    async with client._client:
        first,second=await asyncio.gather(service.refresh(asin='B012345678'),service.refresh(asin='B012345678'))
    assert first['status']==second['status']=='complete'
    assert len(calls)==4
    assert len(runtime.history(AMAZON_SP,10))==4


async def test_schema_cancellation_closes_attempt_without_verification(client_runtime):
    client,runtime,_=client_runtime
    started=asyncio.Event()
    async def respond(request):
        started.set()
        await asyncio.Future()
    await transport_for(client,respond)
    async with client._client:
        task=asyncio.create_task(client.download_product_type_schema({'link':{'resource':'https://selling-partner-definitions-prod-iad.s3.amazonaws.com/schema'},'checksum':'unused'},marketplace_id='ATVPDKIKX0DER'))
        await started.wait();task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
    [attempt]=runtime.history(AMAZON_SP,10)
    assert attempt['status']=='interrupted' and attempt['error_code']=='CANCELLED'


async def test_ptd_schema_is_downloaded_and_signed_query_never_archived(client_runtime,tmp_path):
    client,_,_=client_runtime
    document={'required':['item_name'],'properties':{'item_name':{'title':'商品名'}}}
    body=json.dumps(document).encode()
    checksum=base64.b64encode(hashlib.md5(body).digest()).decode()
    signed='https://selling-partner-definitions-prod-iad.s3.amazonaws.com/schema.json?X-Amz-Signature=SYNTHETIC_SIGNATURE'
    def respond(request):
        if request.url.host.endswith('.s3.amazonaws.com'):return httpx.Response(200,content=body)
        standard=token_or_catalog(request)
        if standard is not None:return standard
        if request.url.path.startswith('/definitions/'):
            return httpx.Response(200,json={'schema':{'link':{'resource':signed,'verb':'GET'},'checksum':checksum},'metaSchema':{'link':{'resource':signed,'verb':'GET'}}})
        return httpx.Response(204)
    await transport_for(client,respond)
    service=evidence.AmazonOfficialEvidenceService(tmp_path/'cache.sqlite3')
    async with client._client:
        result=await service.refresh(asin='B012345678',product_type='BOTTLE')
    assert result['status']=='complete'
    assert result['listing_requirements'][0]['field']=='item_name'
    assert result['schema_resolution']['checksum_verified'] is True
    assert 'SYNTHETIC_SIGNATURE' not in json.dumps(result)
    task=next(x for x in evidence.build_official_followup_tasks(result) if x['type']=='COMPLIANCE')
    assert task['details']['schema_resolution']['status']=='resolved'


async def test_budget_denial_reports_unattempted_expected_components(client_runtime,tmp_path):
    client,runtime,_=client_runtime
    runtime.update_policy(AMAZON_SP,{'daily_limit':1},expected_revision=1)
    calls=[]
    def respond(request):calls.append(request.url.path);return token_or_catalog(request)
    await transport_for(client,respond)
    snapshots=[]
    async def checkpoint(snapshot):snapshots.append(deepcopy(snapshot))
    async with client._client:
        result=await evidence.AmazonOfficialEvidenceService(tmp_path/'cache.sqlite3').refresh(asin='B012345678',browse_node_id='123',on_component=checkpoint)
    assert len(calls)==1  # LWA consumed the only allowed HTTP attempt.
    assert snapshots[0]['components']['item_review_topics']['status']=='not_attempted'
    assert result['status']=='unavailable'
    assert result['components']['catalog']['last_attempt']['attempted'] is False
    assert result['components']['catalog']['last_attempt']['error_code']=='INTEGRATION_BUDGET_EXHAUSTED'
    assert all(result['components'][key]['status']=='not_attempted' for key in result['expected_components'] if key!='catalog')
    assert all(result['components'][key]['last_attempt']['attempted'] is False for key in result['expected_components'])


async def test_exact_verified_endpoint_entity_and_safe_response_metadata_persist(client_runtime,tmp_path):
    client,runtime,_=client_runtime
    def respond(request):
        standard=token_or_catalog(request)
        if standard is not None:return standard
        return httpx.Response(200,headers={'x-amzn-RequestId':'request-id-123'},json={'asin':'B012345678','topics':{'positiveTopics':[],'negativeTopics':[]}})
    await transport_for(client,respond)
    async with client._client:
        result=await evidence.AmazonOfficialEvidenceService(tmp_path/'cache.sqlite3').refresh(asin='B012345678')
    config={key:(True,client.credential_scope if key==AMAZON_SP else 'test') for key in ('amazon_sp','scraper_1688','candidate_summary_ai')}
    verified=next(x for x in runtime.status(config)['providers'] if x['provider']==AMAZON_SP)['verification']
    assert verified['operation']=='item_review_trends'
    assert verified['entity_type']=='asin' and verified['entity_id']=='B012345678'
    component=result['components']['item_review_topics']
    assert component['last_attempt']['request_id']=='request-id-123'
    assert component['last_success']['http_status']==200
    assert component['last_success']['parser_version']=='amazon-official-normalizer.v2'
