import os
import asyncio
import platform
import re
from datetime import datetime, timezone

import httpx
import pytest

from app.api.v1 import settings as settings_api
from app.api.v1 import sp_api as sp_api_api
from app.integrations.sp_api import SPAPIClient
from app.integrations import sp_api as sp_module
from app.services.integration_runtime_service import IntegrationRuntime, AMAZON_SP


@pytest.mark.asyncio
async def test_sp_credentials_are_saved_0600_and_hot_reloaded(tmp_path, monkeypatch):
    settings_file = tmp_path / "api_keys.json"
    reloaded = []
    monkeypatch.setattr(settings_api, "SETTINGS_FILE", settings_file)
    monkeypatch.setattr(settings_api, "_reload_provider", reloaded.append)

    response = await settings_api.update_key(settings_api.KeyUpdateRequest(
        provider="amazon_sp",
        client_id="client-id",
        client_secret="client-secret",
        refresh_token="refresh-token",
    ))

    assert response.data["configured"] is True
    assert oct(os.stat(settings_file).st_mode & 0o777) == "0o600"
    assert reloaded == ["amazon_sp"]
    saved = settings_api._load_keys()["amazon_sp"]
    assert saved["client_id"] == "client-id"
    assert saved["client_secret"] == "client-secret"
    assert saved["refresh_token"] == "refresh-token"


@pytest.mark.asyncio
async def test_insights_diagnostic_separates_lwa_and_role_verification(monkeypatch):
    class FakeSPAPI:
        def __init__(self):
            self.reloads = 0

        def reload_credentials(self):
            self.reloads += 1

        def get_status(self):
            return {"configured": True}

        async def diagnose_authentication(self):
            return {"valid": True, "authenticated": True}

        async def verify_customer_feedback_access(self, **kwargs):
            return {
                "verified": True,
                "scope": f"ASIN {kwargs['asin']}",
                "checked_at": "2026-07-29T00:00:00+00:00",
            }

    fake = FakeSPAPI()
    monkeypatch.setattr(sp_api_api, "sp_api_client", fake)
    response = await sp_api_api.diagnose_selling_partner_insights(
        sp_api_api.SPAPIRoleDiagnosticRequest(
            marketplace="US",
            asin="B012345678",
        )
    )

    assert response.data["authenticated"] is True
    assert response.data["selling_partner_insights_verified"] is True
    assert response.data["verification"]["scope"] == "ASIN B012345678"
    assert fake.reloads == 0


@pytest.mark.asyncio
async def test_role_verification_uses_one_read_only_feedback_endpoint(monkeypatch):
    client = SPAPIClient()
    calls = []

    async def fake_feedback(path, **kwargs):
        calls.append((path, kwargs))
        return {"topics": []}

    monkeypatch.setattr(client, "_feedback_request", fake_feedback)
    try:
        result = await client.verify_customer_feedback_access(
            marketplace_id="ATVPDKIKX0DER",
            asin="B012345678",
        )
        status = client.get_status()
    finally:
        await client._client.aclose()

    assert result["verified"] is True
    assert len(calls) == 1
    assert calls[0][0].endswith("/items/B012345678/reviews/topics")
    assert calls[0][1]["params"] == {"marketplaceId": "ATVPDKIKX0DER", "sortBy": "MENTIONS"}
    assert calls[0][1]["single_attempt"] is True
    assert status["insights_verified"] is True
    assert status["insights_verification_scope"] == "ASIN B012345678"


@pytest.mark.asyncio
async def test_catalog_official_request_does_not_claim_insights_role(monkeypatch):
    client = SPAPIClient()

    async def fake_official(method, path, **kwargs):
        return {"summaries": []}

    monkeypatch.setattr(client, "_official_request", fake_official)
    try:
        result = await client.get_catalog_item_official("B012345678")
        status = client.get_status()
    finally:
        await client._client.aclose()

    assert result["source"] == "AMAZON_CATALOG_ITEMS_API"
    assert status["insights_verified"] is False


