"""Synthetic timestamps only. Never contact the installed stack or Redis."""
from contextlib import closing
import io
import json
from pathlib import Path
import plistlib
import runpy
import sqlite3
import subprocess

import pytest

from app.services import runtime_health as health

pytestmark = pytest.mark.owner_auth_boundary


def sample(at, version="v1", **fields):
    ports = {name: dict(ok=True, ms=5, version=version, cache=True) for name in health.PORTS}
    return dict(dict(at=at, ports=ports, disk_gib=20, worker_age=2, rss_mb=40, queued=0,
                     running=0, redis=True, slot="blue", deployment_ok=True, standby=True), **fields)


@pytest.mark.parametrize("hours", [24, 72])
def test_boundaries(hours):
    end = hours * 3600
    rows = [(t, 0) for t in range(0, end+31, 30)]
    def state(items, now=end):
        return health.window(items, hours, now)["state"]
    assert state(rows[:-2], end-1) == "incomplete"
    waiting = health.window(rows[:-2], hours, end)
    assert waiting["state"] == "incomplete"
    assert waiting["observed_seconds"] == end - 30
    assert waiting["progress_pct"] < 100
    complete = health.window(rows[:-1], hours, end)
    assert complete["state"] == "passed"
    assert complete["observed_seconds"] == end
    assert complete["progress_pct"] == 100
    assert state(rows, end+31) == "passed"
    assert state(rows[:-1], end+65) == "passed"
    assert state(rows[:-1], end+66) == "incomplete"
    assert state(rows) == "incomplete"  # Future clock
    assert state(rows[:3]+rows[5:-1]) == "incomplete"
    assert state([(-90, 0)]+rows[1:-1]) == "incomplete"
    assert state([(0, 1)]+rows[1:-1]) == "attention"


@pytest.mark.parametrize("hours", [24, 72])
def test_progress_counts_observations_without_missing_leading_time(hours):
    end = hours * 3600
    window = health.window([(end-124, 0), (end-59, 1), (end-29, 0)], hours, end)
    assert window["state"] == "incomplete"
    assert window["max_gap"] == end - 124
    assert window["max_sample_gap"] == 65
    assert window["observed_since"] == end - 124
    assert window["observed_seconds"] == 95
    assert window["progress_pct"] == pytest.approx(9500 / end)
    assert window["abnormal"] == 1


@pytest.mark.parametrize("hours", [24, 72])
def test_progress_restarts_after_a_gap_across_the_window_boundary(hours):
    end = hours * 3600
    rows = [(-50, 0)] + [(t, 0) for t in range(16, end+1, 30)]
    window = health.window(rows, hours, end)
    assert window["state"] == "incomplete"
    assert window["max_sample_gap"] == 66
    assert window["observed_since"] == 16
    assert window["observed_seconds"] == rows[-1][0] - 16

    after_gap = health.window(rows, hours, end+16)
    assert after_gap["state"] == "incomplete"
    assert after_gap["max_sample_gap"] == 30
    assert after_gap["observed_seconds"] == window["observed_seconds"]
    complete = health.window(rows + [(end+16, 0)], hours, end+16)
    assert complete["state"] == "passed"
    assert complete["observed_since"] == 16
    assert complete["observed_seconds"] == end
    assert complete["progress_pct"] == 100


@pytest.mark.parametrize("offset", [-3, 66])
def test_invalid_latest_timestamp_clears_current_progress(offset):
    rows = [(30, 0), (60, 0), (90, 0)]
    window = health.window(rows, 24, 90 + offset)
    assert window["state"] == "incomplete"
    assert window["observed_since"] is None
    assert window["observed_seconds"] == window["progress_pct"] == 0


def test_progress_with_one_sample_and_allowed_clock_skew():
    single = health.window([(30, 0)], 24, 30)
    assert single["observed_since"] == 30
    assert single["observed_seconds"] == 0
    assert single["max_sample_gap"] is None
    window = health.window([(30, 0), (60, 0)], 24, 58)
    assert window["observed_seconds"] == 28


def test_legacy_database_version_change_and_rollback(tmp_path):
    end = 73 * 3600
    health.record(tmp_path, sample(0))
    with closing(sqlite3.connect(tmp_path/"health.sqlite3")) as db, db:
        db.executemany("INSERT INTO samples VALUES(?,?,0)",
                       ((t,json.dumps(sample(t))) for t in range(30,end+1,30)))
    def windows():
        return health.snapshot(tmp_path, end)["windows"]
    assert [w["state"] for w in windows()] == ["passed", "passed"]
    assert [w["progress_pct"] for w in windows()] == [100, 100]
    with closing(sqlite3.connect(tmp_path/"health.sqlite3")) as db, db:
        t = end - 25 * 3600
        db.execute("UPDATE samples SET data=? WHERE at=?", (json.dumps(sample(t,"v2")), t))
    assert [w["state"] for w in windows()] == ["passed","incomplete"]
    assert windows()[1]["version_since"] == t+30
    assert windows()[1]["observed_since"] == t+30
    assert windows()[1]["observed_seconds"] == 25 * 3600 - 30
    (tmp_path/"active").write_text("green")
    (tmp_path/"deployment.json").write_text('{"green":{"version":"v2"}}')
    assert "version" in health.snapshot(tmp_path,end)["alerts"]
    assert all(w["state"] == "incomplete" for w in windows())
    assert all(w["observed_since"] is None and w["progress_pct"] == 0 for w in windows())


