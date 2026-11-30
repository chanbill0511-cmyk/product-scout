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
