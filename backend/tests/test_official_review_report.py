import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from app.services import official_review_reports as reports
from app.services.opportunity_review_insights import _review_trends, _topic_details, US_MARKETPLACE_ID
from app.core.selection_db import SelectionDB

ASIN = "B000000002"


def feedback(snapshot="first"):
    def topic(index, topic, polarity, mentions, impact, *, kind="item_review_topics", entity=ASIN):
        return {
            "collection": "review_topics", "topic": topic, "sentiment": polarity, "entity_type": "asin",
            "entity_id": entity, "index": index, "observed_at": "2026-11-29T00:00:00Z",
            "metrics": {"asin": {"numberOfMentions": mentions, "starRatingImpact": impact},
                        "parent_asin": {"numberOfMentions": 900}},
            "evidence_id": "source-" + kind, "historical": False, "endpoint": kind,
        }

    return {"asin": ASIN, "snapshot_id": snapshot, "component_key": "reference_" + ASIN,
            "statuses": {"review_topics": "observed", "review_impact": "observed", "review_trends": "unavailable"},
            "topics": [
                topic(0, "Organizing Capabilities", "positive", 17, .4),
                topic(1, "Organizing Capabilities", "positive", 17, .4, kind="item_review_topics_impact"),
                topic(2, "Stability", "negative", 15, -.06),
                topic(3, "Durability", "negative", 7, -1.3, kind="item_review_topics_impact"),
                topic(4, "Wrong subject", "negative", 999, -9, entity="B012345678"),
            ]}


def test_report_priority_deduplicates_both_rankings_and_uses_own_metrics(tmp_path):
    db = SelectionDB(tmp_path / "reports.sqlite3")
    report = reports.read_report(db, "owner", ["credential", {}], feedback())
    assert report["mode"] == "rules" and report["available_topics"] == 3
    assert report["strengths"][0]["label"] == "收纳整理"
    assert report["strengths"][0]["mentions"] == 17
    assert report["strengths"][0]["orders"] == ["impact", "mentions"]
    assert [row["priority"] for row in report["pain_points"]] == [["提及最多"], ["评分影响突出"]]
    assert report["pain_points"][1]["selection"]["index"] == 3


def test_official_snippets_match_asin_marketplace_topic_and_preserve_subtopic():
    evidence = {"payload": {"asin": ASIN, "marketplaceId": US_MARKETPLACE_ID, "topics": {
        "positiveTopics": [{"topic": "Organizing   Capabilities", "reviewSnippets": ["Fits wide bottles.", None],
                            "subtopics": [{"subtopic": "Bottle fit", "reviewSnippets": ["Fits   wide bottles."]}]}],
    }}}
    details = _topic_details(evidence, ASIN)[("positive", "organizing capabilities")]
    snippet, = details["review_snippets"].values()
    assert snippet["text"] == "Fits wide bottles." and snippet["subtopic"] == "Bottle fit"
    assert not _topic_details(evidence, "B000000001")
    evidence["payload"]["marketplaceId"] = "wrong-market"
    assert not _topic_details(evidence, ASIN)


