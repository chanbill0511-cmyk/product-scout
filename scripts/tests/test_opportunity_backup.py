import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

SCRIPTS=Path(__file__).parents[1]
spec=importlib.util.spec_from_file_location('backup',SCRIPTS/'workbench_backup.py')
backup=importlib.util.module_from_spec(spec);spec.loader.exec_module(backup)

def h(value,compact=False):
    options=dict(sort_keys=True,ensure_ascii=False,allow_nan=False)
    if compact:options['separators']=(',',':')
    return hashlib.sha256(json.dumps(value,**options).encode()).hexdigest()

class OpportunityBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.path=self.root/'source.sqlite3'
        self.db=sqlite3.connect(self.path);self.addCleanup(self.db.close)
        self.db.executescript('PRAGMA user_version=1; CREATE TABLE documents(namespace TEXT,id TEXT,revision INTEGER,payload TEXT,created_at TEXT,updated_at TEXT,PRIMARY KEY(namespace,id));')
        self.scope=dict(opportunity_id='op-1',marketplace='US',keyword='desk fan',category='general',scope_version=1)
        raw={'items':[{'asin':'B012345678','summaries':[{'itemName':'Synthetic'}]}]}
        body_hash=h(raw,True)
        evidence=dict(source_evidence_id='evidence-1',evidence_version=body_hash,payload_hash=body_hash,payload=raw,observed_at='2026-11-01T00:00:00+00:00',expires_at='2026-11-02T00:00:00+00:00')
        research_ref=dict(reference_id='ref_'+h([self.scope,'B012345678'],True)[:24],asin='B012345678',title='Synthetic',parent_asins=[],child_asins=[],variation_role='unknown',source_type='OBSERVED',is_demand_evidence=False,source_evidence_id='evidence-1',evidence_version=body_hash,observed_at=evidence['observed_at'])
        self.record=dict(snapshot_id='snapshot-1',operation='catalog_search',scope=self.scope,observed_at=evidence['observed_at'],components={'catalog_search':{'status':'available','last_success':evidence}},references=[research_ref],limitations=['Synthetic test data'])
        reference={**research_ref,'reference_id':'reference-1','research_result_id':'snapshot-1','scope':self.scope,'role':'direct','note':''}
        frozen=dict(name='Concept',variant={'name':'Small','attributes':{}},sales_unit={'label':'retail pack','units_per_sale':1},reference_ids=['reference-1'],reference_snapshots=[copy.deepcopy(reference)],scope=self.scope)
        self.version={**frozen,'content_hash':h(frozen),'version_id':'version-1','concept_id':'concept-1','version':1,'created_at':'2026-11-01T00:00:00+00:00'}
        self.op=dict(schema='market_opportunity.v1',opportunity_id='op-1',marketplace='US',keyword='desk fan',category='general',scope_version=1,references=[reference],research_results=[self.record],concepts=[{'concept_id':'concept-1','current_version_id':'version-1','versions':[self.version]}],sourcing_matches=[],demand_evidence=[],conversions=[])
        self.job=dict(job_id='job-1',opportunity_id='op-1',request_id='request-1',operation='catalog_search',expected_revision=1,scope=self.scope,credential_generation='synthetic-generation',account_scope={'seller_id':None,'marketplace':'US','currency':'USD'},parameters={'keyword':'desk fan','page_size':20},submitted_parameters={},submitted_max_attempts=None,max_attempts=12,attempts_used=2,status='succeeded',phase='finished',result=self.record,result_available=True,binding_status='bound')
        self.job['signature']=h(dict(operation='catalog_search',parameters={},max_attempts=None),True)
        self.job['input_hash']=h(['op-1',1,self.scope,'synthetic-generation',self.job['account_scope'],'catalog_search',self.job['parameters'],12],True)
        self.request=dict(job_id='job-1',opportunity_id='op-1',request_id='request-1',expected_revision=1,operation='catalog_search',submitted_parameters={},submitted_max_attempts=None,signature=self.job['signature'])
        self.put('market_opportunities','op-1',self.op,4);self.put('opportunity_research_jobs','job-1',self.job)
        self.put('opportunity_research_requests',h(['op-1','request-1'],True),self.request)
        for operation,request_id,entity,input in [('create','create-1',None,{'keyword':'desk fan'}),('reference','reference-add','reference-1',{'asin':'B012345678','research_result_id':'snapshot-1'}),('concept:new','concept-add','version-1',{'name':'Concept'})]:
            key=h(['create',request_id] if operation=='create' else ['op-1',operation,request_id])
            self.put('market_opportunity_requests',key,dict(opportunity_id='op-1',operation=operation,request_id=request_id,entity_id=entity,input=input,signature=h(input),based_on_revision=1))
    def put(self,namespace,key,payload,revision=1):
        self.db.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?,?,?,?)',(namespace,key,revision,json.dumps(payload),'2026-11-01','2026-11-01'));self.db.commit()
    def verify(self):return backup.inspect_database(self.path)
    def test_full_new_namespaces_roundtrip_preserves_bytes_and_safe_startup_environment(self):
        metadata=self.verify();self.assertEqual(metadata['namespace_counts']['opportunity_research_jobs'],1)
        target=self.root/'backup.sqlite3';backup.create_backup(self.path,target)
        restored=self.root/'restored.sqlite3';result=backup.restore_backup(target,restored)
        self.assertEqual(result['environment']['PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS'],'1')
        with sqlite3.connect(restored) as connection:
            self.assertEqual(json.loads(connection.execute("SELECT payload FROM documents WHERE namespace='opportunity_research_jobs'").fetchone()[0]),self.job)
    def test_job_alias_validates_own_input_without_replacing_first_request(self):
        alias={**self.request,'request_id':'alias-1','submitted_parameters':{'keyword':'DESK FAN'}}
        alias['signature']=h(dict(operation='catalog_search',parameters=alias['submitted_parameters'],max_attempts=None),True)
        self.put('opportunity_research_requests',h(['op-1','alias-1'],True),alias);self.verify()
        alias['submitted_parameters']['keyword']='unrelated';alias['signature']=h(dict(operation='catalog_search',parameters=alias['submitted_parameters'],max_attempts=None),True)
        self.put('opportunity_research_requests',h(['op-1','alias-1'],True),alias)
        with self.assertRaises(backup.BackupError):self.verify()
    def test_missing_reference_original_or_changed_payload_is_rejected(self):
        for mutation in ('missing','payload','identity'):
            with self.subTest(mutation=mutation):
                value=copy.deepcopy(self.op)
                if mutation=='missing':value['research_results']=[]
                elif mutation=='payload':value['research_results'][0]['components']['catalog_search']['last_success']['payload']['items'][0]['asin']='B099999999'
                else:value['research_results'][0]['references'][0]['reference_id']='made-up'
                self.put('market_opportunities','op-1',value,4)
                with self.assertRaises(backup.BackupError):self.verify()
    def test_concept_content_hash_and_current_version_are_verified(self):
        for mutation in ('hash','pointer'):
            value=copy.deepcopy(self.op)
            if mutation=='hash':value['concepts'][0]['versions'][0]['variant']['name']='changed'
            else:value['concepts'][0]['current_version_id']='missing'
            self.put('market_opportunities','op-1',value,4)
            with self.assertRaises(backup.BackupError):self.verify()
    def test_research_job_frozen_signature_and_bound_original_are_verified(self):
        for mutation in ('parameters','signature','record'):
            value=copy.deepcopy(self.job)
            if mutation=='parameters':value['parameters']['keyword']='unrelated'
            elif mutation=='signature':value['signature']='changed'
            else:value['result']['limitations']=['changed-original']
            self.put('opportunity_research_jobs','job-1',value)
            with self.assertRaises(backup.BackupError):self.verify()
    def test_cache_key_and_payload_content_are_verified(self):
        identity=['catalog_search',{'keyword':'desk fan'},'synthetic-generation',{'seller_id':None}]
        evidence=self.record['components']['catalog_search']['last_success']
        cached=dict(schema='amazon_research_cache.v1',cache_identity=identity,status='available',evidence=evidence,expires_at=evidence['expires_at'])
        self.put('opportunity_research_cache',h(identity,True),cached);self.verify()
        bad=copy.deepcopy(cached);bad['evidence']['payload']['items'][0]['asin']='changed'
        self.put('opportunity_research_cache',h(identity,True),bad)
        with self.assertRaises(backup.BackupError):self.verify()
    def test_conversion_request_and_bidirectional_origin_are_verified(self):
        selection=dict(concept_version_id='version-1',match_id=None,quote_id=None,primary_reference_id='reference-1')
        conversion={**selection,'conversion_id':'conversion-1','selection_hash':h(selection),'project_id':'candidate-1','based_on_revision':3,'scope':self.scope}
        self.op['conversions']=[conversion]
        origin=dict(opportunity_id='op-1',opportunity_revision=3,opportunity_scope=self.scope,conversion_id='conversion-1',concept_version_id='version-1',concept_snapshot=self.version,match_snapshot=None,quote_snapshot=None,primary_reference_snapshot=self.op['references'][0])
        candidate=dict(name='Converted',sections={},opportunity_origin=origin,decision_snapshots=[])
        payload={**selection,'name':None}
        request=dict(request_id='convert-1',opportunity_id='op-1',based_on_revision=3,project_id='candidate-1',conversion_id='conversion-1',input=payload,signature=h(payload))
        self.put('market_opportunities','op-1',self.op,4);self.put('candidates','candidate-1',candidate)
        self.put('opportunity_candidate_requests',h(['op-1','convert-1']),request);self.verify()
        request['input']['quote_id']='foreign-quote';request['signature']=h(request['input'])
        self.put('opportunity_candidate_requests',h(['op-1','convert-1']),request)
        with self.assertRaises(backup.BackupError):self.verify()

    def test_reuse_history_and_request_survive_backup_restore_with_strict_links(self):
        selection=dict(concept_version_id='version-1',match_id=None,quote_id=None,primary_reference_id='reference-1')
        first={**selection,'conversion_id':'conversion-1','selection_hash':h(selection),'project_id':'candidate-1','based_on_revision':3,'scope':self.scope}
        second={**selection,'conversion_id':'conversion-2','selection_hash':h(selection),'project_id':'candidate-1','based_on_revision':4,'scope':self.scope}
        self.op['conversions']=[first,second]
        old=dict(opportunity_id='op-1',opportunity_revision=3,opportunity_scope=self.scope,conversion_id='conversion-1',concept_version_id='version-1',concept_snapshot=self.version,match_snapshot=None,quote_snapshot=None,primary_reference_snapshot=self.op['references'][0])
        current={**old,'opportunity_revision':4,'conversion_id':'conversion-2'}
        candidate=dict(name='Converted',sections={},opportunity_origin=current,opportunity_origin_history=[old],decision_snapshots=[],opportunity_research_refs=[])
        original_input={**selection,'name':None}
        original_request=dict(request_id='convert-1',opportunity_id='op-1',based_on_revision=3,project_id='candidate-1',conversion_id='conversion-1',input=original_input,signature=h(original_input))
        reuse_input={**selection,'name':None,'candidate_id':'candidate-1','candidate_revision':1,'preview_token':'a'*64}
        reuse_request=dict(request_id='reuse-1',opportunity_id='op-1',based_on_revision=4,candidate_id='candidate-1',conversion_id='conversion-2',input=reuse_input,signature=h(reuse_input))
        self.put('market_opportunities','op-1',self.op,5);self.put('candidates','candidate-1',candidate)
        self.put('opportunity_candidate_requests',h(['op-1','convert-1']),original_request)
        self.put('opportunity_candidate_reuse_requests',h(['op-1','reuse','reuse-1']),reuse_request)
        self.verify()
        archive=self.root/'reuse-backup.sqlite3';restored=self.root/'reuse-restored.sqlite3'
        backup.create_backup(self.path,archive);backup.restore_backup(archive,restored)
        with sqlite3.connect(restored) as connection:
            saved=json.loads(connection.execute("SELECT payload FROM documents WHERE namespace='candidates' AND id='candidate-1'").fetchone()[0])
        self.assertEqual(saved['opportunity_origin_history'],[old])
        candidate['opportunity_origin_history'][0]['conversion_id']='forged'
        self.put('candidates','candidate-1',candidate)
        with self.assertRaises(backup.BackupError):self.verify()
    def test_frozen_concept_topic_must_match_archived_partial_component(self):
        asin='B012345678'
        raw_topic={'topic':'Original leak complaint'}
        raw={'topics':{'negativeTopics':[raw_topic]}}
        inner_hash=h(raw,True)
        inner=dict(source_evidence_id='topic-source',evidence_version=inner_hash,payload_hash=inner_hash,
                   payload=raw,observed_at='2026-11-01T00:00:00+00:00')
        component=dict(status='available',entity_type='asin',entity_id=asin,marketplace='US',last_success=inner)
        topic=dict(topic='Original leak complaint',kind='review',sentiment='negative',endpoint='item_review_topics',
                   entity_type='asin',entity_id=asin,source_evidence_id='topic-source',raw=raw_topic)
        bundle=dict(asin=asin,marketplace='US',status='partial',components={'item_review_topics':component,
                    'item_review_trends':{'status':'failed'}},review_topics=[topic],return_topics=[])
        outer_hash=h(bundle,True)
        outer=dict(source_evidence_id='bundle-source',evidence_version=outer_hash,payload_hash=outer_hash,
                   payload=bundle,observed_at='2026-11-01T00:00:00+00:00')
        record=dict(snapshot_id='topics-1',operation='reference_enrichment',scope=self.scope,
                    components={'reference_'+asin:{'status':'partial','last_success':outer}},references=[])
        self.op['research_results'].append(record)
        selection=dict(snapshot_id='topics-1',component_key='reference_'+asin,collection='review_topics',index=0,topic_id=None)
        frozen=dict(selection=selection,topic=topic,snapshot_id='topics-1',component_key='reference_'+asin,interpretation='RESEARCH_CUE_ONLY')
        self.version['topic_selections']=[selection];self.version['topic_evidence']=[frozen]
        content={key:value for key,value in self.version.items() if key not in {'version_id','concept_id','version','content_hash','created_at'}}
        self.version['content_hash']=h(content)
        self.put('market_opportunities','op-1',self.op,4);self.verify()
        self.version['topic_evidence'][0]['topic']['raw']={'topic':'Forged claim'}
        content={key:value for key,value in self.version.items() if key not in {'version_id','concept_id','version','content_hash','created_at'}}
        self.version['content_hash']=h(content)
        self.put('market_opportunities','op-1',self.op,4)
        with self.assertRaises(backup.BackupError):self.verify()
    def test_queued_and_running_are_preserved_not_replayed_or_budgets_reset(self):
        for status in ('queued','running'):
            value={**self.job,'status':status,'binding_status':'pending','phase':'collecting' if status=='running' else 'queued'}
            self.put('opportunity_research_jobs','job-1',value)
            target=self.root/(status+'.sqlite3');backup.create_backup(self.path,target)
            output=self.root/(status+'-restored.sqlite3');backup.restore_backup(target,output)
            with sqlite3.connect(output) as connection:
                stored=json.loads(connection.execute("SELECT payload FROM documents WHERE namespace='opportunity_research_jobs'").fetchone()[0])
                self.assertEqual(stored['status'],status);self.assertEqual(stored['attempts_used'],2)