def test_incidents_and_retention(tmp_path):
    record = lambda t, **kw: health.record(tmp_path, sample(t, **kw))
    read = lambda t: health.snapshot(tmp_path,t)
    assert read(0)["alerts"] == ["monitor"]
    assert not (tmp_path/"health.sqlite3").exists()
    record(0, standby=False, redis=False)
    record(30, standby=False, redis=False)
    record(30)
    record(10)
    assert len(read(30)["incidents"]) == 2
    record(60, standby=False)
    assert read(125)["alerts"] == ["standby"]
    assert "monitor" in read(126)["alerts"]
    record(150, standby=False)
    incidents = {i["code"]:i for i in read(150)["incidents"]}
    assert incidents["monitor"]["opened"] == 126 and incidents["monitor"]["closed"] == 150
    assert incidents["cache"]["closed"] == 60
    assert incidents["standby"]["closed"] is None
    record(180, standby=False, redis=False)
    assert len([i for i in read(180)["incidents"] if i["code"] == "cache"]) == 2
    now = health.RETENTION+61
    record(now, standby=False)
    result = read(now)
    assert min(i["at"] for i in result["history"]) == 150
    assert len([i for i in result["incidents"] if i["code"] == "cache"]) == 1
    assert any(i["opened"] == 0 and i["closed"] is None for i in result["incidents"])


@pytest.mark.parametrize("response,ready", [(b"bad",False), (b'{"status":"ok","workspace":"live","version":"v2"}',False),
    (b'{"status":"ok","workspace":"test","version":"v1"}',False),
    (b'{"status":"ok","workspace":"test","version":"v2"}',True)])
def test_collect_isolated(tmp_path,monkeypatch,response,ready):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(health,"probe",lambda key: sample(0)["ports"][key])
    monkeypatch.setattr(health,"build_opener",lambda *_: type("Fake",(),{"open":lambda *a,**k:io.BytesIO(response)})())
    monkeypatch.setattr(health.shutil,"disk_usage",lambda *_: (_ for _ in ()).throw(OSError()))
    (tmp_path/"active").write_text("blue")
    (tmp_path/"deployment.json").write_text(json.dumps({
        "blue":dict(version="v1",source=str(tmp_path),ports=[13001,18001]),
        "green":dict(version="v2",ports=[13002,18002])}))
    result = health.collect(tmp_path)
    assert result["standby"] is ready and result["deployment_ok"]
    assert {"cache","disk","store","worker"} <= set(health.alarms(result))
    assert not (tmp_path/"backend").exists()


def test_installer_reloads_changed_environment(tmp_path,monkeypatch):
    monkeypatch.setenv("HOME",str(tmp_path))
    monkeypatch.setenv("SCOUT_CONTROL",str(tmp_path))
    tmp_path.chmod(0o700)
    calls = []
    def fake(args,**kw):
        calls.append(args[1])
        return subprocess.CompletedProcess(args, int(args[1]=="print" and len(calls)==1))
    monkeypatch.setattr(subprocess,"run",fake)
    script = Path(__file__).resolve().parents[2]/"scripts/install_observer.py"
    for interpreter in ("a","a","b"):
        (tmp_path/"com.productscout.jobs.plist").write_bytes(plistlib.dumps(dict(
            ProgramArguments=[interpreter],EnvironmentVariables=dict(SECRET="hidden",SCOUT_CONTROL="/wrong"))))
        runpy.run_path(str(script))
    assert calls == ["print","bootstrap","print","kickstart","print","bootout","bootstrap"]
    agent = tmp_path/"Library/LaunchAgents/com.productscout.observer.plist"
    assert plistlib.loads(agent.read_bytes())["EnvironmentVariables"] == {"SCOUT_CONTROL":str(tmp_path.resolve())}


def test_unavailable_probes_and_damaged_history(tmp_path, monkeypatch):
    class Offline:
        def open(self, *args, **kwargs):
            raise TimeoutError
    monkeypatch.setattr(health,"build_opener",lambda *_: Offline())
    monkeypatch.delenv("REDIS_URL", raising=False)
    result = health.collect(tmp_path)
    assert set(health.PORTS) | {"standby","version","worker","store","cache"} <= set(health.alarms(result))
    (tmp_path/"health.sqlite3").write_bytes(b"damaged")
    assert health.snapshot(tmp_path)["alerts"] == ["monitor"]


