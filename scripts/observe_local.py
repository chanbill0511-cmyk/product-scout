"""Bounded, read-only HTTP soak check for an existing local ProductScout stack."""
import argparse
import os
import concurrent.futures
import json
import math
import time
from urllib.request import build_opener, ProxyHandler

EXPECTED = os.environ.get("PRODUCTSCOUT_EXPECTED_WORKSPACE", "test")
SHIFT = 100 if EXPECTED == "production" else 0
URLS = {3000+SHIFT: "api/v1/auth/status", 8000+SHIFT: "ready", 8002+SHIFT: "api/v1/health"}


def check(port):
    started = time.monotonic()
    try:
        with build_opener(ProxyHandler({})).open(
            f"http://127.0.0.1:{port}/{URLS[port]}", timeout=4
        ) as response:
            body = json.load(response)
        if port == 3000+SHIFT:
            ok = body["data"]["initialized"] is True and response.headers.get("X-Workspace-Scope") == EXPECTED
        elif port == 8000+SHIFT:
            ok = body["status"] == "ok" and body["workspace"] == EXPECTED
        else:
            ok = body["status"] == "ok" and body["cache_connected"] is True
        status = "ok" if ok else "not_ready"
    except Exception as exc:
        status = type(exc).__name__
    return port, status, round((time.monotonic() - started) * 1000)


def percentile(histogram, fraction):
    target = math.ceil(sum(histogram.values()) * fraction)
    for ms, count in sorted(histogram.items()):
        target -= count
        if target <= 0:
            return ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--interval", type=int, default=5)
    args = parser.parse_args()
    if args.interval < 1 or args.seconds < args.interval:
        parser.error("Require seconds >= interval >= 1")
    start = time.monotonic()
    results = {p: {"samples": 0, "failed": 0} for p in URLS}
    histograms = {p: {} for p in URLS}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        while time.monotonic() - start < args.seconds:
            tick = time.monotonic()
            for port, status, ms in pool.map(check, URLS):
                row = results[port]
                row["samples"] += 1
                if status != "ok":
                    row["failed"] += 1
                    row["last_failure"] = [round(time.monotonic()-start, 1), status]
                else:
                    hist = histograms[port]
                    hist[ms] = hist.get(ms, 0) + 1
            time.sleep(max(0, min(start + args.seconds, tick + args.interval) - time.monotonic()))
    for port, row in results.items():
        row["p95_success_ms"] = percentile(histograms[port], .95)
    print(json.dumps({"elapsed_seconds": round(time.monotonic()-start, 2), "ports": results}))
    return int(any(row["failed"] or not row["samples"] for row in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
