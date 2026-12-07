"""Prepare a private pair of loopback slots. This command never stops the public stack."""
from pathlib import Path
import argparse
import json
import os
import plistlib
import shutil
import subprocess
import sys

from rolling import ROOT, SLOTS, save


def prepare(args):
    ROOT.mkdir(mode=0o700, exist_ok=True)
    if ROOT.is_symlink() or ROOT.stat().st_mode & 0o077 or ROOT.stat().st_uid != os.getuid():
        raise SystemExit("Control directory must be private")
    if (ROOT/"deployment.json").exists():
        raise SystemExit("Already prepared. Replace only the inactive slot.")
    env = plistlib.loads(args.legacy.read_bytes())["EnvironmentVariables"]
    if not env.get("DATABASE_URL", "").startswith("sqlite+aiosqlite:////"):
        raise SystemExit("Expected the existing local account database")
    env.update(SCOUT_CONTROL=str(ROOT), PYTHONDONTWRITEBYTECODE="1", NEXT_TELEMETRY_DISABLED="1")
    controller = ROOT/"rolling.py"
    for script in ("rolling.py", "rolling_stage.py"):
        shutil.copyfile(Path(__file__).with_name(script), ROOT/script)
    python = sys.executable
    nginx, node = shutil.which("nginx"), shutil.which("node")
    if not nginx or not node:
        raise SystemExit("nginx and node are required")
    scope = getattr(args, "workspace", "test")
    offset = 100 if scope == "production" else 0
    prefix = "com.productscout.production" if offset else "com.productscout"
    env["PRODUCTSCOUT_EXPECTED_WORKSPACE"] = scope
    if offset:
        root = args.store.resolve(strict=True)
        if not (root/"backend/data/workspace.binding").is_file():
            raise SystemExit("Initialize a separate production store first")
        for slot in SLOTS:
            for rel in ("backend/data","backend/.env","data"):
                if not (getattr(args,slot)/rel).samefile(root/rel):
                    raise SystemExit("Release does not use the production store")
        from urllib.parse import urlsplit, urlunsplit
        redis = urlsplit(env["REDIS_URL"])
        if redis.scheme != "unix" or redis.query != "db=0":
            raise SystemExit("Use the private ProductScout Redis socket")
        for key in list(env):
            if key not in {"PATH","NEXT_TELEMETRY_DISABLED","SCOUT_CONTROL","PYTHONDONTWRITEBYTECODE","PRODUCTSCOUT_LAUNCHD","PRODUCTSCOUT_EXPECTED_WORKSPACE"}:
                env.pop(key)
        env.update(DATABASE_URL="sqlite+aiosqlite:///"+str(root/"backend/product_scout.db"),
                   REDIS_URL=urlunsplit(redis._replace(query="db=5")), S1688_REDIS_URL=urlunsplit(redis._replace(query="db=6")),
                   S1688_SCRAPER_URL="http://127.0.0.1:8102", S1688_CRAWL_DB_PATH=str(root/"scraper.sqlite3"),
                   PRODUCTSCOUT_SCRAPER_ROOT=str(args.scraper_root.resolve(strict=True)),
                   CORS_ORIGINS=json.dumps(["http://127.0.0.1:3100","http://localhost:3100"]))
    cfg = {"nginx": nginx, "public": [3000+offset,8000+offset], "workspace": scope}

    def agent(name, command, cwd=ROOT):
        label = prefix + "." + name
        body = dict(Label=label, ProgramArguments=list(map(str, command)), RunAtLoad=True,
                    KeepAlive=True, WorkingDirectory=str(cwd), EnvironmentVariables=env,
                    ThrottleInterval=3, Umask=0o077, ExitTimeOut=60,
                    StandardOutPath=str(ROOT/(name+".out")), StandardErrorPath=str(ROOT/(name+".err")))
        save(label+".plist", plistlib.dumps(body).decode())

    for i, slot in enumerate(SLOTS, 1):
        source = getattr(args, slot).resolve(strict=True)
        frontend = source/"frontend"
        if not (source/"backend/app/main.py").exists():
            raise SystemExit("Missing backend")
        cfg[slot] = {"source": str(source), "ports": [13000+offset+i,18000+offset+i],
                     "version": (source/"VERSION").read_text().strip(),
                     "build": (frontend/".next/BUILD_ID").read_text().strip()}
        agent(slot+".api", [python, controller, "api", slot], source/"backend")
        agent(slot+".web", [node, frontend/"node_modules/next/dist/bin/next", "start",
                           "--hostname","127.0.0.1","--port",13000+offset+i], frontend)
    agent("gateway", [nginx, "-e", "stderr", "-p", str(ROOT)+"/", "-c", ROOT/"nginx.conf", "-g", "daemon off;"])
    agent("guard", [python, controller, "watch"])
    agent("jobs", [python, controller, "worker"])
    save("active", "blue")
    save("deployment.json", json.dumps(cfg, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("legacy", *SLOTS):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--workspace", choices=("test","production"), default="test")
    parser.add_argument("--store", type=Path)
    parser.add_argument("--scraper-root", type=Path)
    args = parser.parse_args()
    if args.workspace == "production" and not (args.store and args.scraper_root):
        parser.error("production needs --store and --scraper-root")
    prepare(args)
