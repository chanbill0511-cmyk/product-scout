import json

import httpx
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


def test_official_insights_confirm_current_snapshot_and_never_send_raw_product_data(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from app.core.selection_db import SelectionDB
    from app.services import official_review_insights as deep
    from app.services.official_review_reports import read_report
    from test_official_review_report import feedback

    db = SelectionDB(tmp_path / "official.sqlite")
    config = ModelConfig("test-cloud", api_key="fixture")
    calls = []
    observation = feedback("e9fa8343-adcc-4fd5-a5ce-71fc1c8ba455")
    observation["product"] = {"title": "Bathroom Counter Organizers with 3 PCS Qtip Holder (White)"}
    report = read_report(db, "owner", ["cred", {}], observation)
    with db.write() as tx:
        tx.insert(deep.NAMESPACE, deep.cloud_identity(report, config, legacy=True),
                  {"model": config.model, "generated_at": "2026-12-01", "findings": []}, created_at="2026-12-01")
        tx.insert(deep.NAMESPACE, deep.cloud_identity(report, config, version=2),
                  {"version": 2, "model": config.model, "generated_at": "2026-12-02", "findings": []}, created_at="2026-12-02")

    class Provider:
        def __init__(self, _):
            pass

        async def chat(self, messages, system, *, json_output, raise_http_errors):
            assert json_output and raise_http_errors
            sent = json.loads(messages[0]["content"])
            calls.append(sent)
            assert all(set(item) == {"id", "dimension", "cue"} for item in sent["signals"])
            assert "B0FYLYCM5X" not in str(sent)
            assert "Organizing Capabilities" not in str(sent)
            assert "numberOfMentions" not in str(sent)
            support = list({signal["dimension"]: signal["id"] for signal in sent["signals"]}.values())
            negative = next(signal["id"] for signal in sent["signals"] if signal["cue"] in deep._NEGATIVE_CUES)
            positive = next(signal["id"] for signal in sent["signals"] if signal["cue"] == "有正向体验依据")
            finding = {"kind": "设计取舍", "title": "核对“取用”和稳定性的取舍",
                       "observation": "收纳和稳定性是独立线索，可能在满载取用时相互影响。",
                       "hypothesis": "若常用较重物品集中在一侧，取出时的侧向作用可能带动底座。",
                       "action": "1. 在同一台面上对照加载２kg与500g。\n2、静置24小时再逐件取出并记录底座位移。",
                       "decision": "若在2kg偏侧加载下重复10次取放后仍稳固则保留格位，否则先调整底座。",
                       "support": "，".join(f" [{key.lower()}] " for key in support),
                       "extra_provider_field": "不展示"}
            if len(calls) == 1:
                request = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
                httpx.Response(402, request=request).raise_for_status()
            if len(calls) == 2:
                return "   "
            if len(calls) == 3:
                return json.dumps({"synthesis": [
                    {**finding, "support": ["S999"]}, {**finding, "support": []},
                    {**finding, "support": [support[0]]},
                    {**finding, "decision": "有九成买家反馈掉落，建议做挂载验证。"},
                    "错误的条目",
                ], "causes": [{**finding, "support": [positive]}], "scenarios": [{**finding, "support": [positive]}]})
            return json.dumps({"scenarios": [{
                "kind": "使用情境", "title": "高频取用的模拟使用",
                "scenario": "日常补充洗漱物品后整理台面。", "task": "单手取放常用小件同时避免碰到邻格。",
                "observation": "收纳主题提示有必要单独检验常用小件的取放体验。",
                "hypothesis": "取用路径被相邻物品占据时，分类收纳的优势可能会减弱。",
                "action": "装入常用物与备用物并模拟单手取放，记录是否必须腾挪邻格。",
                "decision": "若取放反复碰到邻格，调整开口方向；否则保留现有布置。",
                "support": [positive],
            }], "synthesis": [finding, {**finding, "support": ["S999"]}],
              "causes": [{"title": "偏侧装载时底座位移",
                          "hypothesis": "偏侧装载可能增加架体受力不均的风险。",
                          "action": "对照空载与偏侧装载后观察位移。", "support": [negative]}]})

    monkeypatch.setattr(deep, "DeepSeekProvider", Provider)
    monkeypatch.setattr(cloud, "deepseek_config", lambda: config)
    monkeypatch.setattr(cloud, "external_calls_disabled", lambda: False)
    monkeypatch.setattr(review_analyzer, "_official_review", lambda *_: observation)
    monkeypatch.setattr(review_analyzer, "_authority", lambda: ["cred", {}])
    monkeypatch.setattr(review_analyzer, "opportunity_discovery_jobs", SimpleNamespace(db=db))
    app = FastAPI()
    app.include_router(review_analyzer.router)
    app.dependency_overrides[review_analyzer.require_owner] = lambda: SimpleNamespace(id="owner")
    client = TestClient(app)
    request = {"asin": "B0FYLYCM5X", "snapshot_id": observation["snapshot_id"]}
    preview = client.post("/official/insights/preview", json=request).json()["data"]
    run = {**request, "expected_model": config.model, "preview_id": preview["preview_id"]}
    assert client.post("/official/insights", json=dict(run, confirmed=False)).status_code == 422
    assert client.post("/official/insights", json=dict(run, confirmed=True, preview_id="f"*64)).status_code == 409
    assert not calls
    assert preview["context"] == "浴室台面收纳"
    declined = client.post("/official/insights", json=dict(run, confirmed=True))
    assert declined.status_code == 402 and declined.json()["detail"]["code"] == "CLOUD_BALANCE_REQUIRED"
    empty = client.post("/official/insights", json=dict(run, confirmed=True))
    assert empty.status_code == 502 and empty.json()["detail"]["code"] == "CLOUD_RESPONSE_EMPTY"
    invalid = client.post("/official/insights", json=dict(run, confirmed=True))
    assert invalid.status_code == 502
    assert invalid.json()["detail"] == {"code": "CLOUD_EVIDENCE_INSUFFICIENT", "rejections": {
        "unknown_reference": 1, "missing_reference": 1, "tradeoff_dimensions": 1,
        "section_context_incomplete": 2, "negative_reference_required": 1, "field_shape": 1,
    }}
    assert client.get("/official", params={"asin": request["asin"]}).json()["data"]["insights"]["version"] == 2
    response = client.post("/official/insights", json=dict(run, confirmed=True))
    assert response.status_code == 200
    result = response.json()["data"]
    assert result["version"] == 3 and len(result["findings"][0]["refs"]) == 2
    assert result["partial"] is True and len(result["findings"]) == 3
    assert result["sections"]["scenarios"][0]["task"].startswith("单手取放")
    assert result["sections"]["causes"][0]["hypothesis"].startswith("偏侧装载")
    assert result["findings"][0]["kind"] == "设计取舍"
    assert result["findings"][0]["action"].startswith("在同一台面")
    assert "静置24小时" in result["findings"][0]["action"]
    assert result["findings"][0]["proposed_test_parameters"] is True
    assert result["rejections"] == {"unknown_reference": 1}
    assert not result["omissions"]
    assert "extra_provider_field" not in result["findings"][0]
    assert "重复10次" in result["findings"][0]["decision"]
    assert client.get("/official", params={"asin": request["asin"]}).json()["data"]["insights"] == result
    assert client.post("/official/insights", json=dict(run, confirmed=True)).status_code == 200
    assert calls == [{"signals": preview["signals"], "context": preview["context"]}] * 4


def test_cloud_preserves_cited_analysis_from_four_cards_with_bad_fields():
    from app.services.official_review_insights import CloudOutput, _validate_cloud_findings

    payload = {"signals": [{"id": "S1", "dimension": "安装与组装"}, {"id": "S2", "dimension": "稳定性与耐用性"}]}
    refs = {"S1": ["mounting"], "S2": ["stability"]}
    findings = [
        {"kind": "设计取舍", "title": "墙面适配",
         "observation": "有90%的买家反馈脱落。", "hypothesis": "潮湿表面可能影响贴合。",
         "action": "在相同规格的干湿墙面上试装。", "decision": "观察后再选固定方式。", "support": ["S1", "S2"]},
        {"kind": "使用情境", "title": "检查偏载",
         "observation": "挂载方式可能影响使用体验。", "hypothesis": "集中放置会改变受力位置。",
         "action": ["对照空载与加载2kg。", "静置24小时再记录位移。"],
         "decision": "换货率是30%，可据此淘汰。", "support": ["S2"]},
        {"kind": "原因假设", "title": "2kg 额定承重",
         "observation": "架体固定情况值得单独核验。", "hypothesis": "安装角度可能增加偏移风险。",
         "action": "测量轻重负载下的位移。", "decision": "验证稳定后再决定规格。", "support": ["S2"]},
        {"kind": "原因假设", "title": "取放干扰",
         "observation": "单手取放可能对固定部位施力。", "hypothesis": "容器的形状可能改变取出方向。",
         "action": {"含义": "错误对象格式"}, "decision": "若取放困难则调整格位。", "support": ["S1"]},
    ]
    accepted, partial, rejected, omitted = _validate_cloud_findings(CloudOutput(findings=findings), payload, refs)
    assert partial and len(accepted) == 4 and not rejected
    assert omitted == {"numeric_claim": 3, "field_shape": 1}
    assert accepted[0]["observation"] == "" and accepted[0]["refs"] == ["mounting", "stability"]
    assert accepted[1]["proposed_test_parameters"] and "静置24小时" in accepted[1]["action"]
    assert accepted[1]["decision"] == ""
    assert accepted[2]["title"] == "稳定性与耐用性待核对"
    assert not accepted[3]["action"] and accepted[3]["decision"]
    assert all(token not in str(accepted) for token in ("90%", "30%", "额定承重", "错误对象格式"))


def test_multidimensional_report_keeps_supported_section_when_other_dimensions_are_missing():
    from app.services.official_review_insights import _validate_cloud_sections

    payload = {"signals": [{"id": "S1", "dimension": "稳定性与耐用性", "cue": "低样本负向线索"}]}
    refs = {"S1": ["loose-mount"]}
    cause = {"title": "架体松动", "hypothesis": "固定面清洁程度可能影响贴合。",
             "action": "对照清洁前后的墙面试装并检查边缘。", "support": ["S1"]}
    sections, partial, rejected, omitted = _validate_cloud_sections(
        {"causes": [cause], "scenarios": [], "synthesis": [{**cause, "decision": "检查后再决定固定方式。"}]},
        payload, refs,
    )
    assert partial and not sections["scenarios"] and not sections["synthesis"]
    assert sections["causes"][0]["refs"] == ["loose-mount"]
    assert rejected == {"tradeoff_dimensions": 1} and not omitted


def test_official_pdf_download_requires_owner_and_returns_an_attachment():
    app = FastAPI()
    app.include_router(review_analyzer.router)
    client = TestClient(app)
    url = "/official/export/pdf"
    request = {"asin": "B0FYLYCM5X", "cloud": True,
               "markdown": "# 官方评论报告\n\n> AI 归纳 · 核对尺寸\n> 试装后复核拿取余量\n\n"
                           "## 官方反馈速览\n\n| 方向 | 主题 | 提及次数 |\n| --- | --- | --- |\n"
                           "| 正向 | 收纳整理 | 17 |\n| 负向 | 整体尺寸 | 1 |\n\n"
                           "## DeepSeek 深度分析\n\n- 验完怎么决定　试装后复核拿取余量\n"}
    assert client.post(url, json=request).status_code == 401
    app.dependency_overrides[review_analyzer.require_owner] = lambda: object()
    response = client.post(url, json=request)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == 'attachment; filename="ProductScout-deepseek-review-B0FYLYCM5X.pdf"'
    assert response.headers["cache-control"] == "no-store"
    assert response.content.startswith(b"%PDF-")
    assert client.post(url, json={**request, "asin": "../../../secret"}).status_code == 422
