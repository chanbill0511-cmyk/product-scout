"""Local health history. No product content, credentials, or request bodies are logged."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
from urllib.request import build_opener, ProxyHandler
from uuid import uuid4

INTERVAL = 30
MAX_GAP = 2 * INTERVAL + 5
INTERVAL_OPTIONS = (30, 60, 180, 300)
SETTINGS_NAME = "observer-settings.json"
DEFAULT_SETTINGS = dict(enabled=True, interval_seconds=INTERVAL, generation="", changed_at=0)
RETENTION = 7 * 86400
EXPECTED_SCOPE = os.environ.get("PRODUCTSCOUT_EXPECTED_WORKSPACE", "test")
_OFFSET = 100 if EXPECTED_SCOPE == "production" else 0
PORTS = {"web": (3000 + _OFFSET, "api/v1/auth/status"), "api": (8000 + _OFFSET, "ready"), "scraper": (8002 + _OFFSET, "api/v1/health")}


def monitoring_root(scope, disabled):
    """Resolve the sampler only for its own workspace, including legacy test installs."""
    folder = os.getenv("SCOUT_CONTROL")
    if disabled or not folder or scope not in ("production", "test"):
        return None
    root = Path(folder)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        return None
    deployment = root / "deployment.json"
    try:
        config = json.loads(deployment.read_text()) if deployment.exists() else {}
        if not isinstance(config, dict) or config.get("workspace", "test") != scope:
            return None
        if scope == "production" and config.get("public") != [3100, 8100]:
            return None
    except (OSError, ValueError):
        return None
    return root


def observer_settings(root):
    try:
        config = json.loads((root/SETTINGS_NAME).read_text())
    except FileNotFoundError:
        return DEFAULT_SETTINGS.copy()
    if (not isinstance(config, dict) or type(config.get("enabled")) is not bool
            or type(config.get("interval_seconds")) is not int
            or config["interval_seconds"] not in INTERVAL_OPTIONS
            or not isinstance(config.get("generation"), str) or not config["generation"]
            or type(config.get("changed_at")) is not int):
        raise ValueError("Invalid observer settings")
    return config


def save_observer_settings(root, enabled, interval_seconds):
    try:
        current = observer_settings(root)
    except ValueError:
        current = None
    if current and (current["enabled"], current["interval_seconds"]) == (enabled, interval_seconds):
        return current
    config = dict(enabled=enabled, interval_seconds=interval_seconds,
                  generation=uuid4().hex, changed_at=int(time.time()))
    with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as file:
        pending = Path(file.name)
        try:
            json.dump(config, file)
            file.flush()
            os.fsync(file.fileno())
            pending.replace(root/SETTINGS_NAME)
        finally:
            pending.unlink(missing_ok=True)
    return config


def public_settings(config):
    return dict(enabled=config["enabled"], interval_seconds=config["interval_seconds"],
                interval_options=INTERVAL_OPTIONS, acceptance_interval_seconds=INTERVAL)


def probe(name):
    port, route = PORTS[name]
    start = time.monotonic()
    try:
        with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}/{route}", timeout=3) as r:
            data = json.load(r)
            if name == "web":
                ok = data["data"]["initialized"] is True and r.headers.get("X-Workspace-Scope") == EXPECTED_SCOPE
            elif name == "api":
                ok = data["status"] == "ok" and data["workspace"] == EXPECTED_SCOPE
            else:
                ok = data["status"] == "ok"
        return {"ok": ok, "ms": round((time.monotonic()-start)*1000, 1),
                "version": data.get("version"), "cache": data.get("cache_connected")}
    except Exception:
        return {"ok": False, "ms": None}


def frontend_ready(port, build):
    if type(port) is not int or not 1 <= port <= 65535 or not build:
        return False
    try:
        with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}/opportunities", timeout=3) as r:
            return build.encode() in r.read(2_000_000)
    except Exception:
        return False


def collect(root):
    with ThreadPoolExecutor(3) as pool:
        ports = dict(zip(PORTS, pool.map(probe, PORTS)))
    try:
        free = round(shutil.disk_usage(root).free/2**30, 2)
    except OSError:
        free = None
    data = dict(at=int(time.time()), ports=ports, disk_gib=free,
                worker_age=None, rss_mb=None, queued=None, running=None, redis=False, slot=None,
                deployment_ok=False, standby=False, frontend=False, standby_web=False)
    try:
        slot = (root/"active").read_text().strip()
        cfg = json.loads((root/"deployment.json").read_text())
        if slot not in ("blue", "green"):
            raise ValueError("Unknown active slot")
        meta = cfg[slot]
        data["slot"] = slot
        data["deployment_ok"] = bool(meta["version"] and ports["api"].get("version") == meta["version"])
        data["frontend"] = frontend_ready(PORTS["web"][0], meta.get("build"))
        other = cfg["green" if slot == "blue" else "blue"]
        data["standby_web"] = frontend_ready(other["ports"][0], other.get("build"))
        port = other["ports"][1]
        if (type(port) is not int or not 1 <= port <= 65535 or
                port in (meta["ports"][1], PORTS["api"][0]) or not other["version"]):
            raise ValueError("Invalid standby endpoint")
        with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}/ready", timeout=2) as r:
            standby = json.load(r)
            data["standby"] = (standby.get("status") == "ok" and standby.get("workspace") == EXPECTED_SCOPE
                               and standby.get("version") == other["version"])
    except Exception:
        pass
    try:
        worker = json.loads((root/"worker.json").read_text())
        if worker["slot"] == data["slot"] and worker["stamp"] <= time.time()+2:
            data["worker_age"] = max(0, int(time.time()-worker["stamp"]))
            data["rss_mb"] = round(int(subprocess.check_output(
                ["ps","-o","rss=","-p",str(int(worker["pid"]))], timeout=2))/1024, 1)
    except Exception:
        pass
    try:
        import redis
        with redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=.4,
                                  socket_connect_timeout=.4) as client:
            data["redis"] = bool(client.ping())
    except Exception:
        pass
    try:
        db = (Path(meta["source"])/"backend/data/selection.sqlite3").resolve()
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=1)) as conn:
            counts = {}
            for status in ("queued","running"):
                counts[status] = conn.execute("""SELECT count(*) FROM documents
                    WHERE namespace IN ('amazon_refresh_jobs','opportunity_research_jobs','opportunity_discovery_jobs')
                    AND json_extract(payload,'$.status')=? AND json_type(payload,'$._trashed_at') IS NULL""",
                    (status,)).fetchone()[0]
            data.update(counts)
    except Exception:
        pass
    return data


def alarms(data):
    issues = []
    for key, port in data["ports"].items():
        if not port["ok"]:
            issues.append(key)
        elif port["ms"] > 1000:
            issues.append(key+"_slow")
    scraper = data["ports"]["scraper"]
    if not data["redis"] or (scraper["ok"] and scraper.get("cache") is False):
        issues.append("cache")
    if data["worker_age"] is None or data["worker_age"] > 30 or data["rss_mb"] is None:
        issues.append("worker")
    elif data["rss_mb"] >= 1536:
        issues.append("memory")
    if data["disk_gib"] is None or data["disk_gib"] < 8:
        issues.append("disk")
    if data["queued"] is None or data["running"] is None:
        issues.append("store")
    elif data["queued"] >= 10:
        issues.append("queue")
    if not data["deployment_ok"]:
        issues.append("version")
    if data.get("frontend") is False:
        issues.append("frontend")
    if data.get("standby_web") is False:
        issues.append("standby_web")
    if not data["standby"]:
        issues.append("standby")
    return sorted(issues)


def record(root, data):
    issues = alarms(data)
    stamp = data["at"]
    with closing(sqlite3.connect(root/"health.sqlite3", timeout=3)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS samples(at INTEGER PRIMARY KEY, data TEXT NOT NULL, faults INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY, code TEXT NOT NULL, opened INTEGER, closed INTEGER);
            CREATE UNIQUE INDEX IF NOT EXISTS open_issue ON incidents(code) WHERE closed IS NULL;
        """)
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("""SELECT at,json_extract(data,'$.observer_generation')
                                 FROM samples ORDER BY at DESC LIMIT 1""").fetchone()
        if previous is not None:
            previous_at, previous_generation = previous
            if stamp <= previous_at:
                return  # Duplicate or delayed deliveries must not rewrite incident history.
            max_gap = 2 * data.get("observer_interval", INTERVAL) + 5
            if previous_generation == data.get("observer_generation") and stamp - previous_at > max_gap:
                db.execute("INSERT INTO incidents(code,opened,closed) VALUES('monitor',?,?)",
                           (previous_at + max_gap + 1, stamp))
        db.execute("INSERT INTO samples VALUES(?,?,?)",(stamp,json.dumps(data),len(issues)))
        active = {r[0] for r in db.execute("SELECT code FROM incidents WHERE closed IS NULL")}
        for code in set(issues)-active:
            db.execute("INSERT INTO incidents(code,opened) VALUES(?,?)",(code,stamp))
        for code in active-set(issues):
            db.execute("UPDATE incidents SET closed=? WHERE code=? AND closed IS NULL",(stamp,code))
        db.execute("DELETE FROM samples WHERE at<?",(stamp-RETENTION,))
        db.execute("DELETE FROM incidents WHERE closed<?",(stamp-RETENTION,))