def test_alarm_thresholds():
    data = sample(1, disk_gib=8, worker_age=30, rss_mb=1535, queued=9)
    data["ports"]["api"]["ms"] = 1000
    assert health.alarms(data) == []
    data.update(disk_gib=7.99, rss_mb=1536, queued=10)
    data["ports"]["api"]["ms"] = 1001
    assert health.alarms(data) == ["api_slow","disk","memory","queue"]


def test_html_build_does_not_pass_from_account_status(monkeypatch):
    monkeypatch.setattr(health,"build_opener",lambda *_: type("Fake",(),{"open":lambda *a,**k:io.BytesIO(b"<html>build-ok</html>")})())
    assert health.frontend_ready(3000,"build-ok")
    assert not health.frontend_ready(3000,"wrong")
    assert not health.frontend_ready(3000,"")
    assert set(health.alarms(sample(0,frontend=False,standby_web=False))) == {"frontend","standby_web"}


def test_settings_pause_slow_and_restart_acceptance(tmp_path, monkeypatch):
    clock = [0]
    monkeypatch.setattr(health.time, "time", lambda: clock[0])

    def take_sample(at, config):
        health.record(tmp_path, sample(at, observer_interval=config["interval_seconds"],
                                       observer_generation=config["generation"]))

    original = health.save_observer_settings(tmp_path, True, 30)
    take_sample(1, original)
    take_sample(31, original)
    assert health.snapshot(tmp_path, 31)["windows"][0]["observed_seconds"] == 30

    clock[0] = 40
    health.save_observer_settings(tmp_path, False, 30)
    paused = health.snapshot(tmp_path, 600)
    assert paused["monitoring"]["enabled"] is False
    assert paused["latest"] is None and paused["alerts"] == [] and paused["windows"] == []

    clock[0] = 600
    slow = health.save_observer_settings(tmp_path, True, 180)
    assert health.snapshot(tmp_path, 600)["alerts"] == []
    assert health.save_observer_settings(tmp_path, True, 180) == slow
    take_sample(601, slow)
    take_sample(781, slow)
    result = health.snapshot(tmp_path, 950)
    assert result["alerts"] == [] and result["incidents"] == [] and result["windows"] == []
    assert "monitor" in health.snapshot(tmp_path, 1147)["alerts"]

    clock[0] = 960
    restarted = health.save_observer_settings(tmp_path, True, 30)
    take_sample(961, restarted)
    result = health.snapshot(tmp_path, 961)
    assert result["windows"][0]["observed_since"] == 961
    assert result["windows"][0]["observed_seconds"] == 0
    assert result["incidents"] == []


def test_observer_respects_setting_changes_without_restart(tmp_path, monkeypatch):
    now = [1000.0]
    checks = []
    monkeypatch.setattr(health.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(health.time, "time", lambda: now[0])
    monkeypatch.setattr(health, "collect", lambda _: sample(int(now[0])))
    monkeypatch.setattr(health, "record", lambda _, data: checks.append(data["at"]))
    health.save_observer_settings(tmp_path, False, 180)

    def advance(seconds):
        before = now[0]
        now[0] += seconds
        if before < 1020 <= now[0]:
            health.save_observer_settings(tmp_path, True, 180)
        if before < 1230 <= now[0]:
            health.save_observer_settings(tmp_path, False, 180)
        if now[0] > 1400:
            raise KeyboardInterrupt

    monkeypatch.setattr(health.time, "sleep", advance)
    with pytest.raises(KeyboardInterrupt):
        health.run_observer(tmp_path)
    assert checks == [1020, 1200]


def test_invalid_monitor_settings_stop_reading_as_live(tmp_path):
    (tmp_path/health.SETTINGS_NAME).write_text('{"enabled": "false"}')
    assert health.snapshot(tmp_path)["alerts"] == ["monitor_settings"]
    new = health.save_observer_settings(tmp_path, True, 60)
    assert health.observer_settings(tmp_path) == new


def test_monitoring_root_is_bound_to_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_CONTROL", str(tmp_path))
    assert health.monitoring_root("test", False) == tmp_path
    assert health.monitoring_root("production", False) is None
    deployment = tmp_path / "deployment.json"
    deployment.write_text(json.dumps({"workspace": "production", "public": [3100, 8100]}))
    assert health.monitoring_root("production", False) == tmp_path
    assert health.monitoring_root("production", True) is None
    assert health.monitoring_root("test", False) is None
    deployment.write_text("invalid")
    assert health.monitoring_root("production", False) is None


def test_offline_scraper_does_not_imply_cache_failure():
    reading = sample(30)
    reading["ports"]["scraper"] = {"ok": False, "ms": None}
    assert health.alarms(reading) == ["scraper"]
    reading["redis"] = False
    assert "cache" in health.alarms(reading)
    reading["redis"] = True
    reading["ports"]["scraper"] = {"ok": True, "ms": 10, "cache": False}
    assert health.alarms(reading) == ["cache"]
