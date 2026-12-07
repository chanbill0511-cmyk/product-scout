"""Loopback blue/green control. All state belongs to one private launchd deployment."""
import asyncio
from contextlib import asynccontextmanager, contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
from urllib.error import HTTPError
from http.client import HTTPException

ROOT = Path(os.environ.get("SCOUT_CONTROL", Path.home()/".productscout-rolling"))
SLOTS = ("blue", "green")


def other(name):
    if name not in SLOTS:
        raise ValueError("Unknown slot")
    return SLOTS[1-SLOTS.index(name)]


def save(name, text):
    tmp = ROOT / f".{name}-{os.getpid()}"
    with tmp.open("w") as output:
        output.write(text)
        output.flush()
        os.fsync(output.fileno())
    tmp.replace(ROOT/name)


@contextmanager
def exclusive(name):
    with (ROOT/name).open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def config():
    return json.loads((ROOT/"deployment.json").read_text())


def active():
    return (ROOT/"active").read_text().strip()


def get(port, path):
    with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}{path}", timeout=2) as r:
        return r.read(), r.headers


def healthy(slot, *, public=False):
    try:
        cfg = config()
        meta = cfg[slot]
        expected = cfg.get("workspace", "test")
        if expected not in ("test", "production"):
            return False
        web, api = cfg["public"] if public else meta["ports"]
        ready, headers = get(api, "/ready")
        status = json.loads(ready)
        if (status.get("version") != meta["version"] or status.get("status") != "ok"
                or status.get("workspace") != expected or headers.get("X-Workspace-Scope") != expected):
            return False
        if not json.loads(get(api, "/api/v1/auth/status")[0])["data"]["initialized"]:
            return False
        if not json.loads(get(web, "/api/v1/auth/status")[0])["data"]["initialized"]:
            return False
        try:
            get(web, "/api/v1/candidates")
            return False
        except HTTPError as exc:
            if exc.code != 401 or exc.headers.get("X-Workspace-Scope") != expected:
                return False
        html, _ = get(web, "/opportunities")
        return bool(meta["build"]) and meta["build"].encode() in html
    except (OSError, ValueError, KeyError, TypeError, EOFError, HTTPException):
        return False


def routing(cfg, slot):
    """Only reads may fail over automatically. Never replay mutations."""
    web, api = cfg[slot]["ports"]
    old_web, old_api = cfg[other(slot)]["ports"]
    front, back = cfg["public"]
    return f"""
worker_processes 1;
worker_rlimit_nofile 4096;
worker_shutdown_timeout 300s;
pid "{ROOT}/nginx.pid";
error_log "{ROOT}/proxy.log" warn;
events {{ worker_connections 2048; }}
http {{
    access_log off;
    server_tokens off;
    client_max_body_size 0;
    client_body_temp_path "{ROOT}/body";
    proxy_temp_path "{ROOT}/temp";
    fastcgi_temp_path "{ROOT}/fastcgi";
    uwsgi_temp_path "{ROOT}/uwsgi";
    scgi_temp_path "{ROOT}/scgi";
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header Connection "";
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_buffering off;
    proxy_request_buffering off;
    proxy_connect_timeout 2s;
    proxy_read_timeout 3600s;
    proxy_next_upstream error timeout http_502 http_503 http_504;
    proxy_next_upstream_tries 2;
    upstream web_read {{ server 127.0.0.1:{web} fail_timeout=2s; server 127.0.0.1:{old_web} backup; }}
    upstream api_read {{ server 127.0.0.1:{api} fail_timeout=2s; server 127.0.0.1:{old_api} backup; }}
    map $request_method $web_target {{ default 127.0.0.1:{web}; GET web_read; HEAD web_read; }}
    map $request_method $api_target {{ default 127.0.0.1:{api}; GET api_read; HEAD api_read; }}
    server {{
        listen 127.0.0.1:{front};
        location /api/ {{ proxy_pass http://$api_target; }}
        location /_next/static/ {{
            proxy_intercept_errors on;
            error_page 404 = @previous;
            proxy_pass http://$web_target;
        }}
        location @previous {{ proxy_pass http://127.0.0.1:{old_web}; }}
        location / {{ proxy_pass http://$web_target; }}
    }}
    server {{ listen 127.0.0.1:{back}; location / {{ proxy_pass http://$api_target; }} }}
}}
"""


