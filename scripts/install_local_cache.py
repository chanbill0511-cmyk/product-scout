"""Install an owner-only macOS launch agent for a disposable ProductScout cache."""
from pathlib import Path
import os
import plistlib
import shutil
import subprocess
import sys

LABEL = "com.productscout.cache"


def main():
    if sys.platform != "darwin":
        raise SystemExit("This installer requires launchd on macOS")
    binary = shutil.which("redis-server")
    if not binary:
        raise SystemExit("Install redis-server first")
    base = Path.home() / ".productscout-cache"
    base.mkdir(mode=0o700, exist_ok=True)
    if base.is_symlink() or base.stat().st_uid != os.getuid() or base.stat().st_mode & 0o077:
        raise SystemExit("Cache directory must be private and owned by this user")
    sock = base / "cache.sock"
    if len(os.fsencode(sock)) >= 104:
        raise SystemExit("Unix socket path too long")
    conf = base / "redis.conf"
    config = ('port 0\nprotected-mode yes\nunixsocketperm 700\n'
              f'unixsocket "{sock}"\ndir "{base}"\n'
              'save ""\nappendonly no\nmaxmemory 128mb\nmaxmemory-policy allkeys-lru\n'
              'maxclients 128\ntimeout 120\nloglevel warning\ndaemonize no\n')
    agent = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    payload = plistlib.dumps(dict(Label=LABEL, ProgramArguments=[binary, str(conf)],
                                   RunAtLoad=True, KeepAlive=True, ThrottleInterval=5,
                                   WorkingDirectory=str(base), Umask=0o077))
    for path, content in ((conf, config.encode()), (agent, payload)):
        if path.is_symlink() or (path.exists() and path.read_bytes() != content):
            raise SystemExit(f"Refusing to replace an unrelated configuration at {path}")
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(content)
        path.chmod(0o600)
    domain = f"gui/{os.getuid()}"
    if subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"], capture_output=True).returncode:
        subprocess.run(["launchctl", "bootstrap", domain, str(agent)], check=True)
    print(f"REDIS_URL=unix://{sock}?db=0")
    print(f"S1688_REDIS_URL=unix://{sock}?db=2")


if __name__ == "__main__":
    main()
