from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.services.amazon_report_permissions import check_permission, describe_error
from app.services.integration_runtime_service import RuntimeDenied

RID = "12345678-1234-1234-1234-123456789abc"
SECRET = "PRIVATE-do-not-display"


@pytest.fixture(autouse=True)
def isolate_policy(monkeypatch):
    monkeypatch.delenv("PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS", raising=False)


def failure(status, *, auth=False, rid=RID, body=None):
    url = "https://api.amazon.com/auth/o2/token" if auth else "https://sellingpartnerapi-na.amazon.com/reports"
    req = httpx.Request("POST" if auth else "GET", url, params={"signature": SECRET})
    resp = httpx.Response(status, request=req, headers={"x-amzn-RequestId": rid},
                          json=body if body is not None else {"errors": [{"code": "Unauthorized", "message": SECRET}]})
    return httpx.HTTPStatusError(SECRET, request=req, response=resp)


@pytest.mark.parametrize("items", [[], [{"reportId": SECRET, "reportDocumentId": SECRET}]])
async def test_only_lists_one_us_search_terms_page(items):
    class Result(dict):
        response_metadata = {"request_id": RID}
    client = SimpleNamespace(_official_request=AsyncMock(return_value=Result(reports=items)))
    result = await check_permission(client)
    client._official_request.assert_awaited_once_with(
        "GET", "/reports/2021-06-30/reports", single_attempt=True,
        params={"reportTypes": "GET_BRAND_ANALYTICS_SEARCH_TERMS_REPORT", "marketplaceIds": "ATVPDKIKX0DER", "pageSize": 1},
        _business_operation="search_terms_report_list", _marketplace_id="ATVPDKIKX0DER",
    )
    assert result["status"] == "ok" and "未验证创建" in result["message"]
    assert result["request_id"] == RID and SECRET not in str(result)
    assert datetime.fromisoformat(result["checked_at"]).tzinfo


@pytest.mark.parametrize("stage", ["create", "list", "status", "document"])
def test_reports_403_only_exposes_allowed_fields(stage):
    detail = describe_error(failure(403), stage)
    assert detail["failed_stage"] == stage and detail["request_id"] == RID
    assert detail["error_code"] == "Unauthorized" and "HTTP 403" in detail["error"]
    assert "品牌分析" in detail["error"] and SECRET not in str(detail)


def test_signed_url_and_auth_failures_are_distinct():
    download = describe_error(failure(403), "download")
    assert "过期" in download["error"] and "品牌分析" not in download["error"]
    assert download["error_code"] == "HTTP_403" and SECRET not in str(download)
    auth = describe_error(failure(400, auth=True, body={"error": "invalid_grant", "error_description": SECRET}), "create")
    assert auth["failed_stage"] == "lwa" and auth["error_code"] == "invalid_grant"
    assert "LWA" in auth["error"] and SECRET not in str(auth)


@pytest.mark.parametrize("body", [{"errors": [{"code": SECRET}]}, {"errors": [{"code": [SECRET]}]}, [SECRET], {}])
def test_unknown_codes_and_arbitrary_ids_omitted(body):
    detail = describe_error(failure(403, rid=SECRET, body=body), "create")
    assert detail["request_id"] is None and detail["error_code"] == "HTTP_403"
    assert SECRET not in str(detail)


@pytest.mark.parametrize("error,status", [
    (failure(401), "denied"), (failure(403), "denied"), (failure(403, auth=True), "error"),
    (failure(429), "error"), (failure(503), "error"), (httpx.ReadTimeout(SECRET), "error"),
    (RuntimeDenied("INTEGRATION_DISABLED", SECRET, 403), "error"), (RuntimeError(SECRET), "error"),
])
async def test_probe_never_retries_or_leaks(error, status):
    client = SimpleNamespace(_official_request=AsyncMock(side_effect=error))
    result = await check_permission(client)
    client._official_request.assert_awaited_once()
    assert result["status"] == status and SECRET not in str(result)


async def test_invalid_response_and_local_guards(monkeypatch):
    client = SimpleNamespace(_official_request=AsyncMock(return_value={"unexpected": SECRET}))
    assert (await check_permission(client))["status"] == "error"
    client.is_configured = False
    assert (await check_permission(client))["status"] == "error"
    client.is_configured = True
    monkeypatch.setenv("PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS", "1")
    assert (await check_permission(client))["status"] == "error"
    client._official_request.assert_awaited_once()
