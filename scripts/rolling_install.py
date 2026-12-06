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
    cfg = {"nginx": nginx, "public": [3000,8000]}

    def agent(name, command, cwd=ROOT):
        label = "com.productscout." + name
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
        cfg[slot] = {"source": str(source), "ports": [13000+i,18000+i],
                     "version": (source/"VERSION").read_text().strip(),
                     "build": (frontend/".next/BUILD_ID").read_text().strip()}
        agent(slot+".api", [python, controller, "api", slot], source/"backend")
        agent(slot+".web", [node, frontend/"node_modules/next/dist/bin/next", "start",
                           "--hostname","127.0.0.1","--port",13000+i], frontend)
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
    prepare(parser.parse_args())