@pytest.mark.asyncio
async def test_legacy_report_upgrades_from_archive_and_cites_actual_snippets(monkeypatch, tmp_path):
    from app.services.official_review_insights import cloud_input

    db = SelectionDB(tmp_path / "reports.sqlite3")
    review, authority = feedback(), ["credential", {}]
    item = {"id": "fragment", "text": "The tall bottle fits next to the brush.", "subtopic": "Bottle clearance"}
    negative = {"id": "negative-fragment", "text": "Tipped when I pulled the brush out.", "subtopic": "Base stability"}
    review["topics"][0]["review_snippets"] = [item]
    review["topics"][1]["review_snippets"] = [item]
    review["topics"][2]["review_snippets"] = [negative]
    review["topics"][-1]["review_snippets"] = [{**item, "text": "Different ASIN, unrelated evidence"}]
    identity = reports._identity("owner", authority, review, model=reports.LEGACY_REPORT_MODEL)
    current_identity = reports._identity("owner", authority, review)
    assert current_identity != identity
    topic = reports._rows(review)[0]
    legacy = {"id": topic["id"], "label": "收纳与使用", "insight": "片段提到高瓶可放在刷具旁。",
              "hypothesis": "格内余量可能影响能否同时放入。", "action": "同格试摆高瓶和刷具。", "snippet_refs": ["fragment"]}
    with db.write() as tx:
        tx.insert(reports.NAMESPACE, reports._snippet_identity(identity, version=1),
                  {"interpretation": {"mode": "ai", "model_state": "complete", "snippet_input_count": 1,
                                      "interpretations": [legacy]}}, created_at="2026-11-29")
    original = reports.read_report(db, "owner", authority, review)
    assert original["report_id"] == identity
    assert original["mode"] == "ai" and original["snippet_analysis"]["pending"]
    assert original["topics"][0]["feedback_label"] == "正向主题 · 收纳整理"
    assert original["topics"][0]["insight"] == item["text"]
    calls = []

    async def interpret(facts):
        calls.append(facts)
        related = next(row for row in facts if row["snippets"])
        alternate = next(row for row in facts if row["sentiment"] == "negative" and row["snippets"])
        assert len(related["snippets"]) == 1 and "Different ASIN" not in str(facts)
        clue = related["snippets"][0]
        assert clue["text"] == item["text"]
        item_output = {"id": related["id"], "label": "高瓶和刷具能放在一起", "insight": "片段提到高瓶可放在刷具旁。",
                       "hypothesis": "格内余量可能影响能否同时放入。", "action": "同格试摆高瓶和刷具，核对拿取余量。"}
        problem = alternate["snippets"][0]["id"]
        summary = {"positive": [clue["id"]], "negative": [problem]}
        swapped = {"summary": {**summary, "negative": [clue["id"]]}}
        assert reports._summary_inputs(swapped, {related["id"]: {clue["id"]: item["id"]},
                                                 alternate["id"]: {problem: negative["id"]}}, [related, alternate]) == {
            "positive": [related["id"], item["id"]],
        }
        return {"summary": summary, "items": [{**item_output, "support": [problem]}, {**item_output, "support": [clue["id"]]}]}

    monkeypatch.setattr(reports, "external_calls_disabled", lambda: False)
    monkeypatch.setattr(reports, "local_interpret", interpret)
    upgraded = await reports.generate_report(db, "owner", authority, review)
    assert upgraded["report_id"] == original["report_id"]
    assert upgraded["snippet_analysis"] == {"available": 2, "analyzed": 2, "pending": False}
    assert upgraded["insights"]["snippets"][0]["snippet_refs"] == ["fragment"]
    assert upgraded["topics"][0]["feedback_label"] == "正向主题 · 收纳整理"
    assert upgraded["insights"]["snippets"][0]["observation"] == item["text"]
    assert upgraded["topics"][0]["label"] == "收纳整理"
    assert not upgraded["topics"][1].get("feedback_label")
    assert upgraded["buyer_summary"] == {
        "text": "正向主题：收纳整理。负向主题：稳定性。",
        "refs": [row["id"] for row in upgraded["topics"][:2]],
        "snippet_refs": ["fragment", "negative-fragment"],
        "claims": [
            {"text": "正向主题：收纳整理", "sentiment": "positive", "excerpt": item["text"],
             "refs": [upgraded["topics"][0]["id"]], "snippet_refs": ["fragment"]},
            {"text": "负向主题：稳定性", "sentiment": "negative", "excerpt": negative["text"],
             "refs": [upgraded["topics"][1]["id"]], "snippet_refs": ["negative-fragment"]},
        ],
    }
    assert upgraded["buyer_summary"] == original["buyer_summary"]
    assert cloud_input(upgraded) == cloud_input(original)
    assert item["text"] not in str(cloud_input(upgraded))
    assert await reports.generate_report(db, "owner", authority, review) == upgraded
    assert len(calls) == 1


