import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from app.api.v1 import supply_chain
from app.integrations import scraper_1688_client
from app.main import app
from app.services.integration_runtime_service import IntegrationRuntime, RuntimeDenied, SCRAPER_1688


@pytest.fixture
async def startup(tmp_path, monkeypatch):
    runtime = IntegrationRuntime(tmp_path / "selection.sqlite3")
    monkeypatch.setattr(supply_chain, "integration_runtime", runtime)
    monkeypatch.setattr(supply_chain, "_scraper_service_lock", asyncio.Lock())
    monkeypatch.setattr(supply_chain, "_scraper_browser_lock", asyncio.Lock())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, runtime


@pytest.mark.parametrize("pinned_release", [False, True])
async def test_local_service_only_boots_once_when_two_requests_arrive_cold(startup, tmp_path, monkeypatch, pinned_release):
    client, runtime = startup
    directory = tmp_path / "1688-scraper"
    directory.mkdir()
    (tmp_path / "product-scout").mkdir()
    configured = directory
    if pinned_release:
        release = tmp_path / "releases" / "current"
        release.mkdir(parents=True)
        configured = release / "1688-scraper"
        configured.symlink_to(directory, target_is_directory=True)
    monkeypatch.setattr(supply_chain, "SCRAPER_DIR", configured)
    port = 8102 if pinned_release else 8002
    monkeypatch.setenv("S1688_CRAWL_DB_PATH", str(tmp_path / "isolated.sqlite3"))
    processes = []
    probing_after_start = asyncio.Event()
    release_health = asyncio.Event()
    second_probe = asyncio.Event()

    class Scraper:
        base_url = f"http://127.0.0.1:{port}"

        async def refresh_availability(self):
            if not processes:
                return False
            if not probing_after_start.is_set():
                probing_after_start.set()
                await release_health.wait()
            elif not release_health.is_set():
                second_probe.set()
                return False
            return True

    class ClosedPort:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def settimeout(self, _timeout):
            return None

        def connect_ex(self, address):
            assert address == ("127.0.0.1", port)
            return 1

    def spawn(arguments, **kwargs):
        assert kwargs["env"]["S1688_CRAWL_DB_PATH"] == str(tmp_path / "isolated.sqlite3")
        assert kwargs["env"]["S1688_PORT"] == arguments[arguments.index("--port") + 1] == str(port)
        assert arguments[1:4] == ["-m", "uvicorn", "app.main:app"]
        assert kwargs["env"]["S1688_CDP_URL"] == "http://127.0.0.1:9222"
        assert kwargs["stdout"].name == str(tmp_path / "product-scout" / "scraper.log")
        processes.append(arguments)
        return SimpleNamespace(pid=42, poll=lambda: None)

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", Scraper())
    monkeypatch.setattr(supply_chain, "socket", SimpleNamespace(socket=lambda *_: ClosedPort(), AF_INET=2, AF_INET6=30, SOCK_STREAM=1))
    monkeypatch.setattr(supply_chain, "subprocess", SimpleNamespace(Popen=spawn, STDOUT=-2))
    monkeypatch.setattr(supply_chain, "_ensure_persistent_cdp_browser", lambda: pytest.fail("HTTP startup must not open Chrome"))

    endpoint = "/api/v1/supply-chain/scraper-service/start"
    first = asyncio.create_task(client.post(endpoint))
    await asyncio.wait_for(probing_after_start.wait(), timeout=5)
    second = asyncio.create_task(client.post(endpoint))
    try:
        await asyncio.wait_for(second_probe.wait(), timeout=5)
    finally:
        release_health.set()
    replies = [(await request).json() for request in (first, second)]
    assert len(processes) == 1
    assert [reply["data"] for reply in replies] == [
        {"service_ready": True, "started": True, "browser_ready": None},
        {"service_ready": True, "started": False, "browser_ready": None},
    ]
    assert all(reply["success"] and reply["error"] is None for reply in replies)
    assert runtime.policy(SCRAPER_1688)["enabled"] is False
    assert runtime.history(SCRAPER_1688, 20) == []


async def test_explicit_service_start_never_probes_non_loopback_url(startup, monkeypatch):
    client, _ = startup

    async def unexpected():
        pytest.fail("Non-loopback configuration must not be contacted")

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", SimpleNamespace(
        base_url="http://example.invalid:8002", refresh_availability=unexpected,
    ))
    result = (await client.post("/api/v1/supply-chain/scraper-service/start")).json()
    assert result["success"] is False and result["error"] == "SCRAPER_SERVICE_UNAVAILABLE"
    assert result["data"] == {"service_ready": False, "started": False, "browser_ready": None}