@pytest.mark.asyncio
async def test_sp_api_routes_marketplace_to_region_and_locale(monkeypatch):
    client = SPAPIClient()
    calls = []

    async def fake_official(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"schema": {"required": []}}

    monkeypatch.setattr(client, "_official_request", fake_official)
    try:
        result = await client.get_product_type_definition_official(
            "BOTTLE",
            "A1PA6795UKMFR9",
        )
    finally:
        await client._client.aclose()

    assert calls[0][2]["base_url"] == "https://sellingpartnerapi-eu.amazon.com"
    assert calls[0][2]["params"]["locale"] == "de_DE"
    assert result["locale"] == "de_DE"
    assert SPAPIClient._endpoint_for_marketplace("A1VC38T7YXB528") == (
        "https://sellingpartnerapi-fe.amazon.com"
    )


@pytest.fixture
def lwa_client(tmp_path, monkeypatch):
    # Credentials and all persistence are isolated; never load the user's file.
    credentials = ["synthetic-client", "synthetic-secret", "synthetic-refresh"]
    monkeypatch.setattr(sp_module, "_load_sp_credentials", lambda: tuple(credentials))
    runtime = IntegrationRuntime(tmp_path / "runtime.sqlite3")
    monkeypatch.setattr(sp_module, "integration_runtime", runtime)
    client = SPAPIClient()
    monkeypatch.setattr(sp_module, "sp_api", client)
    monkeypatch.setattr(sp_api_api, "sp_api_client", client)
    return client, runtime, credentials


async def _lwa_transport(client, respond):
    await client._client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    # Python 3.9 locks bind at construction; create on this test's running loop.
    client._feedback_lock = asyncio.Lock()


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,limit,code", [
    (False, 0, "INTEGRATION_DISABLED"),
    (True, 0, "INTEGRATION_BUDGET_EXHAUSTED"),
])
async def test_lwa_policy_denial_is_not_authentication_rejection(lwa_client, enabled, limit, code):
    client, runtime, _ = lwa_client
    calls = []
    await _lwa_transport(client, lambda request: calls.append(request))
    if enabled:
        runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": limit}, expected_revision=0)
    async with client._client:
        response = await settings_api.test_key("amazon_sp")
        role = await sp_api_api.diagnose_selling_partner_insights(
            sp_api_api.SPAPIRoleDiagnosticRequest(asin="B012345678"))
    for result in (response, role):
        assert result.source == "real"
        assert result.data["outcome"] == "blocked"
        assert result.data["stage"] == "local_policy"
        assert result.data["tested"] is False
        assert result.data["cache_hit"] is False
        assert result.data["error"] == code
        assert "未执行" in result.message
    assert calls == []
    assert runtime.history(AMAZON_SP, 10) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("body,expected,outcome", [
    ({"error": "invalid_client", "error_description": "synthetic-secret"}, "LWA_INVALID_CLIENT", "rejected"),
    ({"error": "invalid_grant", "refresh_token": "synthetic-refresh"}, "LWA_INVALID_GRANT", "rejected"),
    ({"error": "synthetic-secret", "error_description": "synthetic-refresh"}, "LWA_HTTP_400", "request_failed"),
    ({"error": {"secret": "synthetic-secret"}}, "LWA_HTTP_400", "request_failed"),
])
async def test_lwa_known_errors_are_allowlisted_without_response_secrets(lwa_client, body, expected, outcome):
    client, runtime, credentials = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 1}, expected_revision=0)
    await _lwa_transport(client, lambda request: httpx.Response(400, json=body))
    async with client._client:
        response = await settings_api.test_key("amazon_sp")
    result = response.data
    assert result["outcome"] == outcome and result["error"] == expected
    assert result["stage"] == "lwa" and result["tested"] is True
    assert result["authenticated"] is False and result["cache_hit"] is False
    assert all(secret not in str(response.model_dump()) for secret in credentials)
    assert "error_description" not in str(response.model_dump())
    assert len(runtime.history(AMAZON_SP, 10)) == 1
    assert client.get_status()["last_error"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("case,error", [
    ("timeout", "TIMEOUT"), ("network", "LWA_NETWORK_ERROR"),
    ("server", "LWA_HTTP_503"), ("invalid_response", "LWA_INVALID_RESPONSE"),
    ("invalid_json", "LWA_INVALID_RESPONSE"),
])
async def test_lwa_transport_and_bad_responses_do_not_claim_invalid_credentials(lwa_client, case, error):
    client, runtime, _ = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 1}, expected_revision=0)
    def respond(request):
        if case == "timeout":
            raise httpx.ReadTimeout("synthetic-secret", request=request)
        if case == "network":
            raise httpx.ConnectError("synthetic-secret", request=request)
        if case == "server":
            return httpx.Response(503, text="synthetic-secret")
        if case == "invalid_json":
            return httpx.Response(200, text="synthetic-secret")
        return httpx.Response(200, json={"access_token": {"secret": "synthetic-secret"}})
    await _lwa_transport(client, respond)
    async with client._client:
        result = await client.diagnose_authentication()
    assert result["outcome"] == "request_failed" and result["error"] == error
    assert result["tested"] is True and result["cache_hit"] is False
    assert "synthetic-secret" not in str(result)
    assert client._access_token is None