def test_local_context_shares_space_between_positive_and_negative_topics():
    review = feedback()
    review["topics"][0]["review_snippets"] = [{"id": str(i), "text": str(i) + "x" * 350, "subtopic": ""} for i in range(80)]
    review["topics"][2]["review_snippets"] = [{"id": "negative", "text": "Falls off when used.", "subtopic": ""}]
    facts, allowed, count = reports._model_input(reports._render(review))
    positive, negative = facts[:2]
    assert 2 < count < 81
    assert positive["sentiment"] == "positive" and negative["sentiment"] == "negative"
    assert len(positive["snippets"]) > 1 and allowed[negative["id"]] == {"R2": "negative"}


@pytest.mark.asyncio
async def test_full_review_batches_preserve_coverage_and_resume_failed_inputs(monkeypatch, tmp_path):
    review = feedback("batch")
    review["returned_snippets"] = 21
    review["topics"][0]["review_snippets"] = [
        {"id": f"clip-{i}", "text": f"It holds my bottle in example {i}.", "subtopic": ""} for i in range(16)
    ]
    calls = []

    async def interpret(facts):
        clips = [clip for row in facts for clip in row["snippets"]]
        calls.append([clip["id"] for clip in clips])
        if len(calls) == 2:
            raise ValueError("invalid batch")
        return {"items": [], "summary": {"positive": [clips[0]["id"]]}}

    monkeypatch.setattr(reports, "external_calls_disabled", lambda: False)
    monkeypatch.setattr(reports, "local_interpret", interpret)
    db = SelectionDB(tmp_path / "batch.sqlite3")
    first = await reports.generate_report(db, "owner", ["credential", {}], review)
    assert first["snippet_analysis"] == {"available": 16, "analyzed": 12, "pending": True}
    assert first["snippet_coverage"]["returned"] == 21
    assert sum(item["status"] == "waiting" for item in first["snippet_coverage"]["entries"]) == 4
    second = await reports.generate_report(db, "owner", ["credential", {}], review)
    assert [len(batch) for batch in calls] == [12, 4, 4]
    assert calls[1] == calls[2] and not set(calls[0]).intersection(calls[2])
    assert second["snippet_analysis"] == {"available": 16, "analyzed": 16, "pending": False}
    assert second["report_id"] == first["report_id"]


def test_summary_preserves_original_action_object_and_condition_without_the_model():
    data = feedback()
    data["topics"][0]["review_snippets"] = [
        {"id": "generic", "text": "Nice, great product!", "subtopic": ""},
        {"id": "use", "text": "When I store a tall bottle beside the brush, it fits and stays upright.", "subtopic": ""},
    ]
    data["topics"][2]["review_snippets"] = [
        {"id": "bad", "text": "Awful.", "subtopic": ""},
        {"id": "condition", "text": "If I mount it on textured tile, the rack falls off when I pull the brush.", "subtopic": ""},
    ]
    report = reports._render(data)
    facts, _, _ = reports._model_input(report)
    expected = [data["topics"][0]["review_snippets"][1]["text"], data["topics"][2]["review_snippets"][1]["text"]]
    assert [row["snippets"][0]["text"] for row in facts[:2]] == expected
    assert [claim["excerpt"] for claim in report["buyer_summary"]["claims"]] == expected
    assert report["buyer_summary"]["snippet_refs"] == ["use", "condition"]
    assert "toothbrush" not in str(report["buyer_summary"])


