import asyncio

from app.core.selection_db import SelectionDB
from app.services import amazon_report_inbox as inbox
from app.services.amazon_poe_translation import valid_translation
from app.services.amazon_report_taxonomy import make_node


async def test_missing_labels_are_translated_locally_without_sending_owner_or_ids(tmp_path, monkeypatch):
    from app.services import official_review_reports
    service = inbox.ReportInbox(SelectionDB(tmp_path / "isolated.sqlite3"))
    node = make_node("amazon:electronics", "Travel Cable Test Cases")
    key = node["id"]
    service.save_taxonomy("owner", {key: node})
    called = asyncio.Event()

    async def local(prompt, items, schema, **kwargs):
        assert items == [{"key": "0", "type": "browse", "english": node["en"], "parent": "Electronics"}]
        called.set()
        return {"0": "旅行线材测试盒"}

    monkeypatch.setattr(official_review_reports, "_ollama_json", local)
    monkeypatch.setattr(inbox, "external_calls_disabled", lambda: False)
    task = asyncio.create_task(service._run_translations())
    try:
        await asyncio.wait_for(called.wait(), timeout=3)
        for _ in range(100):
            if service.taxonomy("owner")[key]["zh"]:
                break
            await asyncio.sleep(.01)
        assert service.taxonomy("owner")[key]["zh"] == "旅行线材测试盒"
        assert service.taxonomy("owner")[key]["zh_source"] == "local_model"
        assert key not in service.taxonomy("other")
        assert service.pending_translations({}) is None
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_changed_and_manual_labels_survive_inflight_translation(tmp_path):
    service = inbox.ReportInbox(SelectionDB(tmp_path / "isolated.sqlite3"))
    a, b = [make_node("amazon:electronics", name) for name in ("Test A", "Test B")]
    service.save_taxonomy("o", {n["id"]: n for n in (a, b)})
    _, batch = service.pending_translations({})
    service.save_taxonomy("o", {a["id"]: {**a, "zh": "人工修订", "zh_source": "manual"}}, manual=True)
    service.save_taxonomy("o", {b["id"]: {**b, "en": "Test C"}})
    assert service.apply_translations("o", batch, {n["id"]: "旧译名" for n in batch}) == 0
    assert service.taxonomy("o")[a["id"]]["zh"] == "人工修订"
    assert service.pending_translations({("o", b["id"])}) is None
    assert not any(valid_translation(x) for x in (None, "English", "待补中文", "<中文>", "未知", "中" * 89))