@pytest.mark.parametrize(("case", "code", "service_ready", "browser_ready", "sequence"), [
    ("main_off", "INTEGRATION_DISABLED", None, None, []),
    ("service_offline", "SCRAPER_SERVICE_UNAVAILABLE", False, None, ["service"]),
    ("scraper_off", "SCRAPER_DISABLED", True, None, ["service", "policy"]),
    ("bad_policy", "SCRAPER_RUNTIME_UNAVAILABLE", True, None, ["service", "policy"]),
    ("cooldown", "AUTH_REQUIRED", True, None, ["service", "policy"]),
    ("paused", "COLLECTION_PAUSED", True, None, ["service", "policy"]),
    ("no_budget", None, True, True, ["service", "policy", "chrome", "attach"]),
    ("missing_chrome", "PERSISTENT_BROWSER_UNAVAILABLE", True, False, ["service", "policy", "chrome"]),
    ("attach_rejected", "AUTH_REQUIRED", True, None, ["service", "policy", "chrome", "attach"]),
    ("attach_failed", "SCRAPER_BROWSER_UNAVAILABLE", True, False, ["service", "policy", "chrome", "attach"]),
    ("ready", None, True, True, ["service", "policy", "chrome", "attach"]),
])
async def test_restart_reports_precise_gate_and_browser_states(startup, monkeypatch, case, code, service_ready, browser_ready, sequence):
    client, runtime = startup
    calls = []
    if case != "main_off":
        runtime.update_policy(SCRAPER_1688, {"enabled": True}, expected_revision=0)

    async def service(_):
        calls.append("service")
        return {"ready": case != "service_offline", "started": False, "message": "Fixture local service state"}

    async def policy(method, path):
        assert (method, path) == ("GET", "/runtime")
        calls.append("policy")
        if case == "bad_policy":
            return {"policy": "invalid"}
        return {
            "policy": {"enabled": case != "scraper_off"},
            "budget": {"remaining": 0 if case == "no_budget" else 10},
            "state": {"blocked_until": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat() if case in {"cooldown", "paused"} else None,
                      "last_error": "COLLECTION_PAUSED" if case == "paused" else "AUTH_REQUIRED"},
        }

    def chrome():
        calls.append("chrome")
        return {"ready": case != "missing_chrome", "started": True, "message": "Fixture Chrome state"}

    async def attach():
        calls.append("attach")
        if case == "attach_rejected":
            raise RuntimeDenied("AUTH_REQUIRED", "Policy changed during Chrome start", 423)
        return {"browser_ready": case in {"ready", "no_budget"}}

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", SimpleNamespace(runtime_request=policy, start_browser=attach))
    monkeypatch.setattr(supply_chain, "_ensure_scraper_service", service)
    monkeypatch.setattr(supply_chain, "_ensure_persistent_cdp_browser", chrome)
    result = (await client.post("/api/v1/supply-chain/scraper-restart")).json()
    assert result["success"] is (code is None) and result["error"] == code
    assert result["data"]["service_ready"] is service_ready
    assert result["data"]["browser_ready"] is browser_ready
    assert result["message"] and calls == sequence
    assert runtime.policy(SCRAPER_1688)["revision"] == (0 if case == "main_off" else 1)


def test_fixed_chrome_starts_with_blank_page_and_existing_profile(tmp_path, monkeypatch):
    chrome = tmp_path / "Chrome"
    chrome.touch()
    profile = tmp_path / "existing-profile"
    profile.mkdir()
    observed = []
    probes = iter((False, True))
    monkeypatch.setattr(supply_chain, "CHROME_BIN", chrome)
    monkeypatch.setattr(supply_chain, "CHROME_PROFILE_DIR", profile)
    monkeypatch.setattr(supply_chain, "_cdp_is_ready", lambda: next(probes))
    monkeypatch.setattr(supply_chain, "subprocess", SimpleNamespace(
        Popen=lambda argv, **_: observed.append(argv), DEVNULL=-3, STDOUT=-2,
    ))
    assert supply_chain._ensure_persistent_cdp_browser()["ready"]
    [argv] = observed
    assert argv[0] == str(chrome) and argv[-1] == "about:blank"
    assert f"--user-data-dir={profile}" in argv and "--remote-debugging-port=9222" in argv


async def test_manual_login_available_during_cooldown_without_attaching(startup, monkeypatch):
    client, runtime = startup
    runtime.update_policy(SCRAPER_1688, {"enabled": True}, expected_revision=0)
    verified_tabs = []

    async def service(_):
        return {"ready": True, "started": False, "message": "HTTP ready"}

    async def policy(method, path):
        assert (method, path) == ("GET", "/runtime")
        return {
            "policy": {"enabled": True}, "budget": {"remaining": 0},
            "state": {"blocked_until": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
        }

    def open_tab(url):
        verified_tabs.append(url)
        return {"ready": True, "started": True}

    monkeypatch.setattr(scraper_1688_client, "scraper_1688", SimpleNamespace(runtime_request=policy))
    monkeypatch.setattr(supply_chain, "_ensure_scraper_service", service)
    monkeypatch.setattr(supply_chain, "_open_1688_login_tab", open_tab)
    result = (await client.post("/api/v1/supply-chain/scraper-open-login")).json()
    assert result["success"] and result["data"]["service_ready"]
    assert result["data"]["browser_ready"] is None
    assert verified_tabs == ["https://login.1688.com/member/signin.htm"]
    [attempt] = runtime.history(SCRAPER_1688, 20)
    assert attempt["operation"] == "browser_login" and attempt["status"] == "succeeded"