@pytest.mark.asyncio
@pytest.mark.parametrize("with_snippets", [True, False])
async def test_local_interpret_constrains_topic_ids_and_evidence_aliases(monkeypatch, with_snippets):
    facts = [
        {"id": "tid-1", "topic": "Fit", "sentiment": "positive",
         "snippets": [{"id": "R1", "text": "Fits tall bottles."}] if with_snippets else []},
        {"id": "tid-2", "topic": "Stability", "sentiment": "negative",
         "snippets": [{"id": "R2", "text": "Tips over when I pull the brush out."}] if with_snippets else []},
        {"id": "tid-3", "topic": "Durability", "sentiment": "negative", "snippets": []},
    ]

    async def ollama_json(_instructions, inputs, schema, **_options):
        array = schema["properties"]["items"]
        item = array["items"]["properties"]
        assert array["minItems"] == 1
        assert item["id"]["enum"] == [row["id"] for row in inputs]
        if with_snippets:
            assert item["id"]["enum"] == ["tid-1", "tid-2"]
            assert item["support"]["items"]["enum"] == ["R1", "R2"]
            assert item["support"]["minItems"] == 1
            directions = schema["properties"]["summary"]["properties"]
            assert {side: spec["maxItems"] for side, spec in directions.items()} == {"positive": 1, "negative": 1}
        else:
            assert item["id"]["enum"] == ["tid-1", "tid-2", "tid-3"]
            assert item["support"]["maxItems"] == 0
        return {}

    monkeypatch.setattr(reports, "_ollama_json", ollama_json)
    await reports.local_interpret(facts)


@pytest.mark.asyncio
async def test_legacy_summary_is_rebuilt_when_the_model_selects_the_wrong_evidence(monkeypatch, tmp_path):
    db = SelectionDB(tmp_path / "reports.sqlite3")
    review, authority = feedback(), ["credential", {}]
    snippet = {"id": "one", "text": "It fits large bottles.", "subtopic": "Bottle fit"}
    review["topics"][0]["review_snippets"] = [snippet]
    identity = reports._identity("owner", authority, review)
    row = reports._rows(review)[0]
    with db.write() as tx:
        tx.insert(reports.NAMESPACE, reports._snippet_identity(identity, version=4), {"interpretation": {
            "mode": "ai", "model_state": "partial", "snippet_input_count": 1, "buyer_feedback_ready": True,
            "buyer_summary": {"text": "有买家提到牙刷架能放大瓶。", "refs": [row["id"]], "snippet_refs": ["one"]},
        }}, created_at="2026-12-03")
    legacy = reports.read_report(db, "owner", authority, review)
    assert legacy["snippet_analysis"]["pending"]
    assert legacy["buyer_summary"]["claims"][0]["excerpt"] == snippet["text"]
    assert "牙刷" not in str(legacy["buyer_summary"])
    calls = []

    async def interpret(facts):
        calls.append(facts)
        source = facts[0]["snippets"][0]["id"]
        return {"items": [{"id": facts[0]["id"], "label": "能放大瓶", "insight": "架子能放大瓶。",
                           "hypothesis": "可核对隔层余量。", "action": "放入大瓶检查取用空间。", "support": [source]}],
                "summary": {"positive": ["R999"]}}

    monkeypatch.setattr(reports, "external_calls_disabled", lambda: False)
    monkeypatch.setattr(reports, "local_interpret", interpret)
    refreshed = await reports.generate_report(db, "owner", authority, review)
    assert refreshed["report_id"] == legacy["report_id"]
    assert refreshed["mode"] == "ai" and refreshed["model_state"] == "complete"
    assert refreshed["buyer_summary"] == legacy["buyer_summary"]
    assert refreshed["insights"]["snippets"][0]["snippet_refs"] == ["one"]
    assert refreshed["snippet_analysis"] == {"available": 1, "analyzed": 1, "pending": False}
    assert await reports.generate_report(db, "owner", authority, review) == refreshed
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_report_cache_shared_by_same_owner_evidence_not_outer_job(monkeypatch, tmp_path):
    db = SelectionDB(tmp_path / "reports.sqlite3")
    calls = []

    async def interpret(facts):
        calls.append(facts)
        await asyncio.sleep(0)
        return {"items": [{"id": row["id"], "label": "收纳与使用体验", "insight": "买家关心商品使用体验。",
                           "hypothesis": "核对设计是否易用。", "action": "请供应商提供样品并试装。"} for row in facts]
                + [{"id": "unknown", "label": "禁止接受"}]}

    monkeypatch.setattr(reports, "external_calls_disabled", lambda: False)
    monkeypatch.setattr(reports, "local_interpret", interpret)
    authority = ["credential", {}]
    results = await asyncio.gather(
        reports.generate_report(db, "owner", authority, feedback()),
        reports.generate_report(db, "owner", authority, feedback("second")),
    )
    assert len(calls) == 1
    assert results[0]["mode"] == "ai" and results[0]["model_state"] == "complete"
    assert results[0]["report_id"] == results[1]["report_id"]
    assert results[1]["strengths"][0]["selection"]["snapshot_id"] == "second"
    assert reports.read_report(db, "other", authority, feedback())["mode"] == "rules"
    assert reports.read_report(db, "owner", ["new", {}], feedback())["mode"] == "rules"


