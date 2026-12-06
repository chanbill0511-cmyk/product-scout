import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from app.core.cache import RedisCache
from app.core import workspace
from app.api.v1 import dashboard


async def test_cache_has_no_cross_workspace_replay_or_recovery_io(tmp_path, monkeypatch):
    c = RedisCache()
    monkeypatch.delenv("PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS", raising=False)
    monkeypatch.setenv("SELECTION_DB_PATH", str(tmp_path / "a.db"))
    monkeypatch.setattr(workspace, "_state", "test")
    key = c._key("dashboard")
    monkeypatch.setattr(workspace, "_state", "production")
    assert c._key("dashboard") != key
    monkeypatch.setattr(workspace, "_state", "test")
    monkeypatch.setenv("SELECTION_DB_PATH", str(tmp_path / "b.db"))
    assert c._key("dashboard") != key
    monkeypatch.setenv("PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS", "1")
    assert not await c.set("k",{},timedelta(seconds=10))
    assert (await c.status())["disabled"] and c._redis is None


async def test_cache_outage_cools_down_then_recovers(monkeypatch):
    monkeypatch.delenv("PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS", raising=False)
    attempts=[]
    async def get(key):
        attempts.append(key)
        if len(attempts)==1:
            raise ConnectionError("offline")
        return "bad-json" if len(attempts)==2 else '{"ok":true}'
    c=RedisCache()
    c._redis=SimpleNamespace(get=get)
    assert await c.get("a") is None and await c.get("a") is None and len(attempts)==1
    c._retry_at=0
    assert await c.get("a") is None
    assert await c.get("a")=={"ok":True}
    assert c._errors==1 and c._hits==1 and c._misses==3


async def test_cache_failure_is_not_a_successful_refresh(monkeypatch):
    async def unavailable(*args):
        return False
    monkeypatch.setattr(dashboard.cache,"delete",unavailable)
    with pytest.raises(HTTPException) as exc:
        await dashboard.refresh_dashboard_cache()
    assert exc.value.status_code==503


async def test_dashboard_reuse_keeps_observation_time(monkeypatch):
    async def sample(_):
        return {"_meta":{"source":"live","generated_at":"2026-12-01T01:02:03Z"}}
    monkeypatch.setattr(dashboard.cache,"get_dashboard",sample)
    r=await dashboard.get_dashboard_overview(None,None)
    assert r.cache_hit and r.data_timestamp=="2026-12-01T01:02:03Z"
    assert r.data["_meta"]["source"]=="cache"
