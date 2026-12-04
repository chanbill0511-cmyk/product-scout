"""Owner-only read-only research jobs; external effects run in the shared dispatcher."""
from typing import Annotated,Optional,Literal
from fastapi import APIRouter,Depends,Header,HTTPException,Query
from pydantic import BaseModel,Field,ConfigDict
from app.api.v1.auth import require_owner
from app.api.v1.settings import _runtime_revision
from app.core.selection_db import RevisionConflict
from app.schemas.common import APIResponse
from app.services.amazon_research_jobs import amazon_research_jobs,ResearchJobError

router=APIRouter(dependencies=[Depends(require_owner)])
IfMatch=Annotated[Optional[list[str]],Header(alias='If-Match')]
class ResearchCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:str=Field(min_length=1,max_length=100)
    operation:Literal['catalog_search','reference_enrichment','pricing','fees','restrictions']
    parameters:dict=Field(default_factory=dict)
    max_attempts:Optional[int]=Field(default=None,ge=1,le=50,strict=True)

def guarded(callback):
    try:return callback()
    except ResearchJobError as exc:raise HTTPException(exc.status_code,detail={'code':exc.code}) from exc
    except RevisionConflict as exc:raise HTTPException(409,detail={'code':'REVISION_CONFLICT','expected_revision':exc.expected_revision,'current_revision':exc.current_revision}) from exc
    except (ValueError,KeyError,TypeError) as exc:raise HTTPException(getattr(exc,'status_code',422),detail={'code':getattr(exc,'code','INVALID_RESEARCH_REQUEST')}) from exc

@router.post('/{opportunity_id}/research-jobs')
def submit_research(opportunity_id:str,payload:ResearchCreate,if_match:IfMatch=None):
    return APIResponse(data={'job':guarded(lambda:amazon_research_jobs.submit(opportunity_id,_runtime_revision(if_match),payload.operation,payload.parameters,request_id=payload.request_id,max_attempts=payload.max_attempts))},source='real')

@router.get('/{opportunity_id}/research-jobs')
def list_research(opportunity_id:str,limit:int=Query(20,ge=1,le=100)):
    return APIResponse(data={'jobs':guarded(lambda:amazon_research_jobs.list(opportunity_id,limit))},source='real')

@router.get('/{opportunity_id}/research-jobs/{job_id}')
def get_research(opportunity_id:str,job_id:str):
    return APIResponse(data={'job':guarded(lambda:amazon_research_jobs.get(opportunity_id,job_id))},source='real')

@router.get('/{opportunity_id}/research-jobs/{job_id}/result')
def result_research(opportunity_id:str,job_id:str):
    return APIResponse(data={'result':guarded(lambda:amazon_research_jobs.result(opportunity_id,job_id))},source='real')

@router.post('/{opportunity_id}/research-jobs/{job_id}/bind')
def bind_research(opportunity_id:str,job_id:str,if_match:IfMatch=None):
    return APIResponse(data=guarded(lambda:amazon_research_jobs.bind(opportunity_id,job_id,_runtime_revision(if_match))),source='real')

@router.post('/{opportunity_id}/research-jobs/{job_id}/cancel')
async def cancel_research(opportunity_id:str,job_id:str):
    guarded(lambda:amazon_research_jobs.get(opportunity_id,job_id))
    return APIResponse(data={'job':await amazon_research_jobs.cancel(opportunity_id,job_id)},source='real')

@router.get('/{opportunity_id}/research-capabilities')
def research_capabilities(opportunity_id:str):
    if amazon_research_jobs.store.get(opportunity_id) is None:raise HTTPException(404,detail={'code':'OPPORTUNITY_NOT_FOUND'})
    return APIResponse(data=amazon_research_jobs.service.capabilities(),source='real')
