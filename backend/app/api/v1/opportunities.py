"""Opportunity workspace; network research and candidate conversion are separate routes."""
from typing import Annotated, Optional
import re
from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.routing import APIRoute
from app.core.selection_db import RevisionConflict, SelectionDatabaseError
from app.schemas.common import APIResponse
from app.schemas.opportunity import (
    OpportunityCreate, OpportunityUpdate, ReferenceCreate, ReferenceUpdate, ConceptCreate,
    SourcingMatchCreate, SourcingMatchUpdate, OpportunityQuoteCreate, OpportunityDemandCreate,
)
from app.services.market_opportunity_service import market_opportunity_store, OpportunityError


class OpportunityRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def handle(request):
            try:
                return await handler(request)
            except OpportunityError as exc:
                raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc), **exc.details}) from exc
            except RevisionConflict as exc:
                raise HTTPException(status_code=409, detail={"code": "REVISION_CONFLICT", "message": "资料已更新，请读取最新版本后核对",
                    "expected_revision": exc.expected_revision, "current_revision": exc.current_revision}) from exc
            except SelectionDatabaseError as exc:
                raise HTTPException(status_code=503, detail={"code": "OPPORTUNITY_STORAGE_UNAVAILABLE", "message": "机会资料暂时不可用"}) from exc
        return handle


router = APIRouter(route_class=OpportunityRoute)
IfMatch = Annotated[Optional[list[str]], Header(alias="If-Match")]


def _revision(values):
    if values is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "读取资料版本后再保存"})
    value = values[0].strip() if len(values) == 1 else ""
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if not re.fullmatch(r"[0-9]{1,19}", value):
        raise HTTPException(status_code=422, detail={"code": "INVALID_REVISION"})
    return int(value)


def _body(payload):
    return payload.model_dump(mode="json", exclude={"request_id"})


@router.get("")
async def list_opportunities(status: Optional[str] = Query(default=None, pattern="^(active|watch|archived)$")):
    return APIResponse(data={"opportunities": market_opportunity_store.list_opportunities(status=status)}, source="real")


@router.post("")
async def create_opportunity(payload: OpportunityCreate):
    return APIResponse(data=market_opportunity_store.create(_body(payload), request_id=payload.request_id), source="manual")


@router.get("/{opportunity_id}")
async def get_opportunity(opportunity_id: str):
    value = market_opportunity_store.get(opportunity_id)
    if value is None: raise HTTPException(status_code=404, detail={"code": "OPPORTUNITY_NOT_FOUND"})
    return APIResponse(data={"opportunity": value}, source="real")


@router.patch("/{opportunity_id}")
async def update_opportunity(opportunity_id: str, payload: OpportunityUpdate, if_match: IfMatch = None):
    result = market_opportunity_store.update(opportunity_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=_revision(if_match))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/references")
async def add_reference(opportunity_id: str, payload: ReferenceCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_reference(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.patch("/{opportunity_id}/references/{reference_id}")
async def update_reference(opportunity_id: str, reference_id: str, payload: ReferenceUpdate, if_match: IfMatch = None):
    result = market_opportunity_store.update_reference(opportunity_id, reference_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=_revision(if_match))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/concepts")
async def add_concept(opportunity_id: str, payload: ConceptCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_concept(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/concepts/{concept_id}/versions")
async def add_concept_version(opportunity_id: str, concept_id: str, payload: ConceptCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_concept(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id, concept_id=concept_id)
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/sourcing-matches")
async def add_sourcing_match(opportunity_id: str, payload: SourcingMatchCreate, if_match: IfMatch = None):
    revision, data = _revision(if_match), _body(payload)
    replay = market_opportunity_store.request_replay(opportunity_id, "sourcing_match", payload.request_id, data)
    if replay is not None:
        return APIResponse(data=replay, source="manual")
    opportunity = market_opportunity_store.get(opportunity_id)
    if opportunity is None:
        raise OpportunityError("OPPORTUNITY_NOT_FOUND", "机会不存在", 404)
    if opportunity["revision"] != revision:
        raise RevisionConflict(revision, opportunity["revision"])
    from app.api.v1.candidates import _resolve_candidate_source, OfferUrlSource, CaptureOfferSource
    model = OfferUrlSource if payload.source.kind == "OFFER_URL" else CaptureOfferSource
    verified = await _resolve_candidate_source(model(**payload.source.model_dump()))
    result = market_opportunity_store.add_sourcing_match(opportunity_id, data, expected_revision=revision,
                                                        request_id=payload.request_id, verified_source=verified)
    return APIResponse(data=result, source="manual")


@router.patch("/{opportunity_id}/sourcing-matches/{match_id}")
async def update_sourcing_match(opportunity_id: str, match_id: str, payload: SourcingMatchUpdate, if_match: IfMatch = None):
    result = market_opportunity_store.update_sourcing_match(opportunity_id, match_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=_revision(if_match))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/sourcing-matches/{match_id}/quotes")
async def add_quote(opportunity_id: str, match_id: str, payload: OpportunityQuoteCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_quote(opportunity_id, match_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/demand-evidence")
async def add_demand_evidence(opportunity_id: str, payload: OpportunityDemandCreate, if_match: IfMatch = None):
    result = market_opportunity_store.add_demand_evidence(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id)
    return APIResponse(data=result, source="manual")