@pytest.mark.asyncio
async def test_lwa_real_attempt_cache_and_reload_are_reported_separately(lwa_client):
    client, runtime, credentials = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 2}, expected_revision=0)
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"access_token": "synthetic-token", "expires_in": 3600})
    await _lwa_transport(client, respond)
    async with client._client:
        fresh = await client.diagnose_authentication()
        cached = await client.diagnose_authentication()
        assert fresh["outcome"] == cached["outcome"] == "success"
        assert fresh["tested"] is True and fresh["cache_hit"] is False
        assert cached["tested"] is False and cached["cache_hit"] is True
        assert "未发送" in cached["message"] and len(calls) == 1
        runtime.update_policy(AMAZON_SP, {"enabled": False}, expected_revision=1)
        blocked = await client.diagnose_authentication()
        assert blocked["outcome"] == "blocked" and not blocked["tested"]
        assert len(calls) == 1
        runtime.update_policy(AMAZON_SP, {"enabled": True}, expected_revision=2)
        assert (await client.diagnose_authentication())["cache_hit"] is True
        assert client.get_status()["last_error"] is None
        credentials[-1] = "new-synthetic-refresh"
        client.reload_credentials()
        assert client._access_token is None and client.get_status()["last_error"] is None
        renewed = await client.diagnose_authentication()
        assert renewed["tested"] is True and renewed["cache_hit"] is False
        assert len(calls) == 2


@pytest.mark.asyncio
async def test_lwa_inflight_old_credentials_cannot_cache_or_poison_new_scope(lwa_client):
    client, runtime, credentials = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 1}, expected_revision=0)
    started, release = asyncio.Event(), asyncio.Event()
    async def respond(request):
        started.set()
        await release.wait()
        return httpx.Response(200, json={"access_token": "old-synthetic-token"})
    await _lwa_transport(client, respond)
    async with client._client:
        task = asyncio.create_task(client.diagnose_authentication())
        await started.wait()
        credentials[-1] = "new-synthetic-refresh"
        client.reload_credentials()
        release.set()
        result = await task
    assert result["outcome"] == "request_failed" and result["tested"] is True
    assert client._access_token is None and client.get_status()["last_error"] is None
    assert "old-synthetic-token" not in str(result)


