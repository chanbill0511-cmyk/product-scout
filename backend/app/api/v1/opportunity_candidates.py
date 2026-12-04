from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import Field
from app.schemas.opportunity import RequestIdentity
from app.schemas.common import APIResponse
from app.api.v1.opportunities import OpportunityRoute, IfMatch, _revision
from app.services.candidate_project_service import CandidateSourceConflict
from app.services.opportunity_candidate_service import opportunity_candidate_store


class OpportunityCandidateCreate(RequestIdentity):
    concept_version_id: str = Field(min_length=1, max_length=200)
    match_id: Optional[str] = Field(default=None, min_length=1, max_length=200)
    quote_id: Optional[str] = Field(default=None, min_length=1, max_length=200)
    primary_reference_id: Optional[str] = Field(default=None, min_length=1, max_length=200)
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)


class OpportunityCandidateReusePreview(OpportunityCandidateCreate):
    candidate_id: str = Field(min_length=1, max_length=200)
    request_id: Optional[str] = None
    candidate_revision: Optional[int] = Field(default=None, ge=1, strict=True)


class OpportunityCandidateReuse(OpportunityCandidateCreate):
    candidate_id: str = Field(min_length=1, max_length=200)
    candidate_revision: int = Field(ge=1, strict=True)
    preview_token: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")


router = APIRouter(route_class=OpportunityRoute)


@router.get("/{opportunity_id}/candidates/{candidate_id}/research-refs")
async def candidate_opportunity_research_refs(opportunity_id: str, candidate_id: str):
    return APIResponse(data=opportunity_candidate_store.research_refs(opportunity_id, candidate_id), source="real")


@router.post("/{opportunity_id}/candidates")
async def convert_opportunity_candidate(opportunity_id: str, payload: OpportunityCandidateCreate, if_match: IfMatch = None):
    try:
        result = opportunity_candidate_store.convert(opportunity_id, payload.model_dump(exclude={"request_id"}),
            request_id=payload.request_id, expected_revision=_revision(if_match))
    except CandidateSourceConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "CANDIDATE_SOURCE_CONFLICT",
            "message": "相同商品、规格与销售单位已有候选", "project_id": exc.project_id}) from exc
    return APIResponse(data=result, source="real")


@router.post("/{opportunity_id}/candidates/reuse-preview")
async def preview_opportunity_candidate_reuse(opportunity_id: str, payload: OpportunityCandidateReusePreview, if_match: IfMatch = None):
    result = opportunity_candidate_store.reuse_preview(opportunity_id, payload.model_dump(mode="json"), expected_revision=_revision(if_match))
    return APIResponse(data={key: value for key, value in result.items() if not key.startswith("_")}, source="real")


@router.post("/{opportunity_id}/candidates/reuse")
async def reuse_opportunity_candidate(opportunity_id: str, payload: OpportunityCandidateReuse, if_match: IfMatch = None):
    result = opportunity_candidate_store.reuse(opportunity_id, payload.model_dump(mode="json", exclude={"request_id"}),
        request_id=payload.request_id, expected_revision=_revision(if_match))
    return APIResponse(data=result, source="real")