class ResearchDerivedMetadataTests(unittest.TestCase):
    def test_terminal_legacy_input_hash_only_is_derived_after_original_signature_check(self):
        job=dict(job_id='j',opportunity_id='op',expected_revision=1,scope={'keyword':'desk fan'},credential_generation='generation',account_scope={'seller_id':None},operation='catalog_search',parameters={'keyword':'Desk Fan'},max_attempts=12,status='succeeded',request_id='r',submitted_parameters={},submitted_max_attempts=None)
        job['signature']=h(dict(operation='catalog_search',parameters={},max_attempts=None),True)
        request={key:copy.deepcopy(job[key]) for key in ('job_id','opportunity_id','expected_revision','operation','request_id','submitted_parameters','submitted_max_attempts','signature')}
        original=copy.deepcopy(job)
        patch=backup._OPPORTUNITY_VALIDATION.derive_missing_research_input_hash(job,[request])
        self.assertEqual(set(patch),{'input_hash'});self.assertEqual(job,original)
        job.update(patch)
        self.assertEqual(backup._OPPORTUNITY_VALIDATION.derive_missing_research_input_hash(job,[request]),{})
        job['signature']='changed'
        with self.assertRaises(ValueError):backup._OPPORTUNITY_VALIDATION.derive_missing_research_input_hash(job,[request])