@pytest.mark.asyncio
async def test_new_sp_values_are_trimmed_without_clearing_unfilled_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_api, "SETTINGS_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(settings_api, "_reload_provider", lambda provider: None)
    await settings_api.update_key(settings_api.KeyUpdateRequest(
        provider="amazon_sp", client_id="  synthetic-client \n",
        client_secret=" synthetic-secret ", refresh_token=" synthetic-refresh\t"))
    await settings_api.update_key(settings_api.KeyUpdateRequest(provider="amazon_sp", client_id=" "))
    saved = settings_api._load_keys()["amazon_sp"]
    assert saved["client_id"] == "synthetic-client"
    assert saved["client_secret"] == "synthetic-secret"
    assert saved["refresh_token"] == "synthetic-refresh"


@pytest.mark.asyncio
async def test_official_item_topics_includes_required_sort_parameter(lwa_client, monkeypatch):
    client, _, _ = lwa_client
    calls = []
    async def feedback(path, **kwargs):
        calls.append((path, kwargs))
        return {"topics": []}
    monkeypatch.setattr(client, "_feedback_request", feedback)
    async with client._client:
        await client.get_customer_feedback_official(marketplace_id="ATVPDKIKX0DER", asin="B004RCP534")
    topics = next(kwargs for path, kwargs in calls if path.endswith("/topics"))
    assert topics["params"] == {"marketplaceId": "ATVPDKIKX0DER", "sortBy": "MENTIONS"}


@pytest.mark.asyncio
@pytest.mark.parametrize("status,error,outcome", [
    (400, "SP_API_INVALID_REQUEST", "request_failed"),
    (401, "SP_API_ACCESS_DENIED", "rejected"),
    (403, "SP_API_ACCESS_DENIED", "rejected"),
    (404, "SP_API_OBJECT_UNAVAILABLE", "request_failed"),
    (429, "SP_API_RATE_LIMITED", "request_failed"),
    (503, "SP_API_SERVICE_ERROR", "request_failed"),
])
async def test_role_diagnostic_http_errors_are_safe_and_never_auto_retry(lwa_client, status, error, outcome):
    client, runtime, credentials = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 10}, expected_revision=0)
    calls = []
    safe_id = "10000000-0000-0000-0000-000000000001"
    def respond(request):
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "synthetic-token"})
        assert request.url.params["marketplaceId"] == "ATVPDKIKX0DER"
        assert request.url.params["sortBy"] == "MENTIONS"
        return httpx.Response(status, json={"error_description": "synthetic-secret"},
                              headers={"x-amzn-RequestId": safe_id, "Retry-After": "60"})
    await _lwa_transport(client, respond)
    async with client._client:
        response = await sp_api_api.diagnose_selling_partner_insights(
            sp_api_api.SPAPIRoleDiagnosticRequest(marketplace="US", asin="B004RCP534"))
    assert len(calls) == 2  # One LWA + exactly one business HTTP attempt, even 429.
    data = response.data
    assert data["authenticated"] is True and data["selling_partner_insights_verified"] is False
    assert data["stage"] == "customer_feedback" and data["outcome"] == outcome
    assert data["error"] == error and data["request_id"] == safe_id
    assert all(secret not in str(response.model_dump()) for secret in credentials)
    assert len(runtime.history(AMAZON_SP, 10)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["lwa", "lock", "business"])