def window(rows, hours, now):
    duration = hours * 3600
    start = now - duration
    selected = [(t,n) for t,n in rows if start <= t <= now + 2]
    # Include the actual observation before the boundary. A synthetic sample at
    # start would hide outages spanning that boundary.
    anchor = next((r[0] for r in reversed(rows) if r[0] <= start), None)
    times = [anchor if anchor is not None else start] + [t for t,_ in selected] + [now]
    gap = max(b-a for a,b in zip(times,times[1:]))
    count = sum(n>0 for _,n in selected)
    sample_times = [t for t, _ in selected]
    if anchor is not None and anchor < start:
        sample_times.insert(0, anchor)
    max_sample_gap = max((b - a for a, b in zip(sample_times, sample_times[1:])), default=None)

    observed_since = None
    observed_seconds = 0
    if rows and -2 <= now - rows[-1][0] <= MAX_GAP:
        latest = rows[-1][0]
        observed_since = latest
        for stamp, _ in reversed(rows[:-1]):
            if observed_since - stamp > MAX_GAP:
                break
            observed_since = stamp
        observed_seconds = max(0, min(latest, now) - observed_since)
    # A tolerated delay until the next probe does not count toward the target.
    complete = anchor is not None and gap <= MAX_GAP and observed_seconds >= duration
    return dict(hours=hours, samples=len(selected), max_gap=gap, abnormal=count,
                state="incomplete" if not complete else "attention" if count else "passed",
                max_sample_gap=max_sample_gap, observed_since=observed_since,
                observed_seconds=observed_seconds,
                progress_pct=100 * min(observed_seconds, duration) / duration)


