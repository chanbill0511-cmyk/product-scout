"""Install or refresh the on-device sampler for the managed test stack."""
import os
import plistlib
from pathlib import Path
import subprocess
import tempfile
import time

root = Path(os.environ["SCOUT_CONTROL"])
if root.is_symlink():
    raise SystemExit("Control directory must not be a symlink")
root = root.resolve(strict=True)
import json
production = (root/"deployment.json").is_file() and json.loads((root/"deployment.json").read_text()).get("workspace") == "production"
prefix = "com.productscout.production" if production else "com.productscout"
label = prefix + ".observer"
folder = Path.home()/"Library/LaunchAgents"
agent = folder/(label+".plist")
domain = f"gui/{os.getuid()}"
if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
    raise SystemExit("Control directory must be private")
os.umask(0o077)
data = plistlib.loads((root/(prefix+".jobs.plist")).read_bytes())
target = root/"runtime_health.py"
if agent.is_symlink() or target.is_symlink():
    raise SystemExit("Refusing symlinked observer files")
old = agent.read_bytes() if agent.exists() else None
if old is not None:
    installed = plistlib.loads(old)
    if installed["Label"] != label or installed["ProgramArguments"][-1] != str(target):
        raise SystemExit("Existing agent is not our sampler")
source = Path(__file__).resolve().parents[1]/"backend/app/services/runtime_health.py"
data.update(Label=label,ProgramArguments=[data["ProgramArguments"][0],str(target)],
            StandardOutPath="/dev/null",StandardErrorPath="/dev/null")
data["EnvironmentVariables"] = {k:v for k,v in data["EnvironmentVariables"].items()
                                if k in ("SCOUT_CONTROL","PATH","REDIS_URL","PYTHONDONTWRITEBYTECODE","PRODUCTSCOUT_EXPECTED_WORKSPACE")}
data["EnvironmentVariables"]["SCOUT_CONTROL"] = str(root)
folder.mkdir(parents=True, exist_ok=True)


def replace(dest, content):
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)


def bootstrap():
    # launchd may still be releasing the previous registration after bootout.
    for attempt in range(12):
        try:
            subprocess.run(["launchctl","bootstrap",domain,str(agent)],check=True,capture_output=True)
            return
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 5 or attempt == 11:
                raise
            time.sleep(.25)


service = domain + "/" + label
loaded = subprocess.run(["launchctl", "print", service], capture_output=True).returncode == 0
if loaded and old is None:
    raise SystemExit("Cannot verify the loaded observer")
body = plistlib.dumps(data)
replace(target, source.read_bytes())
replace(agent, body)
if loaded and old == body:
    subprocess.run(["launchctl", "kickstart", "-k", service], check=True)
else:
    # kickstart alone keeps launchd's old Python path and environment.
    if loaded:
        subprocess.run(["launchctl", "bootout", service], check=True)
    try:
        bootstrap()
    except subprocess.CalledProcessError:
        if loaded:
            replace(agent, old)
            bootstrap()
        raise
