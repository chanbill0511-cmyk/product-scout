"""Opportunity research queue consumed by the existing single Amazon dispatcher."""
from __future__ import annotations
import asyncio
import uuid
import math
import unicodedata
from copy import deepcopy
from app.core.selection_db import SelectionDB,RevisionConflict
from app.integrations.sp_api import sp_api,sp_api_error_code,SPAPIClient
from app.services.amazon_market_research_service import AmazonMarketResearchService,digest,now,OPERATIONS
from app.services.integration_runtime_service import operation_budget_scope,AMAZON_SP,candidate_runtime_scope

JOBS='opportunity_research_jobs'
REQUESTS='opportunity_research_requests'
TERMINAL={'succeeded','partial','failed','cancelled','interrupted','conflict'}

class ResearchJobError(RuntimeError):
    def __init__(self,code,status_code=409):super().__init__(code);self.code=code;self.status_code=status_code

class AmazonResearchJobs:
    namespace=JOBS
    def __init__(self,path=None,*,store=None,service=None,client=None,deadline_seconds=300):
        self.db=SelectionDB(path);self._store=store;self._service=service;self.client=client or sp_api
        self.deadline_seconds=deadline_seconds;self._active=None;self._active_id=None;self._wake=None
    @property
    def store(self):
        if self._store is None:
            from app.services.market_opportunity_service import market_opportunity_store
            self._store=market_opportunity_store
        return self._store
    @property
    def service(self):
        if self._service is None:self._service=AmazonMarketResearchService(self.db.path,client=self.client)
        return self._service
    def _scope(self,opportunity):
        from app.services.market_opportunity_service import opportunity_research_scope
        return opportunity_research_scope(opportunity)
    def _get(self,job_id):
        with self.db.read() as tx:
            row=tx.get(self.namespace,job_id);return deepcopy(row.payload) if row else None
    def _patch(self,job_id,**changes):
        with self.db.write() as tx:
            row=tx.get(self.namespace,job_id)
            if row is None:raise ResearchJobError('RESEARCH_JOB_NOT_FOUND',404)
            value={**row.payload,**deepcopy(changes),'updated_at':now()}
            tx.replace(self.namespace,job_id,value,expected_revision=row.revision,updated_at=value['updated_at'])
            return value
    @staticmethod
    def public(row):return {key:deepcopy(value) for key,value in row.items() if key not in {'credential_generation','result','account_scope','signature'}}
    def get(self,opportunity_id,job_id):
        return self.public(self._owned_result(opportunity_id,job_id))
    def _owned_result(self,opportunity_id,job_id,*,tx=None):
        if tx is None:
            with self.db.read() as read:
                return self._owned_result(opportunity_id,job_id,tx=read)
        row=tx.get(self.namespace,job_id)
        if not row or not self._owns(tx, row.payload, opportunity_id):
            raise ResearchJobError('RESEARCH_JOB_NOT_FOUND',404)
        return row.payload
    def _owns(self, tx, job, opportunity_id):
        return job["opportunity_id"] == opportunity_id and tx.get("market_opportunities", opportunity_id) is not None

    def result(self,opportunity_id,job_id):
        return deepcopy(self._owned_result(opportunity_id,job_id).get('result'))
    def list(self,opportunity_id,limit=20):
        with self.db.read() as tx:
            if not tx.get("market_opportunities",opportunity_id):raise ResearchJobError('OPPORTUNITY_NOT_FOUND',404)
            rows=[x.payload for x in tx.list(self.namespace) if x.payload['opportunity_id']==opportunity_id]
        return [self.public(x) for x in sorted(rows,key=lambda x:(x['created_at'],x['job_id']),reverse=True)[:limit]]
    def queued_jobs(self, tx):
        return [row.payload for row in tx.list(self.namespace) if row.payload['status']=='queued']

    def peek_queued(self):
        with self.db.read() as tx:rows=self.queued_jobs(tx)
        return deepcopy(min(rows,key=lambda x:(x['created_at'],x['job_id']))) if rows else None
    def submit(self,opportunity_id,expected_revision,operation,parameters,*,request_id,max_attempts=None):
        if operation not in OPERATIONS or not isinstance(request_id,str) or not 1<=len(request_id)<=100 or (max_attempts is not None and (type(max_attempts)is not int or not 1<=max_attempts<=50)):
            raise ResearchJobError('INVALID_RESEARCH_REQUEST',422)
        parameters=deepcopy(parameters)
        submitted_parameters=deepcopy(parameters)
        submitted_max_attempts=max_attempts
        allowed={'catalog_search':{'keyword','asins','page_token','page_size'},'reference_enrichment':{'asins','include_review_impact'},'pricing':{'asins'},'fees':{'quotes'},'restrictions':{'asins'}}[operation]
        if not isinstance(parameters,dict) or set(parameters)-allowed:raise ResearchJobError('INVALID_RESEARCH_PARAMETERS',422)
        if 'include_review_impact' in parameters and parameters['include_review_impact'] is not True:raise ResearchJobError('INVALID_RESEARCH_PARAMETERS',422)
        if operation!='catalog_search' and operation!='fees':
            parameters['asins']=SPAPIClient._research_asins(parameters.get('asins'))
            if operation=='reference_enrichment' and len(parameters['asins'])>5:raise ResearchJobError('INSIGHTS_ASIN_LIMIT',422)
        if operation=='fees':
            quotes=parameters.get('quotes')
            if not isinstance(quotes,list) or not 1<=len(quotes)<=20:raise ResearchJobError('FEES_QUOTE_LIMIT',422)
            for quote in quotes:
                if not isinstance(quote,dict) or set(quote)!={'quote_id','asin','currency','selling_price','shipping_price','fulfillment'}:
                    raise ResearchJobError('INVALID_FEE_QUOTE',422)
                if not isinstance(quote['quote_id'],str) or not 1<=len(quote['quote_id'])<=100:raise ResearchJobError('INVALID_FEE_QUOTE',422)
                quote['asin']=SPAPIClient._research_asins([quote['asin']])[0]
                if quote['currency']!='USD' or quote['fulfillment'] not in {'FBA','FBM'}:raise ResearchJobError('INVALID_FEE_QUOTE',422)
                if any(type(quote[key]) not in (int,float) or not math.isfinite(quote[key]) for key in ('selling_price','shipping_price')) or quote['selling_price']<=0 or quote['shipping_price']<0:
                    raise ResearchJobError('INVALID_FEE_QUOTE',422)
            if len({q['quote_id'] for q in quotes})!=len(quotes):raise ResearchJobError('DUPLICATE_QUOTE_ID',422)
        if operation=='catalog_search':
            if parameters.get('keyword') and parameters.get('asins'):raise ResearchJobError('CATALOG_QUERY_CONFLICT',422)
            if parameters.get('asins'):parameters['asins']=SPAPIClient._research_asins(parameters['asins'])
            if parameters.get('keyword') is not None and (not isinstance(parameters['keyword'],str) or not parameters['keyword'].strip() or len(parameters['keyword'])>200):raise ResearchJobError('INVALID_KEYWORD',422)
            if type(parameters.get('page_size',20)) is not int or not 1<=parameters.get('page_size',20)<=20:raise ResearchJobError('INVALID_PAGE_SIZE',422)
            if parameters.get('page_token') is not None and (not isinstance(parameters['page_token'],str) or len(parameters['page_token'])>4000):raise ResearchJobError('INVALID_PAGE_TOKEN',422)
        if max_attempts is None:max_attempts=min(len(parameters['asins'])*(16 if parameters.get('include_review_impact') else 12),50) if operation=='reference_enrichment' else len(parameters['asins'])+2 if operation=='restrictions' else 12
        signature=digest(dict(operation=operation,parameters=submitted_parameters,max_attempts=submitted_max_attempts))
        key=digest([opportunity_id,request_id])
        with self.db.read() as tx:
            if not tx.get("market_opportunities",opportunity_id):raise ResearchJobError('OPPORTUNITY_NOT_FOUND',404)
            previous=tx.get(REQUESTS,key)
            if previous:
                if previous.payload['signature']!=signature:raise ResearchJobError('RESEARCH_REQUEST_CONFLICT')
                return self.get(opportunity_id,previous.payload['job_id'])
        opportunity=self.store.get(opportunity_id)
        if opportunity is None:raise ResearchJobError('OPPORTUNITY_NOT_FOUND',404)
        if opportunity['revision']!=expected_revision:raise RevisionConflict(expected_revision,opportunity['revision'])
        scope=self._scope(opportunity)
        if scope.get('marketplace')!='US':raise ResearchJobError('US_RESEARCH_ONLY',422)
        if operation=='catalog_search' and not parameters.get('asins'):
            keyword=parameters.get('keyword') or opportunity['keyword']
            if ' '.join(unicodedata.normalize('NFKC',keyword).casefold().split())!=scope['keyword']:raise ResearchJobError('RESEARCH_KEYWORD_SCOPE_MISMATCH',422)
            parameters['keyword']=scope['keyword']
        if operation=='catalog_search':
            parameters={key:value for key,value in parameters.items() if value is not None}
            parameters.setdefault('page_size',20)
        generation=self.client.credential_scope
        fingerprint=digest([opportunity_id,expected_revision,scope,generation,self.service.account(),operation,parameters,max_attempts])
        stamp=now();job_id=str(uuid.uuid4())
        row=dict(job_id=job_id,opportunity_id=opportunity_id,request_id=request_id,operation=operation,parameters=parameters,
            input_hash=fingerprint,expected_revision=expected_revision,submitted_parameters=submitted_parameters,submitted_max_attempts=submitted_max_attempts,scope=scope,credential_generation=generation,account_scope=self.service.account(),signature=signature,
            status='queued',phase='queued',created_at=stamp,updated_at=stamp,finished_at=None,cancel_requested=False,
            result=None,result_available=False,progress=dict(completed=0,total=0,attempts_used=0),binding_status='pending',max_attempts=max_attempts,deadline_seconds=self.deadline_seconds,attempts_used=0,error_code=None)
        with self.db.write() as tx:
            owner=tx.get("market_opportunities",opportunity_id)
            if not owner:raise ResearchJobError('OPPORTUNITY_NOT_FOUND',404)
            previous=tx.get(REQUESTS,key)
            if previous:
                if previous.payload['signature']!=signature:raise ResearchJobError('RESEARCH_REQUEST_CONFLICT')
                return self.public(tx.get(self.namespace,previous.payload['job_id']).payload)
            if owner.revision!=expected_revision:raise RevisionConflict(expected_revision,owner.revision)
            active=next((item.payload for item in tx.list(self.namespace) if item.payload.get('status') in {'queued','running'} and item.payload.get('input_hash')==fingerprint),None)
            if active:
                tx.insert(REQUESTS,key,dict(job_id=active['job_id'],opportunity_id=opportunity_id,request_id=request_id,expected_revision=expected_revision,operation=operation,submitted_parameters=submitted_parameters,submitted_max_attempts=submitted_max_attempts,signature=signature),created_at=stamp)
                return {**self.public(active),'reused':True}
            if sum(x.payload['status'] not in TERMINAL for x in tx.list(self.namespace))>=20:raise ResearchJobError('RESEARCH_QUEUE_FULL',429)
            tx.insert(self.namespace,job_id,row,created_at=stamp);tx.insert(REQUESTS,key,dict(job_id=job_id,opportunity_id=opportunity_id,request_id=request_id,expected_revision=expected_revision,operation=operation,submitted_parameters=submitted_parameters,submitted_max_attempts=submitted_max_attempts,signature=signature),created_at=stamp)
        if self._wake:self._wake.set()
        return self.public(row)
    def _guard(self,job):
        if self.client.credential_scope!=job['credential_generation'] or self.service.account()!=job['account_scope']:
            raise ResearchJobError('CREDENTIAL_SCOPE_CHANGED')
        opportunity=self.store.get(job['opportunity_id'])
        if opportunity is None or self._scope(opportunity)!=job['scope']:raise ResearchJobError('RESEARCH_SCOPE_CHANGED')
    def _enter_binding(self,job_id,*,automatic):
        with self.db.write() as tx:
            row=tx.get(self.namespace,job_id)
            if automatic and row.payload.get('cancel_requested'):return False
            value={**row.payload,'phase':'binding','binding_status':'binding','updated_at':now()}
            tx.replace(self.namespace,job_id,value,expected_revision=row.revision,updated_at=value['updated_at'])
            return True
    @staticmethod
    def _stop_record(record,code):
        result=deepcopy(record)
        if result is None:return None
        def stop(record):
            for component in (record.get('components') or {}).values():
                state=component.get('status')
                if state in {'running','not_attempted'}:
                    component['status']='failed' if state=='running' else 'not_attempted'
                    component['last_attempt']=dict(status=component['status'],error_code=code,attempted=None if state=='running' else False)
                if isinstance(component.get('checkpoint'),dict):stop(component['checkpoint'])
            record['status']='partial' if record.get('observed_at') or record.get('captured_at') else 'unavailable'
            record['interruption_code']=code
        stop(result)
        return result
    def _stopped_result(self,job_id,code):
        job=self._get(job_id)
        return deepcopy(job.get('result')) if job.get('phase')=='binding' else self._stop_record(job.get('result'),code)
    async def collect_job(self, job, checkpoint):
        return await self.service.research(job['operation'], job['parameters'], job['scope'], on_component=checkpoint)

    def finish_collection(self, job, result, used):
        self._patch(job['job_id'], status='succeeded' if result['status']=='complete' else 'partial' if result['status']=='partial' else 'failed',
                    phase='collected', finished_at=now(), attempts_used=used)
        if result.get('observed_at'):
            self.publish(job, result)

    def has_observations(self, job, checkpoint):
        return bool(checkpoint.get('observed_at'))

    async def run_one(self,job_id):
        with self.db.write() as tx:
            row=tx.get(self.namespace,job_id)
            if not row or not any(job['job_id'] == job_id for job in self.queued_jobs(tx)):return None
            job={**row.payload,'status':'running','phase':'collecting','updated_at':now()}
            tx.replace(self.namespace,job_id,job,expected_revision=row.revision,updated_at=job['updated_at'])
        budget=None
        already_used = job.get('attempts_used', 0) if job.get('pricing_prior_results') else 0
        async def checkpoint(record):
            current=self._get(job_id)
            if current['cancel_requested']:raise asyncio.CancelledError()
            self._guard(job)
            states=[x.get('status') for x in (record.get('components') or {}).values()]
            self._patch(job_id,result=record,result_available=bool(record),attempts_used=already_used + (budget.used if budget else 0),progress=dict(completed=sum(x not in {'running','not_attempted'} for x in states),total=len(states),attempts_used=already_used + (budget.used if budget else 0)))
        async def execute():
            self._guard(job)
            with candidate_runtime_scope(None),operation_budget_scope(AMAZON_SP,job['max_attempts']-already_used,job_id=job_id) as count:
                nonlocal budget
                budget=count
                return await self.collect_job(job, checkpoint)
        self._active_id=job_id
        self._active=asyncio.create_task(execute())
        try:
            result=await asyncio.wait_for(self._active,timeout=job['deadline_seconds'])
            await checkpoint(result)
            self.finish_collection(job, result, already_used + (budget.used if budget else 0))
        except asyncio.CancelledError:
            requested=self._get(job_id).get('cancel_requested')
            self._patch(job_id,status='cancelled' if requested else 'interrupted',phase='finished',finished_at=now(),error_code='CANCELLED' if requested else 'PROCESS_INTERRUPTED',result=self._stopped_result(job_id,'CANCELLED' if requested else 'PROCESS_INTERRUPTED'),attempts_used=already_used + (budget.used if budget else 0))
            if not requested:raise
        except Exception as exc:
            checkpointed=self._get(job_id).get('result') or {}
            self._patch(job_id,status='partial' if self.has_observations(job, checkpointed) else 'failed',phase='finished',finished_at=now(),error_code=getattr(exc,'code',None) or sp_api_error_code(exc),result=self._stopped_result(job_id,getattr(exc,'code',None) or sp_api_error_code(exc)),attempts_used=already_used + (budget.used if budget else 0))
        finally:self._active=None;self._active_id=None
        return self.public(self._get(job_id))

    def publish(self, job, result):
        self.bind(job['opportunity_id'], job['job_id'], job['expected_revision'], automatic=True)

    def bind(self,opportunity_id,job_id,expected_revision,*,automatic=False):
        self.get(opportunity_id,job_id);job=self._get(job_id)
        if job['status'] not in TERMINAL or not job.get('result') or not job['result'].get('observed_at'):raise ResearchJobError('RESEARCH_RESULT_NOT_READY')
        current=self.store.get(opportunity_id)
        archived=next((x for x in (current or {}).get('research_results',[]) if x.get('snapshot_id')==job['result']['snapshot_id']),None)
        if archived is not None:
            if digest(archived)!=digest(job['result']):raise ResearchJobError('RESEARCH_RESULT_CONFLICT')
            self._patch(job_id,binding_status='bound',phase='finished',current_revision=current['revision'])
            return dict(job=self.get(opportunity_id,job_id),opportunity=current)
        self._guard(job)
        if not self._enter_binding(job_id,automatic=automatic):
            self._patch(job_id,status='cancelled',phase='finished',finished_at=now(),error_code='CANCELLED')
            return dict(job=self.get(opportunity_id,job_id),opportunity=None)
        try:project=self.store.attach_research_result(opportunity_id,job['result'],expected_revision=expected_revision)
        except RevisionConflict as exc:
            self._patch(job_id,status='conflict',binding_status='conflict',error_code='REVISION_CONFLICT',current_revision=exc.current_revision)
            return dict(job=self.get(opportunity_id,job_id),opportunity=None)
        self._patch(job_id,binding_status='bound',phase='finished',current_revision=project['revision'])
        return dict(job=self.get(opportunity_id,job_id),opportunity=project)
    async def cancel(self,opportunity_id,job_id):
        self.get(opportunity_id,job_id)
        with self.db.write() as tx:
            row=tx.get(self.namespace,job_id)
            if not row or not self._owns(tx, row.payload, opportunity_id):raise ResearchJobError('RESEARCH_JOB_NOT_FOUND',404)
            job=row.payload
            accepted=job['status'] not in TERMINAL and job.get('phase')!='binding'
            if accepted:
                value={**job,'cancel_requested':True,'updated_at':now()}
                if job['status']=='queued':value.update(status='cancelled',phase='finished',finished_at=now(),error_code='CANCELLED')
                tx.replace(self.namespace,job_id,value,expected_revision=row.revision,updated_at=value['updated_at'])
        if accepted and self._active_id==job_id and self._active:self._active.cancel()
        return {**self.get(opportunity_id,job_id),'cancelled':accepted}
    def recover_interrupted(self):
        with self.db.write() as tx:
            for row in tx.list(self.namespace):
                if row.payload['status']=='running' or row.payload.get('phase')=='binding':
                    value={**row.payload,'status':'interrupted','phase':'finished','finished_at':now(),'error_code':'PROCESS_INTERRUPTED'}
                    value['result']=deepcopy(row.payload.get('result')) if row.payload.get('phase')=='binding' else self._stop_record(value.get('result'),'PROCESS_INTERRUPTED')
                    tx.replace(self.namespace,row.id,value,expected_revision=row.revision,updated_at=now())

amazon_research_jobs=AmazonResearchJobs()
