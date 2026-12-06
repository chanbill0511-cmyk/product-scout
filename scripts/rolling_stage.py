"""Replace only the idle slot on an existing macOS deployment; do not switch traffic."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time

from rolling import ROOT, active, config, exclusive, healthy, other, save, event


def update_agents(slot, source):
    domain = f"gui/{os.getuid()}"
    directory = Path.home()/"Library/LaunchAgents"
    for kind, folder in (("api", "backend"), ("web", "frontend")):
        label = f"com.productscout.{slot}.{kind}"
        name = label+".plist"
        agent = directory/name
        body = plistlib.loads((ROOT/name).read_bytes())
        body["WorkingDirectory"] = str(source/folder)
        if kind == "web":
            body["ProgramArguments"][1] = str(source/"frontend/node_modules/next/dist/bin/next")
        if subprocess.run(["launchctl", "print", domain+"/"+label], capture_output=True).returncode == 0:
            subprocess.run(["launchctl", "bootout", domain+"/"+label], check=True, timeout=60)
        data = plistlib.dumps(body)
        save(name, data.decode())
        temp = agent.with_suffix(".staging")
        with temp.open("xb") as f:
            f.write(data)
        temp.replace(agent)
        for _ in range(40):
            result = subprocess.run(["launchctl", "bootstrap", domain, str(agent)], capture_output=True)
            if not result.returncode:
                break
            time.sleep(.25)
        else:
            raise RuntimeError("Cannot load "+label)
    for _ in range(60):
        if healthy(slot):
            return
        time.sleep(.5)
    raise RuntimeError("Standby failed version, build, workspace or authentication checks")


def stage(source):
    source = source.resolve(strict=True)
    with exclusive("publish.lock"):
        live = active()
        cfg = config()
        slot = other(live)
        prior = Path(cfg[slot]["source"])
        if (ROOT/"transition").exists() or not healthy(live, public=True) or not healthy(live):
            raise RuntimeError("Active version must be healthy and stable")
        if source in (prior, Path(cfg[live]["source"])):
            raise ValueError("Use a new immutable release directory")
        current = Path(cfg[live]["source"])
        for name in ("backend/data", "backend/.env", "data"):
            if not (source/name).samefile(current/name):
                raise ValueError("Unexpected data or configuration path: "+name)
        for name in ("backend/app/main.py","frontend/node_modules/next/dist/bin/next"):
            if not (source/name).is_file():
                raise ValueError("Incomplete release: "+name)
        original = json.dumps(cfg, indent=2)
        cfg[slot].update(source=str(source), version=(source/"VERSION").read_text().strip(),
                         build=(source/"frontend/.next/BUILD_ID").read_text().strip())
        try:
            save("deployment.json", json.dumps(cfg, indent=2))
            update_agents(slot, source)
        except BaseException:
            save("deployment.json", original)
            update_agents(slot, prior)
            event("staging-reverted", slot)
            raise
        event("standby-ready", slot)
        print("Standby ready:", slot, cfg[slot]["version"])


if __name__ == "__main__":
    os.umask(0o077)
    stage(Path(sys.argv[1]))