@pytest.mark.asyncio
async def test_invalid_model_output_preserves_observations_and_allows_retry(monkeypatch, tmp_path):
    db = SelectionDB(tmp_path / "reports.sqlite3")
    async def interpret(facts):
        return {"items": [{"id": facts[0]["id"], "label": "收纳", "insight": "销量900件",
                           "hypothesis": "实际", "action": "实际"}]}
    monkeypatch.setattr(reports, "local_interpret", interpret)
    monkeypatch.setattr(reports, "external_calls_disabled", lambda: False)
    result = await reports.generate_report(db, "owner", ["credential", {}], feedback())
    assert result["mode"] == "rules" and result["model_state"] == "unavailable"
    assert result["strengths"][0]["mentions"] == 17
    assert reports.read_report(db, "owner", ["credential", {}], feedback())["model_state"] is None


def test_trends_keep_exact_asin_dates_and_zero_and_ignore_parent_facts():
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    evidence = {"source_evidence_id": "trend", "observed_at": (now-timedelta(hours=1)).isoformat(),
                "expires_at": (now+timedelta(days=1)).isoformat(),
                "payload": {"asin": ASIN, "marketplaceId": "ATVPDKIKX0DER", "reviewTrends": {"positiveTopics": [
                    {"topic": "Organizing Capabilities", "trendMetrics": [
                        {"dateRange": {"startDate": "2026-08-01", "endDate": "2026-08-31"},
                         "asinMetrics": {"occurrencePercentage": 0}, "parentAsinMetrics": {"occurrencePercentage": 32}},
                        {"dateRange": {"startDate": "2026-10-01", "endDate": "2026-10-31"},
                         "asinMetrics": {"occurrencePercentage": 22.6}},
                    ]}
                ]}}}
    points = _review_trends(evidence, ASIN, now)[0]["points"]
    assert [(row["start"], row["value"]) for row in points] == [("2026-08-01", 0), ("2026-10-01", 22.6)]
    foreign = deepcopy(evidence)
    foreign["payload"]["asin"] = "B012345678"
    assert _review_trends(foreign, ASIN, now) == []


def test_single_mention_does_not_become_a_headline_pain_point(tmp_path):
    db = SelectionDB(tmp_path / "reports.sqlite3")
    review = feedback()
    review["topics"] = [row for row in review["topics"] if row["entity_id"] == ASIN and row["index"] != 3]
    pain = next(row for row in review["topics"] if row["sentiment"] == "negative")
    pain["metrics"]["asin"].update(numberOfMentions=1, occurrencePercentage=25, starRatingImpact=-0.04)
    report = reports.read_report(db, "owner", ["credential", {}], review)
    assert report["quick_read"] == {"strength": "收纳整理", "pain_point": None, "weak_issues": 1}
    assert report["pain_points"][0]["evidence_level"] == "limited"
    assert report["pain_points"][0]["priority"] == []
    assert report["pain_points"][0]["percentage"] == 25
    assert report["can_generate"]