async def test_role_total_deadline_cancels_auth_lock_or_business_without_background_work(lwa_client, monkeypatch, phase):
    client, runtime, _ = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 10}, expected_revision=0)
    monkeypatch.setattr(sp_api_api, "ROLE_DIAGNOSTIC_TIMEOUT_SECONDS", 0.05)
    calls, cancelled = [], []
    async def respond(request):
        calls.append(request.method)
        if (phase == "lwa" and request.method == "POST") or (phase == "business" and request.method == "GET"):
            try:
                await asyncio.Future()
            finally:
                cancelled.append(request.method)
        return httpx.Response(200, json={"access_token": "synthetic-token"})
    await _lwa_transport(client, respond)
    if phase == "lock":
        await client._feedback_lock.acquire()
    async with client._client:
        response = await sp_api_api.diagnose_selling_partner_insights(
            sp_api_api.SPAPIRoleDiagnosticRequest(asin="B004RCP534"))
        frozen_calls = list(calls)
        if phase == "lock":
            client._feedback_lock.release()
        await asyncio.sleep(0.02)
        assert calls == frozen_calls
    assert response.data["error"] == "DIAGNOSTIC_TIMEOUT"
    assert response.data["authenticated"] is (phase != "lwa")
    assert response.data["stage"] == ("lwa" if phase == "lwa" else "customer_feedback")
    assert calls == (["POST", "GET"] if phase == "business" else ["POST"])
    assert cancelled == ([] if phase == "lock" else ["POST"] if phase == "lwa" else ["GET"])
    assert not client._feedback_lock.locked()
    history = runtime.history(AMAZON_SP, 10)
    assert all(attempt["status"] != "running" for attempt in history)
    assert any(attempt["status"] == "interrupted" for attempt in history) is (phase != "lock")


@pytest.mark.asyncio
async def test_role_network_failure_preserves_completed_lwa_and_does_not_leak(lwa_client):
    client, runtime, _ = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 2}, expected_revision=0)
    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "synthetic-token"})
        raise httpx.ConnectError("synthetic-secret", request=request)
    await _lwa_transport(client, respond)
    async with client._client:
        response = await sp_api_api.diagnose_selling_partner_insights(
            sp_api_api.SPAPIRoleDiagnosticRequest(asin="B004RCP534"))
    assert response.data["authenticated"] is True
    assert response.data["error"] == "SP_API_NETWORK_ERROR"
    assert "synthetic-secret" not in str(response.model_dump())


def test_role_failure_does_not_echo_arbitrary_request_id():
    request = httpx.Request("GET", "https://synthetic.invalid")
    response = httpx.Response(403, request=request, headers={"x-amzn-RequestId": "synthetic-secret"})
    result = sp_api_api._feedback_failure(httpx.HTTPStatusError("synthetic-secret", request=request, response=response))
    assert result["request_id"] is None and "synthetic-secret" not in str(result)


@pytest.mark.asyncio
async def test_sp_business_headers_identify_application_and_use_utc_date(lwa_client):
    client, runtime, credentials = lwa_client
    runtime.update_policy(AMAZON_SP, {"enabled": True, "daily_limit": 3}, expected_revision=0)
    calls = []
    def respond(request):
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "synthetic-token"})
        calls.append(request)
        return httpx.Response(200, json={"topics": []})
    await _lwa_transport(client, respond)
    before = datetime.now(timezone.utc).replace(microsecond=0)
    async with client._client:
        await client._request("GET", "/customerFeedback/2024-06-01/items/B004RCP534/reviews/topics",
                              params={"marketplaceId": "ATVPDKIKX0DER", "sortBy": "MENTIONS"})
        await client._request("GET", "/catalog/2022-04-01/items/B004RCP534",
                              params={"marketplaceIds": "ATVPDKIKX0DER"},
                              headers={"user-agent": "CallerApp/1 (Language=Python)",
                                       "X-Amz-Date": "20261109T000000Z", "Accept": "application/json"})
    headers = calls[0].headers
    assert headers["user-agent"] == f"ProductScout/{sp_module.settings.APP_VERSION} (Language=Python/{platform.python_version()})"
    assert re.fullmatch(r"\d{8}T\d{6}Z", headers["x-amz-date"])
    observed = datetime.strptime(headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    assert before <= observed <= datetime.now(timezone.utc)
    assert headers["x-amz-access-token"] == "synthetic-token"
    assert headers["content-type"] == "application/json"
    assert all(secret not in headers["user-agent"] for secret in credentials)
    assert calls[1].headers.get_list("user-agent") == ["CallerApp/1 (Language=Python)"]
    assert calls[1].headers.get_list("x-amz-date") == ["20261109T000000Z"]
    assert calls[1].headers["accept"] == "application/json"