def render(slot):
    cfg = config()
    body = routing(cfg, slot)
    save("candidate.conf", body)
    subprocess.run([cfg["nginx"], "-e", "stderr", "-p", str(ROOT)+"/", "-t", "-c", str(ROOT/"candidate.conf")],
                   check=True, timeout=10)
    return body


def reload_proxy(body):
    save("nginx.conf", body)
    binary = config()["nginx"]
    subprocess.run([binary, "-e", "stderr", "-p", str(ROOT)+"/", "-c", str(ROOT/"nginx.conf"), "-s", "reload"],
                   check=True, timeout=10)


def event(kind, slot):
    with (ROOT/"events.jsonl").open("a") as f:
        print(json.dumps({"time": time.time(), "action": kind, "slot": slot}), file=f, flush=True)


def read_state(name):
    try:
        return json.loads((ROOT/name).read_text())
    except FileNotFoundError:
        return {}


def heartbeat():
    try:
        record = read_state("worker.json")
        if record["slot"] in SLOTS and 0 <= time.time()-record["stamp"] <= 30:
            return record["slot"]
    except (ValueError, TypeError, KeyError):
        pass
    return None


def draining(slot):
    """Old workers can stop ticking while their lifespan drains the inbox."""
    with (ROOT/"worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                return read_state("worker.json").get("slot") == other(slot)
            except (ValueError, AttributeError):
                return False
    return False


def worker_failed(slot, state):
    # Called under publish.lock. Only compare against a known working baseline.
    if state.get("observe") != slot:
        return False
    prior = state.copy()
    now = time.time()
    if draining(slot):
        state.pop("missing", None)
    elif now >= state.get("until", float("inf")):
        state.pop("observe")
        state.pop("missing", None)
        state.pop("until")
    else:
        state.setdefault("until", now + 600)
        if heartbeat() == slot:
            state.pop("missing", None)
        else:
            state.setdefault("missing", now)
    if state != prior:
        save("guard.json", json.dumps(state))
    return now - state.get("missing", now) >= 90


def recover_switch():
    raw = (ROOT/"transition").read_text().strip()
    tx = {"old": raw} if raw in SLOTS else json.loads(raw)
    old = tx["old"]
    new = other(old)
    # active is the commit point. Never displace a healthy committed version,
    # or restore an unhealthy predecessor when only the candidate survived.
    if (active() == new or not healthy(old)) and healthy(new):
        target = new
    elif healthy(old):
        target = old
    else:
        raise RuntimeError("Neither slot ready for recovery")
    reload_proxy(render(target))
    for _ in range(20):
        time.sleep(.25)
        if healthy(target, public=True) and healthy(target):
            if "before" in tx:
                save("guard.json", json.dumps(tx["before" if target == old else "after"]))
            save("active", target)
            (ROOT/"transition").unlink()
            event("interrupted-switch-reverted" if target == old else "interrupted-switch-completed", target)
            return
    raise RuntimeError("Recovered route not verified")


def switch(slot, *, automatic=False, worker=False):
    with exclusive("publish.lock"):
        old = active()
        if slot != other(old):
            raise RuntimeError("Expected the inactive slot")
        if (ROOT/"transition").exists() or (ROOT/"staging.json").exists():
            raise RuntimeError("Unfinished deployment")
        before = read_state("guard.json")
        if automatic and (before.get("blocked") == slot or
                          (not worker and healthy(old)) or
                          (worker and not worker_failed(old, before))):
            return
        if not all(healthy(slot) for _ in range(3)):
            event("rejected", slot)
            raise RuntimeError("Candidate failed direct checks")
        previous = (ROOT/"nginx.conf").read_text()
        candidate = render(slot)
        if worker and (heartbeat() == old or draining(old)):
            return
        after = {"blocked": old} if automatic else ({"observe": slot} if heartbeat() == old else {})
        # A failed automatic public probe must not trigger another reload loop.
        reverted = dict(before, blocked=slot) if automatic else before
        save("transition", json.dumps(dict(old=old, before=reverted, after=after)))
        try:
            reload_proxy(candidate)
            passed = 0
            for _ in range(20):
                time.sleep(.25)
                passed = passed+1 if healthy(slot, public=True) and healthy(slot) else 0
                if passed >= 3:
                    save("guard.json", json.dumps(after))
                    save("active", slot)
                    break
            else:
                raise RuntimeError("Public checks failed")
        except BaseException:
            reload_proxy(previous)
            save("guard.json", json.dumps(reverted))
            save("active", old)
            (ROOT/"transition").unlink(missing_ok=True)
            event("reverted", old)
            raise
        (ROOT/"transition").unlink()
        event("worker-rollback" if worker else "automatic-rollback" if automatic else "activated", slot)


def guard_tick(previous, failures):
    with exclusive("publish.lock"):
        if (ROOT/"staging.json").exists():
            from rolling_stage import recover_stage
            recover_stage()
        if (ROOT/"transition").exists():
            recover_switch()
        slot = active()
        state = read_state("guard.json")
        worker = worker_failed(slot, state)
    failures = 0 if healthy(slot) else (failures if previous == slot else 0) + 1
    if (failures >= 3 or worker) and state.get("blocked") != other(slot):
        switch(other(slot), automatic=True, worker=worker and failures < 3)
        failures = 0
    return slot, failures


def watch():
    failures = 0
    previous = None
    while True:
        try:
            previous, failures = guard_tick(previous, failures)
        except Exception as exc:
            print("Guard:", type(exc).__name__, flush=True)
            time.sleep(4)
        time.sleep(2)


def load(slot):
    cfg = config()
    source = Path(cfg[slot]["source"])
    os.environ["PRODUCTSCOUT_EXPECTED_WORKSPACE"] = cfg.get("workspace", "test")
    os.chdir(source/"backend")
    sys.path.insert(0, os.getcwd())
    from app.main import app
    return app


def api(slot):
    import uvicorn
    app = load(slot)
    from app.core.database import init_db, engine
    from app.core.cache import cache

    @asynccontextmanager
    async def web_lifespan(_app):
        await init_db()
        try:
            yield
        finally:
            await cache.close()
            await engine.dispose()

    app.router.lifespan_context = web_lifespan
    uvicorn.run(app, host="127.0.0.1", port=config()[slot]["ports"][1], access_log=False)


async def jobs():
    slot = active()
    app = load(slot)
    from app.main import lifespan
    from app.services.amazon_refresh_jobs import amazon_refresh_jobs
    from app.services.amazon_report_inbox import report_inbox
    from app.services.cloud_review_reports import cloud_review_reports
    from app.services.integration_runtime_service import external_calls_disabled
    if external_calls_disabled():
        raise RuntimeError("Restored sessions cannot own the scheduler")
    with exclusive("worker.lock"):
        save("worker.json", json.dumps(dict(slot=slot, pid=os.getpid(), stamp=0)))
        async with lifespan(app):
            while True:
                runners = (amazon_refresh_jobs._runner, report_inbox.task, cloud_review_reports.worker)
                if any(t is None or t.done() for t in runners):
                    raise RuntimeError("Background worker lease unavailable")
                save("worker.json", json.dumps(dict(slot=slot, pid=os.getpid(), stamp=time.time())))
                if slot != active() and amazon_refresh_jobs._active is None:
                    # The inbox drains its current import on stop. Let cloud work
                    # finish before transferring ownership to the next process.
                    with cloud_review_reports.db.read() as tx:
                        busy = any(row.payload.get("status") == "running"
                                   for row in tx.list("cloud_review_jobs"))
                    if not busy:
                        break
                await asyncio.sleep(3)


if __name__ == "__main__":
    os.umask(0o077)
    cmd, *args = sys.argv[1:]
    if cmd == "api":
        api(*args)
    elif cmd == "worker":
        asyncio.run(jobs())
    elif cmd == "watch":
        watch()
    elif cmd == "activate":
        switch(*args)
    elif cmd == "prepare":
        if not healthy(active()):
            raise SystemExit("Initial slot is not ready")
        save("nginx.conf", render(active()))
    elif cmd == "check":
        print({slot: healthy(slot) for slot in SLOTS}, active(), healthy(active(), public=True))
        print(json.dumps(dict(worker=heartbeat(), guard=read_state("guard.json"),
                              staging=(ROOT/"staging.json").exists(), switching=(ROOT/"transition").exists())))
    else:
        raise SystemExit("Use api, worker, watch, prepare, activate or check")
