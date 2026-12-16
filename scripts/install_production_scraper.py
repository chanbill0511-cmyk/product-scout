"""Keep the production data service available without opening a browser."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile


def install(root: Path):
    cfg = json.loads((root / "deployment.json").read_text())
    if cfg.get("workspace") != "production" or cfg.get("public") != [3100, 8100]:
        raise SystemExit("Expected a production deployment")
    jobs = plistlib.loads((root / "com.productscout.production.jobs.plist").read_bytes())
    env = jobs["EnvironmentVariables"]
    source = Path(env["PRODUCTSCOUT_SCRAPER_ROOT"])
    python = source / "venv/bin/python"
    if (env["SCOUT_CONTROL"] != str(root) or env["PRODUCTSCOUT_EXPECTED_WORKSPACE"] != "production"
            or env["S1688_SCRAPER_URL"] != "http://127.0.0.1:8102"
            or not Path(env["S1688_CRAWL_DB_PATH"]).is_absolute()
            or not python.is_file() or not (source / "app/main.py").is_file()):
        raise SystemExit("Check the production scraper configuration")
    label = "com.productscout.production.scraper"
    service = f"gui/{os.getuid()}/{label}"
    agent = Path.home() / "Library/LaunchAgents" / (label + ".plist")
    settings = {key: env[key] for key in ("PATH", "S1688_REDIS_URL", "S1688_CRAWL_DB_PATH")}
    settings.update(S1688_PORT="8102", S1688_HEADLESS="true", S1688_CDP_URL="http://127.0.0.1:9222")
    body = plistlib.dumps(dict(
        Label=label, RunAtLoad=True, KeepAlive=True, ThrottleInterval=15, Umask=0o077,
        ProgramArguments=[str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                          "--port", "8102", "--no-access-log"],
        WorkingDirectory=str(source), EnvironmentVariables=settings,
        StandardOutPath="/dev/null", StandardErrorPath=str(root / "scraper.err"),
    ))
    if agent.is_symlink() or (agent.exists() and agent.read_bytes() != body):
        raise SystemExit("Conflicting production scraper registration")
    if not agent.exists():
        with tempfile.NamedTemporaryFile(dir=agent.parent) as tmp:
            tmp.write(body)
            tmp.flush()
            os.link(tmp.name, agent)
    if subprocess.run(["launchctl", "print", service], capture_output=True).returncode:
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(agent)], check=True)


if __name__ == "__main__":
    install(Path(os.environ["SCOUT_CONTROL"]).resolve(strict=True))
