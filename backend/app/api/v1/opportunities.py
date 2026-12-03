"""Opportunity workspace; network research and candidate conversion are separate routes."""
from typing import Annotated, Literal, Optional
import re
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.routing import APIRoute
from pydantic import Field
from app.core.selection_db import RevisionConflict, SelectionDatabaseError
from app.schemas.common import APIResponse
from app.schemas.opportunity import (
    ASIN, DiscoveryId, CatalogSelectionBinding, OpportunityCreate, OpportunityModel, OpportunityUpdate, ReferenceCreate, ReferenceUpdate, ConceptCreate, DiscoverCatalog, CoverBatch,
    SourcingMatchCreate, SourcingMatchUpdate, OpportunityQuoteCreate, OpportunityDemandCreate,
)
from app.services.market_opportunity_service import market_opportunity_store, OpportunityError
from app.services.opportunity_discovery import opportunity_discovery, preview_price, preview_prices
from app.services.catalog_market_metrics import catalog_market_metrics
from app.services.market_import_service import market_import_store
from app.services.integration_runtime_service import RuntimeDenied
from app.services.opportunity_profit_screen import ProfitScreenWrite
from app.services.opportunity_demand_series import DemandSeriesWrite
from app.services.amazon_research_jobs import ResearchJobError
from app.services.opportunity_discovery_jobs import opportunity_discovery_jobs
from app.services.opportunity_pool_service import read_pool
from app.api.v1.auth import require_owner
from app.models.user import User
from app.schemas.opportunity import RequestIdentity


class OpportunityRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def handle(request):
            try:
                return await handler(request)
            except RuntimeDenied as exc:
                raise HTTPException(exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
            except ResearchJobError as exc:
                raise HTTPException(exc.status_code, detail={"code": exc.code}) from exc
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


class DiscoveryJobCreate(DiscoverCatalog, RequestIdentity):
    expand_from: Optional[DiscoveryId] = None


@router.post("/discover/jobs", status_code=202)
async def submit_catalog_job(payload: DiscoveryJobCreate, owner: User = Depends(require_owner)):
    return APIResponse(data=opportunity_discovery_jobs.submit_discovery(str(owner.id), payload.keyword,
        payload.asins, payload.request_id, expand_from=payload.expand_from), source="real")


@router.get("/discover/jobs/{job_id}")
async def get_catalog_job(job_id: str, owner: User = Depends(require_owner)):
    return APIResponse(data=opportunity_discovery_jobs.get(str(owner.id), job_id), source="real")


@router.post("/discover/jobs/{job_id}/asins/{asin}/price")
async def get_catalog_preview_price(job_id: DiscoveryId, asin: ASIN, owner: User = Depends(require_owner)):
    return APIResponse(data=await preview_price(opportunity_discovery_jobs, str(owner.id), job_id, asin.upper()), source="real")


class PreviewPricesCreate(OpportunityModel):
    asins: list[ASIN] = Field(min_length=2, max_length=4)


@router.post("/discover/jobs/{job_id}/preview-prices")
async def get_catalog_preview_prices(job_id: DiscoveryId, payload: PreviewPricesCreate, owner: User = Depends(require_owner)):
    asins = list(dict.fromkeys(asin.upper() for asin in payload.asins))
    if len(asins) < 2:
        raise ResearchJobError("POOL_RESEARCH_SAMPLE_LIMIT", 422)
    return APIResponse(data=await preview_prices(opportunity_discovery_jobs, str(owner.id), job_id, asins), source="real")


@router.post("/discover/jobs/{job_id}/asins/{asin}/market-metrics")
async def get_catalog_market_metrics(job_id: DiscoveryId, asin: ASIN, owner: User = Depends(require_owner)):
    _, row = opportunity_discovery_jobs.catalog_reference(str(owner.id), job_id, asin.upper())
    data = await catalog_market_metrics.lookup(row)
    opportunity_discovery_jobs.catalog_reference(str(owner.id), job_id, asin.upper())
    return APIResponse(data=data, source="real")


@router.get("/discover/jobs/{job_id}/pool")
async def get_opportunity_pool(
    job_id: str, owner: User = Depends(require_owner),
    pricing_job_id: Optional[str] = Query(default=None, max_length=100),
    pricing_jobs: list[DiscoveryId] = Query(default=[], max_length=6),
    feedback_job: Optional[DiscoveryId] = None,
    fees_job: Optional[DiscoveryId] = None,
    restrictions_job: Optional[DiscoveryId] = None,
    opportunity_id: Optional[str] = Query(default=None, max_length=100),
):
    return APIResponse(data=read_pool(
        str(owner.id), job_id, pricing_job_id=pricing_job_id, pricing_job_ids=pricing_jobs,
        opportunity_id=opportunity_id, evidence_jobs={
            "reference_enrichment": feedback_job, "fees": fees_job, "restrictions": restrictions_job,
        },
    ), source="real")


class PoolPricingCreate(RequestIdentity):
    asins: list[ASIN] = Field(min_length=1, max_length=20)


@router.post("/discover/jobs/{job_id}/pricing", status_code=202)
async def submit_pool_pricing(job_id: str, payload: PoolPricingCreate, owner: User = Depends(require_owner)):
    return APIResponse(data=opportunity_discovery_jobs.submit_pricing(str(owner.id), job_id,
        payload.asins, payload.request_id), source="real")


class PoolResearchCreate(RequestIdentity):
    operation: Literal["reference_enrichment", "fees", "restrictions"]
    asins: list[ASIN] = Field(min_length=1, max_length=3)
    selling_price: Optional[float] = Field(default=None, gt=0, le=1e7)
    shipping_price: Optional[float] = Field(default=None, ge=0, le=1e7)
    fulfillment: Optional[Literal["FBA", "FBM"]] = None
    include_review_impact: bool = False


@router.post("/discover/jobs/{job_id}/evidence", status_code=202)
async def submit_pool_evidence(job_id: str, payload: PoolResearchCreate, owner: User = Depends(require_owner)):
    fees = None
    if payload.operation == "fees":
        if payload.selling_price is None or payload.shipping_price is None or payload.fulfillment is None:
            raise ResearchJobError("POOL_FEE_SCENARIO_REQUIRED", 422)
        fees = {"selling_price": payload.selling_price, "shipping_price": payload.shipping_price,
                "fulfillment": payload.fulfillment}
    return APIResponse(data=opportunity_discovery_jobs.submit_pool_research(
        str(owner.id), job_id, payload.operation, payload.asins, payload.request_id, fee_inputs=fees,
        include_review_impact=payload.include_review_impact,
    ), source="real")


@router.post("/discover/jobs/{job_id}/cancel")
async def cancel_catalog_job(job_id: str, owner: User = Depends(require_owner)):
    return APIResponse(data=await opportunity_discovery_jobs.cancel(str(owner.id), job_id), source="real")


@router.get("")
async def list_opportunities(status: Optional[str] = Query(default=None, pattern="^(active|watch|archived)$")):
    return APIResponse(data={"opportunities": market_opportunity_store.list_opportunities(status=status)}, source="real")


@router.post("")
async def create_opportunity(payload: OpportunityCreate, owner: User = Depends(require_owner)):
    return APIResponse(data=market_opportunity_store.create(
        _body(payload), request_id=payload.request_id, catalog_owner=str(owner.id)), source="manual")


@router.post("/discover")
async def discover_catalog(payload: DiscoverCatalog):
    return APIResponse(data=await opportunity_discovery.discover(payload.keyword, payload.asins), source="real")


@router.get("/discover/reports")
async def discover_reports(keyword: str = Query(min_length=1, max_length=200)):
    return APIResponse(data={"reports": market_import_store.list("US", keyword)}, source="real")


@router.post("/covers/backfill")
async def backfill_covers(payload: CoverBatch):
    return APIResponse(data={"results": await opportunity_discovery.fill_covers(payload.opportunities)}, source="real")


@router.get("/{opportunity_id}")
async def get_opportunity(opportunity_id: str):
    value = market_opportunity_store.get(opportunity_id)
    if value is None: raise HTTPException(status_code=404, detail={"code": "OPPORTUNITY_NOT_FOUND"})
    return APIResponse(data={"opportunity": value}, source="real")


@router.post("/{opportunity_id}/profit-screen")
async def profit_screen(opportunity_id: str, payload: ProfitScreenWrite, if_match: IfMatch = None):
    return APIResponse(data=market_opportunity_store.save_profit_screen(
        opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id), source="derived")


@router.patch("/{opportunity_id}")
async def update_opportunity(opportunity_id: str, payload: OpportunityUpdate, if_match: IfMatch = None):
    result = market_opportunity_store.update(opportunity_id, payload.model_dump(mode="json", exclude_unset=True), expected_revision=_revision(if_match))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/catalog-selection")
async def bind_catalog_selection(
    opportunity_id: str, payload: CatalogSelectionBinding, if_match: IfMatch = None,
    owner: User = Depends(require_owner),
):
    result = market_opportunity_store.bind_catalog_selection(
        opportunity_id, _body(payload), owner=str(owner.id), expected_revision=_revision(if_match),
        request_id=payload.request_id,
    )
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
async def add_concept(opportunity_id: str, payload: ConceptCreate, if_match: IfMatch = None, owner: User = Depends(require_owner)):
    result = market_opportunity_store.add_concept(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id, owner_id=str(owner.id))
    return APIResponse(data=result, source="manual")


@router.post("/{opportunity_id}/concepts/{concept_id}/versions")
async def add_concept_version(opportunity_id: str, concept_id: str, payload: ConceptCreate, if_match: IfMatch = None, owner: User = Depends(require_owner)):
    result = market_opportunity_store.add_concept(opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id, concept_id=concept_id, owner_id=str(owner.id))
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


@router.post("/{opportunity_id}/demand-series")
async def bind_demand_series(opportunity_id: str, payload: DemandSeriesWrite, if_match: IfMatch = None):
    return APIResponse(data=market_opportunity_store.bind_demand_series(
        opportunity_id, _body(payload), expected_revision=_revision(if_match), request_id=payload.request_id), source="manual")
