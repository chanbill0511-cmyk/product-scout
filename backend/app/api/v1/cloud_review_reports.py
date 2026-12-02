"""Local import and owner-accessible cloud review report jobs."""

import csv
import json
from typing import Annotated, Optional
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.auth import require_owner
from app.schemas.common import APIResponse
from app.schemas.opportunity import ASIN
from app.services.cloud_review_reports import ReviewReportError, cloud_review_reports
from app.services.market_opportunity_service import market_opportunity_store
from app.services.review_cloud_analysis import deepseek_config, external_calls_disabled
from app.services.review_report_samples import MAX_FILE_BYTES, parse_samples, redact

router = APIRouter(prefix="/research-reports")
ReportId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
OpportunityId = Annotated[str, Field(max_length=100)]


class SubmitReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preview_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_model: str = Field(min_length=1, max_length=128)
    confirmed: bool = Field(strict=True)


class RetryReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_model: str = Field(min_length=1, max_length=128)
    confirmed: bool = Field(strict=True)


def _config(req):
    if not req.confirmed:
        raise HTTPException(422, detail={"code": "CLOUD_ANALYSIS_CONFIRMATION_REQUIRED"})
    if external_calls_disabled():
        raise HTTPException(503, detail={"code": "CLOUD_ANALYSIS_DISABLED"})
    config = deepseek_config()
    if not config.api_key:
        raise HTTPException(503, detail={"code": "DEEPSEEK_NOT_CONFIGURED"})
    if req.expected_model != config.model:
        raise HTTPException(409, detail={"code": "CLOUD_MODEL_CHANGED"})
    return config


def _subject(asin, opportunity_id):
    asin = asin.upper()
    scope = None
    if opportunity_id:
        opportunity = market_opportunity_store.get(opportunity_id)
        if not opportunity:
            raise HTTPException(404, detail={"code": "OPPORTUNITY_NOT_FOUND"})
        current = opportunity["research_scope"]
        if current["marketplace"] != "US" or not any(
                ref["asin"] == asin and ref.get("scope") == current and ref.get("role") != "excluded"
                for ref in opportunity["references"]):
            raise HTTPException(409, detail={"code": "REVIEW_SUBJECT_CHANGED"})
        scope = current["scope_version"]
    return {"asin": asin, "marketplace": "US", "opportunity_id": opportunity_id or None, "scope_version": scope}


def _call(fn, *args):
    try:
        return fn(*args)
    except ReviewReportError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from exc


@router.post("/preview")
def preview(asin: Annotated[ASIN, Form()], owner=Depends(require_owner),
            opportunity_id: Annotated[str, Form(max_length=100)] = "",
            question: Annotated[str, Form(max_length=200)] = "",
            pasted: Annotated[str, Form()] = "", mapping: Annotated[str, Form(max_length=4000)] = "{}",
            file: Annotated[Optional[UploadFile], File()] = None):
    subject = _subject(asin, opportunity_id)
    try:
        columns = json.loads(mapping)
        if not isinstance(columns, dict) or any(not isinstance(value, str) for value in columns.values()):
            raise ValueError("REVIEW_COLUMN_MAPPING")
        imported = parse_samples(file.filename or "" if file else "",
                                 file.file.read(MAX_FILE_BYTES + 1) if file else b"", pasted, columns)
    except (ValueError, BadZipFile, csv.Error, InvalidFileException, KeyError, OSError) as exc:
        code = str(exc)
        raise HTTPException(422, detail={"code": code if code.startswith("REVIEW_") else "REVIEW_INVALID_FILE"}) from exc
    return APIResponse(data=cloud_review_reports.preview(str(owner.id), subject, imported, redact(question)), source="manual")


@router.post("/jobs", status_code=202)
async def submit(req: SubmitReport, owner=Depends(require_owner)):
    config = _config(req)
    identity = str(owner.id)
    subject = _call(cloud_review_reports.preview_subject, identity, req.preview_id)
    current = _subject(subject["asin"], subject["opportunity_id"])
    return APIResponse(data=_call(cloud_review_reports.submit, identity, req.preview_id, config, current), source="derived")


@router.get("/jobs")
def list_jobs(asin: Annotated[ASIN, Query()], opportunity_id: Annotated[OpportunityId, Query()] = "", owner=Depends(require_owner)):
    return APIResponse(data=cloud_review_reports.list(str(owner.id), _subject(asin, opportunity_id)), source="derived")


@router.get("/jobs/{job_id}")
def read_job(job_id: ReportId, owner=Depends(require_owner)):
    return APIResponse(data=_call(cloud_review_reports.get, str(owner.id), job_id), source="derived")


@router.post("/jobs/{job_id}/retry", status_code=202)
async def retry(job_id: ReportId, req: RetryReport, owner=Depends(require_owner)):
    config = _config(req)
    identity = str(owner.id)
    subject = _call(cloud_review_reports.get, identity, job_id)["subject"]
    current = _subject(subject["asin"], subject["opportunity_id"])
    return APIResponse(data=_call(cloud_review_reports.retry, identity, job_id, config, current), source="derived")


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: ReportId, owner=Depends(require_owner)):
    return APIResponse(data=_call(cloud_review_reports.cancel, str(owner.id), job_id), source="derived")


@router.get("/{report_id}")
def read_report(report_id: ReportId, owner=Depends(require_owner)):
    return APIResponse(data=_call(cloud_review_reports.report, str(owner.id), report_id), source="derived")


@router.get("/{report_id}/markdown")
def download_markdown(report_id: ReportId, owner=Depends(require_owner)):
    from app.services.review_report_markdown import render_markdown
    report = _call(cloud_review_reports.report, str(owner.id), report_id)
    return PlainTextResponse(render_markdown(report), media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="ProductScout-review-{report["subject"]["asin"]}-{report_id[:8]}.md"',
                                      "Cache-Control": "no-store"})