def snapshot(root, now=None):
    now = int(time.time()) if now is None else now
    missing = dict(latest=None, alerts=["monitor"], incidents=[], history=[], windows=[], events=[])
    if root is None:
        return missing
    try:
        config = observer_settings(root)
    except (OSError, ValueError):
        return dict(missing, alerts=["monitor_settings"])
    max_gap = 2 * config["interval_seconds"] + 5
    pending = not config["generation"] or now - config["changed_at"] > max_gap
    missing = dict(missing, monitoring=public_settings(config),
                   alerts=["monitor"] if config["enabled"] and pending else [])
    try:
        with closing(sqlite3.connect((root/"health.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            # Read the existing JSON payload so historical databases need no migration.
            rows = list(db.execute("""SELECT at,faults,json_extract(data,'$.ports.api.version'),
                                      json_extract(data,'$.observer_generation')
                                      FROM samples ORDER BY at DESC"""))
            recent = [json.loads(r[0]) for r in db.execute("SELECT data FROM samples ORDER BY at DESC LIMIT 60")][::-1]
            incidents = [dict(r) for r in db.execute("SELECT * FROM incidents ORDER BY closed IS NULL DESC, id DESC LIMIT 20")]
        if not recent:
            return missing
        latest = recent[-1]
        if latest["at"] != rows[0][0]:
            return missing
        if not config["enabled"] or (rows[0][3] or "") != config["generation"]:
            return dict(missing, incidents=incidents)
        alerts = alarms(latest)
        version = rows[0][2]
        current = []
        if isinstance(version, str) and version.strip():
            for stamp, faults, observed, generation in rows:
                if observed != version or (generation or "") != config["generation"]:
                    break
                current.append((stamp, faults))
            current.reverse()
        # A switch may already have happened since the most recent probe.
        if (root/"active").exists() or (root/"deployment.json").exists():
            try:
                slot = (root/"active").read_text().strip()
                expected = json.loads((root/"deployment.json").read_text())[slot]["version"]
                matches = slot == latest["slot"] and expected == version
            except (OSError, ValueError, KeyError, TypeError):
                matches = False
            if not matches:
                current.clear()
                if "version" not in alerts:
                    alerts.append("version")
        if not -2 <= now-latest["at"] <= max_gap:
            alerts.append("monitor")
        events = []
        try:
            with (root/"events.jsonl").open("rb") as stream:
                stream.seek(max(0,os.fstat(stream.fileno()).st_size-16384))
                for line in stream.readlines()[-10:]:
                    event = json.loads(line)
                    events.append({k:event[k] for k in ("time","action","slot")})
        except (OSError, ValueError, KeyError):
            pass
        return dict(latest=latest,alerts=alerts,incidents=incidents,monitoring=public_settings(config),
                    history=[{"at":r["at"], "ms":r["ports"]["api"]["ms"],"rss_mb":r["rss_mb"]} for r in recent],
                    windows=[dict(window(current,h,now), version=version,
                                  version_since=current[0][0] if current else None) for h in (24,72)]
                    if config["interval_seconds"] == INTERVAL else [],events=events[::-1])
    except (sqlite3.Error,OSError,ValueError,KeyError,TypeError,AttributeError,IndexError):
        return missing


def run_observer(directory):
    previous_config = None
    next_check = 0
    while True:
        try:
            config = observer_settings(directory)
            now = time.monotonic()
            if config != previous_config:
                previous_config = config
                next_check = now
            if config["enabled"] and now >= next_check:
                next_check = now + config["interval_seconds"]
                data = collect(directory)
                if config == observer_settings(directory):
                    data["observer_interval"] = config["interval_seconds"]
                    if config["generation"]:
                        data["observer_generation"] = config["generation"]
                    record(directory, data)
        except Exception as exc:
            print(type(exc).__name__, flush=True)
        time.sleep(max(0.1, min(2, next_check - time.monotonic()))
                   if previous_config and previous_config["enabled"] and next_check > time.monotonic()
                   else 2)


if __name__ == "__main__":
    os.umask(0o077)
    run_observer(Path(os.environ["SCOUT_CONTROL"]))