def test_dimensions_keep_opposed_signals_weak_counts_periods_and_source_scope(tmp_path):
    review = feedback()
    positive = review["topics"][0]
    review["topics"].append({**positive, "sentiment": "negative", "index": 5, "evidence_id": "single",
                             "metrics": {"asin": {"numberOfMentions": 1}}})
    review["trends"] = [{"topic": positive["topic"], "sentiment": "positive", "evidence_id": "trend",
                         "observed_at": positive["observed_at"], "points": [
                             {"start": "2026-08-01", "end": "2026-08-31", "value": 0},
                             {"start": "2026-10-01", "end": "2026-10-31", "value": 10}]}]
    report = reports.read_report(SelectionDB(tmp_path / "report.db"), "owner", ["cred", {}], review)
    themes, mixed, weak, trends, category, context = report["dimensions"]
    assert "999" not in str(themes) and len(mixed["entries"]) == 1
    assert "17 次" in mixed["entries"][0]["text"] and "1 次" in mixed["entries"][0]["text"]
    assert [(s["id"], s["index"], s["sentiment"]) for s in mixed["entries"][0]["sources"]] == [
        (positive["evidence_id"], 0, "positive"), ("single", 5, "negative"),
    ]
    assert weak["entries"][0]["sources"][0]["id"] == "single"
    assert "为 0%" in trends["entries"][0]["text"] and trends["entries"][0]["sources"][0]["id"] == "trend"
    assert not context["entries"] and not category["entries"]
    review["topics"][-1]["historical"] = True
    assert not reports._render(review)["dimensions"][1]["entries"]


def test_deep_report_keeps_full_topic_banks_disagreement_and_only_local_dimensions(tmp_path):
    from app.services.official_review_insights import cloud_input

    data = feedback()
    strong = data["topics"][0]
    data["topics"] += [
        {**strong, "topic": "Size-Overall", "index": 5, "sentiment": "positive",
         "metrics": {"asin": {"numberOfMentions": 11, "occurrencePercentage": 13.1, "starRatingImpact": 1.2}}},
        {**strong, "topic": "Size-Overall", "index": 6, "sentiment": "negative",
         "metrics": {"asin": {"numberOfMentions": 1, "occurrencePercentage": 25, "starRatingImpact": -0.04}}},
        {**strong, "topic": "Ease Of Cleaning", "index": 7,
         "metrics": {"asin": {"numberOfMentions": 11}}},
    ]
    report = reports.read_report(SelectionDB(tmp_path / "deep.sqlite"), "owner", ["cred", {}], data)
    assert len(report["topics"]) == 6
    pair, = report["disagreements"]
    assert pair["positive"]["mentions"] == 11 and pair["negative"]["mentions"] == 1
    fit, maintenance = report["insights"]["combined"]
    assert len(fit["refs"]) == 3 and "正向 11 次提及，负向 1 次提及" in fit["observation"]
    assert "放行条件" in fit["title"] and "收窄适配承诺" in fit["decision"]
    assert len(maintenance["refs"]) == 2 and "复装" in maintenance["action"]
    assert any("线索有限" == entry["status"] and "总尺寸" in entry["hypothesis"] for entry in report["insights"]["issues"])
    outgoing, refs = cloud_input(report)
    assert all(set(row) == {"id", "dimension", "cue"} for row in outgoing["signals"])
    assert {"id": "S1", "dimension": "尺寸与适配", "cue": "有正负反馈，负向依据有限"} in outgoing["signals"]
    assert len(refs["S1"]) == 2
    assert not any(value in str(outgoing) for value in (ASIN, "Size-Overall", "13.1", strong["evidence_id"], pair["positive"]["id"]))


def test_reversed_model_claim_is_never_rendered_as_customer_evidence():
    review = feedback()
    clip = {"id": "sticky", "text": "The tape is still holding strong.", "subtopic": "Tape"}
    review["topics"][0]["review_snippets"] = [clip]
    topic_id = reports._rows(review)[0]["id"]
    wrong = dict(id=topic_id, label="胶带不牢", insight="胶带不牢", hypothesis="胶带不牢",
                 action="胶带不牢", snippet_refs=["sticky"])
    result = reports._render(review, [wrong])
    assert "胶带不牢" not in str(result)
    assert result["insights"]["snippets"][0]["observation"] == clip["text"]
    assert not reports._render(review, [dict(wrong, snippet_refs=["missing"])])["insights"]["snippets"]