class TestDataRecoveryTests(unittest.TestCase):
    def test_default_and_explicit_research_limits(self):
        validator = backup._OPPORTUNITY_VALIDATION
        for count, impact, override, expected in [(1, False, None, 12), (1, True, None, 16),
                                                   (3, True, None, 48), (5, True, None, 50), (1, True, 8, 8)]:
            params = dict(asins=[f"B{i:09d}" for i in range(count)], include_review_impact=impact)
            request = dict(operation="reference_enrichment", submitted_parameters=params, submitted_max_attempts=override)
            self.assertEqual(validator.resolved_request(request, {}), (params, expected))

    def test_inventory_is_exact_and_rejects_changed_or_unknown_orphans(self):
        import sys
        from unittest.mock import patch
        with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
            from quarantine_test_requests import run
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "selection.sqlite3"
            key = h(["create", "request"])
            item = dict(operation="create", request_id="request", opportunity_id="missing", input={}, signature=h({}))
            with sqlite3.connect(path) as db:
                db.executescript("PRAGMA user_version=1; CREATE TABLE documents(namespace TEXT,id TEXT,revision INTEGER,payload TEXT,created_at TEXT,updated_at TEXT,PRIMARY KEY(namespace,id));")
                db.execute("INSERT INTO documents VALUES(?,?,?,?,?,?)", ("market_opportunity_requests", key, 1, json.dumps(item), "a", "b"))
            with self.assertRaises(backup.BackupError):
                backup.inspect_database(path)
            with self.assertRaises(ValueError):
                run(path, "stale")
            run(path, run(path)["fingerprint"])
            self.assertEqual(backup.inspect_database(path)["namespace_counts"]["test_unresolved_opportunity_requests"], 1)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT payload,created_at,updated_at FROM documents WHERE id=?", (key,)).fetchone(), (json.dumps(item), "a", "b"))
                db.execute("UPDATE documents SET payload=? WHERE id=?", (json.dumps(dict(item, operation="changed")), key))
            with self.assertRaises(backup.BackupError):
                backup.inspect_database(path)
