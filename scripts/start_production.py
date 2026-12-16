"""Start a prepared macOS production pair once. No changes to the test stack."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time

from rolling import ROOT, SLOTS, config, get, healthy, render, save


def start():
    os.umask(0o077)
    cfg = config()
    if cfg.get("workspace") != "production" or cfg["public"] != [3100,8100]:
        raise SystemExit("Refusing a non-production configuration")
    folder = Path.home()/"Library/LaunchAgents"
    domain = f"gui/{os.getuid()}"
    prefix = "com.productscout.production."
    def load(name):
        label = prefix+name
        path = folder/(label+".plist")
        body = (ROOT/path.name).read_bytes()
        data = plistlib.loads(body)
        if data["Label"] != label or Path(data["EnvironmentVariables"]["SCOUT_CONTROL"]) != ROOT:
            raise RuntimeError("Wrong launch identity")
        if path.is_symlink() or (path.exists() and path.read_bytes() != body):
            raise RuntimeError("Conflicting launch agent: "+label)
        if not path.exists():
            with path.open("xb") as out:
                out.write(body)
        if subprocess.run(["launchctl","print",domain+"/"+label],capture_output=True).returncode:
            subprocess.run(["launchctl","bootstrap",domain,str(path)],check=True)
    def ready(public=False):
        for _ in range(80):
            if all(healthy(slot,public=public) for slot in (("blue",) if public else SLOTS)):
                return
            time.sleep(.5)
        raise RuntimeError("Production build, workspace or authentication check failed")
    for slot in SLOTS:
        for service in ("api","web"):
            load(slot+"."+service)
    # Next rewrites /api through the public API port, which only exists after nginx starts.
    # Verify each direct API and web build before bringing up that proxy.
    for slot in SLOTS:
        meta = cfg[slot]
        web, api = meta["ports"]
        for _ in range(80):
            try:
                status = json.loads(get(api,"/ready")[0])
                if (status.get("workspace") == "production" and status.get("version") == meta["version"]
                        and status.get("status") == "ok" and meta["build"].encode() in get(web,"/opportunities")[0]
                        and json.loads(get(api,"/api/v1/auth/status")[0])["data"]["initialized"]):
                    break
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(.5)
        else:
            raise RuntimeError("Production slot unavailable: "+slot)
    if (ROOT/"active").read_text().strip() != "blue":
        raise RuntimeError("This command is only for initial setup")
    save("nginx.conf",render("blue"))
    load("gateway")
    ready()
    ready(public=True)
    load("jobs")
    load("guard")
    from install_production_scraper import install
    install(ROOT)
    subprocess.run([sys.executable,str(Path(__file__).with_name("install_observer.py"))],check=True)
    print(json.dumps({"production":cfg["public"],"ready":True}))


if __name__ == "__main__":
    start()
