#!/usr/bin/env python3
"""Verify a source snapshot without using personal data or rebuilding the live app.

Usage: python3 scripts/verify_local.py [--suite backend|scraper|recovery|journey|frontend] ...
Python suites deny network access. All generated files and logs stay in a fresh
temporary directory. Existing virtual environments/node_modules are reused;
this verifies the current checkout, not a clean dependency installation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).absolute().parents[1]
IGNORE = shutil.ignore_patterns(
    "__pycache__", ".pytest_cache", "*.pyc", ".env", ".env.*", "*.log",
    "node_modules", ".next", "*.tsbuildinfo", ".git",
)

PYTHON_RUNNER = '''import os, socket, sys
from pathlib import Path
work = Path(sys.argv[1])
os.chdir(work)
sys.path.insert(0, str(work))
original_connect = socket.socket.connect
original_connect_ex = socket.socket.connect_ex
original_getaddrinfo = socket.getaddrinfo
def denied_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        raise OSError("Network disabled by ProductScout isolated verifier")
    return original_connect(self, address)
def denied_connect_ex(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        raise OSError("Network disabled by ProductScout isolated verifier")
    return original_connect_ex(self, address)
def local_getaddrinfo(host, *args, **kwargs):
    if host not in (None, "localhost", "127.0.0.1", "::1", b"localhost", b"127.0.0.1", b"::1"):
        raise OSError("DNS disabled by ProductScout isolated verifier")
    return original_getaddrinfo(host, *args, **kwargs)
socket.socket.connect = denied_connect
socket.socket.connect_ex = denied_connect_ex
socket.getaddrinfo = local_getaddrinfo
import pytest
sys.exit(pytest.main(["tests", "-q", "--disable-warnings"]))
'''


def git_head(path: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def copy_item(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, destination, ignore=IGNORE)
    elif source.is_file():
        shutil.copy2(source, destination)


def environment(work: Path) -> dict[str, str]:
    # Keep the user's HOME unchanged; never inherit application credentials.
    allowed = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "SYSTEMROOT")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update({
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "NEXT_TELEMETRY_DISABLED": "1",
        "ENABLE_EXTERNAL_MARKET_SIGNALS": "false",
        "GOOGLE_PATENTS_BIGQUERY_ENABLED": "false",
        "DATABASE_URL": "sqlite+aiosqlite:///" + str(work / "test.db"),
        "SELECTION_DB_PATH": str(work / "selection.sqlite3"),
        "DECISION_RUN_LOG_PATH": str(work / "decisions.jsonl"),
    })
    return env


def snapshot_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file() or "node_modules" in path.parts:
            continue
        digest.update(str(path.relative_to(folder)).encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def python_for(repo: Path, backend: bool = False) -> str:
    base = repo / "backend" if backend else repo
    for directory in ("venv", ".venv"):
        executable = base / directory / "bin" / "python"
        if executable.exists():
            # Do not resolve the symlink: Python must retain its virtualenv.
            return str(executable)
    return sys.executable


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", action="append", choices=("backend", "scraper", "recovery", "journey", "frontend"))
    parser.add_argument("--scraper-root", type=Path, default=ROOT.parent / "1688-scraper")
    parser.add_argument("--backend-url", default="http://127.0.0.1:8000", help="Backend rewrite target for an isolated frontend preview")
    parser.add_argument("--keep-workspace", action="store_true", help="Retain the isolated source and build for debugging")
    args = parser.parse_args()
    suites = list(dict.fromkeys(args.suite or ["backend", "scraper", "recovery", "journey", "frontend"]))
    workspace = Path(tempfile.mkdtemp(prefix="productscout-verify-"))
    runner = workspace / "run_offline.py"
    runner.write_text(PYTHON_RUNNER, encoding="utf-8")
    report = {
        "workspace": str(workspace), "started_at": time.time(),
        "head": git_head(ROOT), "suites": [],
        "scope": "isolated source snapshot with existing installed dependencies",
    }
    print("Isolated verification: " + str(workspace), flush=True)
    for suite in suites:
        started = time.monotonic()
        entry = {"suite": suite, "status": "failed"}
        log = workspace / (suite + ".log")
        entry["log"] = str(log)
        try:
            if suite == "backend":
                target = workspace / "product-scout" / "backend"
                for name in ("app", "tests", "pytest.ini"):
                    copy_item(ROOT / "backend" / name, target / name)
                for name in ("workbench_backup.py", "opportunity_backup_validation.py"):
                    copy_item(ROOT / "scripts" / name, target / "support_scripts" / name)
                copy_item(ROOT / "scripts/install_observer.py", target.parent / "scripts/install_observer.py")
                copy_item(ROOT / "VERSION", target.parent / "VERSION")
                command = [python_for(ROOT, backend=True), str(runner), str(target)]
            elif suite == "recovery":
                target = workspace / "recovery"
                for name in ("scripts", "backend/app", "VERSION", "run.sh"):
                    copy_item(ROOT / name, target / name)
                command = [python_for(ROOT, backend=True), "-m", "pytest", "scripts/tests", "-q"]
            elif suite == "scraper":
                source = args.scraper_root.absolute()
                if not (source / "app").is_dir():
                    raise FileNotFoundError("Scraper checkout not found: " + str(source))
                target = workspace / "1688-scraper"
                for name in ("app", "tests", "pytest.ini", "pyproject.toml"):
                    copy_item(source / name, target / name)
                entry["head"] = git_head(source)
                command = [python_for(source), str(runner), str(target)]
            else:
                target = workspace / suite / "frontend"
                dependencies = ROOT / "frontend" / "node_modules"
                if not dependencies.is_dir():
                    raise FileNotFoundError("Install frontend dependencies with npm ci first")
                copy_item(ROOT / "frontend", target)
                (target / "node_modules").symlink_to(dependencies, target_is_directory=True)
                command = ["npm", "run", "test:journey" if suite == "journey" else "build"]
            entry["source_sha256"] = snapshot_digest(target)
            entry["command"] = command
            print("Running " + suite + " ...", flush=True)
            run_env = environment(workspace)
            if suite == "frontend":
                run_env["BACKEND_INTERNAL_URL"] = args.backend_url
                entry["backend_url"] = args.backend_url
            with log.open("w", encoding="utf-8") as output:
                result = subprocess.run(command, cwd=target, env=run_env, stdout=output, stderr=subprocess.STDOUT)
            entry["returncode"] = result.returncode
            entry["status"] = "passed" if result.returncode == 0 else "failed"
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            entry["summary"] = lines[-12:]
            print("\n".join(lines[-12:]), flush=True)
        except (OSError, subprocess.SubprocessError) as exc:
            entry["error"] = str(exc)
            print(suite + ": " + str(exc), flush=True)
        entry["duration_seconds"] = round(time.monotonic() - started, 2)
        report["suites"].append(entry)
        (workspace / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    passed = all(item["status"] == "passed" for item in report["suites"])
    if not args.keep_workspace:
        # Only clean our own mkdtemp, never follow the linked virtualenv or node_modules.
        for item in workspace.iterdir():
            if item.name == "summary.json" or (item.is_file() and item.suffix == ".log"):
                continue
            if item.is_symlink() or item.is_file():
                item.unlink()
            elif item.is_dir():
                shutil.rmtree(item)
        report["temporary_files_removed"] = True
        (workspace / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Verification " + ("passed" if passed else "failed") + "; report: " + str(workspace / "summary.json"), flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
