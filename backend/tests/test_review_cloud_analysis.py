import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import review_analyzer
from app.integrations.ai_provider import ModelConfig
from app.services import review_cloud_analysis as cloud


def test_cloud_analysis_requires_confirmation_and_only_sends_user_selected_presets(monkeypatch):
    prompts = []

    class FakeDeepSeek:
        def __init__(self, config):
            assert config.model == "test-model" and config.max_tokens == 1600

        async def chat(self, messages, system_prompt, *, json_output):
            assert json_output
            prompts.append((json.loads(messages[0]["content"]), system_prompt))
            return json.dumps({"items": [{
                "dimension": "dispensing", "hypothesis": "低余量时容易出液中断",
                "test_method": "分别在装满和低余量时连续试用，记录卡顿和滴漏",
                "pass_signal": "两种工况下均能平稳操作且无可见漏液",
            }]})

    monkeypatch.setattr(cloud, "deepseek_config", lambda: ModelConfig("test-model", api_key="fixture-key"))
    monkeypatch.setattr(cloud, "external_calls_disabled", lambda: False)
    monkeypatch.setattr(cloud, "DeepSeekProvider", FakeDeepSeek)
    app = FastAPI()
    app.include_router(review_analyzer.router)
    app.dependency_overrides[review_analyzer.require_owner] = lambda: object()
    client = TestClient(app)
    endpoint = "/official/cloud-analysis"

    info = client.get(endpoint).json()["data"]
    assert info["model"] == "test-model" and info["configured"] is True and "api_key" not in info
    assert not prompts
    request = {"scenario": "dispenser", "dimensions": ["dispensing"], "expected_model": "test-model", "confirmed": False}
    assert client.post(endpoint, json=request).status_code == 422
    assert client.post(endpoint, json={**request, "confirmed": True, "asin": "B0FYLYCM5X"}).status_code == 422
    assert client.post(endpoint, json={**request, "confirmed": True, "expected_model": "stale"}).status_code == 409
    assert not prompts

    response = client.post(endpoint, json={**request, "confirmed": True})
    assert response.status_code == 200
    assert response.json()["data"]["items"][0]["label"] == "出液与防漏"
    assert len(prompts) == 1 and prompts[0][0] == {
        "scenario": "带出液机构的用品", "dimensions": [{"id": "dispensing", "label": "出液与防漏"}],
    }
    assert "B0FYLYCM5X" not in prompts[0][1]
    monkeypatch.setattr(cloud, "external_calls_disabled", lambda: True)
    assert client.post(endpoint, json={**request, "confirmed": True}).status_code == 503
    assert len(prompts) == 1


def test_manual_samples_preview_and_confirm_before_cloud(monkeypatch):
    calls = []

    class Provider:
        def __init__(self, config):
            self.model = config.model

        async def chat(self, messages, system, *, json_output):
            calls.append(json.loads(messages[0]["content"]))
            return json.dumps({"findings": [{"dimension": "decision", "finding": "核验样品尺寸",
                                            "support": ["R1"], "counter": []}]})

    monkeypatch.setattr(cloud, "DeepSeekProvider", Provider)
    monkeypatch.setattr(cloud, "deepseek_config", lambda: ModelConfig("test", api_key="fixture"))
    monkeypatch.setattr(cloud, "external_calls_disabled", lambda: False)
    app = FastAPI()
    app.include_router(review_analyzer.router)
    app.dependency_overrides[review_analyzer.require_owner] = lambda: object()
    client = TestClient(app)
    sample = "Fits my shelf. a@example.com B012345678"
    request = {"samples": [sample, sample], "question": ""}
    preview = client.post("/samples/preview", json=request).json()["data"]
    assert preview["samples"] == [{"id": "R1", "text": "Fits my shelf. [已隐藏] [已隐藏]"}]
    data = dict(request, preview_id=preview["preview_id"], confirmed=True, expected_model="test")
    path = "/samples/cloud-analysis"
    assert client.post(path, json=dict(data, confirmed=False)).status_code == 422
    assert client.post(path, json=dict(data, samples=["Different sample"])).status_code == 409
    assert client.post(path, json=dict(data, expected_model="changed")).status_code == 409
    assert client.post(path, json=dict(data, opportunity_id="no lookup")).status_code == 422
    assert client.post("/samples/preview", json={"samples": ["a@example.com"]}).status_code == 422
    assert not calls
    report = client.post(path, json=data).json()["data"]
    assert calls == [{"samples": preview["samples"], "question": ""}]
    assert report["sample_count"] == 1 and len(report["dimensions"]) == 5
    assert report["dimensions"][-1]["findings"][0]["support"] == ["R1"]
    monkeypatch.setattr(Provider, "chat", invalid_sample_citation)
    assert client.post(path, json=data).status_code == 502


async def invalid_sample_citation(*args, **kwargs):
    return json.dumps({"findings": [{"dimension": "experience", "finding": "未引用样本", "support": ["R42"]}]})
