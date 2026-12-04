"""Execute launcher functions with fake processes and HTTP, never real services."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


RUN_SCRIPT = Path(__file__).resolve().parents[2] / "run.sh"


class RunLifecycleTests(unittest.TestCase):
    def shell(self, code, *, extra_env=None):
        env = dict(os.environ, PRODUCTSCOUT_TEST_RUN_SCRIPT=str(RUN_SCRIPT))
        env.update(extra_env or {})
        return subprocess.run(
            ["bash", "-c", 'set --\nsource "$PRODUCTSCOUT_TEST_RUN_SCRIPT"\n' + code],
            env=env, text=True, capture_output=True, timeout=10,
        )

    def test_protected_api_readiness_requires_unauthenticated_rejection(self):
        result = self.shell('''
curl() { printf '200'; }
sleep() { :; }
if wait_for_url "protected" "http://fixture.invalid/api" 1 401; then exit 9; fi
curl() { printf '401'; }
wait_for_url "protected" "http://fixture.invalid/api" 1 401
''')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_http_health_does_not_require_an_attached_browser(self):
        result = self.shell('''
curl() { printf '%s' '{"status":"ok","browser_ready":false}'; }
sleep() { echo UNEXPECTED_WAIT; return 1; }
wait_for_url() { return 0; }
WITH_SCRAPER=true
verify_service_urls true
verify_stack
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("UNEXPECTED_WAIT", result.stdout)

    def test_health_rejects_an_unrelated_or_invalid_response(self):
        for response in ('{"status":"ok"}', '<html>Not a scraper</html>', '{"status":"failed","browser_ready":true}'):
            result = self.shell('''
curl() { printf '%s' "$TEST_HEALTH_RESPONSE"; }
if scraper_service_ready; then exit 9; fi
''', extra_env={"TEST_HEALTH_RESPONSE": response})
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_healthy_scraper_is_reused_without_environment_or_browser_start(self):
        result = self.shell('''
WITH_SCRAPER=true
scraper_service_ready() { return 0; }
ensure_scraper_env() { echo UNEXPECTED_SETUP; return 9; }
start_scraper
printf 'OWNED=%s\n' "$SCRAPER_OWNED"
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OWNED=false", result.stdout)
        self.assertNotIn("UNEXPECTED_SETUP", result.stdout)

    def test_occupied_unhealthy_port_does_not_start_a_second_instance(self):
        result = self.shell('''
WITH_SCRAPER=true
scraper_service_ready() { return 1; }
port_pids() { printf '123\n'; }
ensure_scraper_env() { echo UNEXPECTED_SETUP; }
if start_scraper; then exit 9; fi
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("UNEXPECTED_SETUP", result.stdout)

    def test_cold_start_spawns_only_http_service_without_chrome(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "venv" / "bin" / "python"
            executable.parent.mkdir(parents=True)
            executable.write_text('#!/bin/bash\nprintf "FAKE_SERVICE %s\\n" "$*"\n')
            executable.chmod(0o700)
            result = self.shell('''
WITH_SCRAPER=true
SCRAPER_DIR="$TEST_SCRAPER_DIR"
SCRAPER_LOG="$TEST_SCRAPER_DIR/service.log"
scraper_service_ready() { return 1; }
port_pids() { return 0; }
ensure_scraper_env() { return 0; }
curl() { echo UNEXPECTED_HTTP; return 9; }
wait_for_scraper_service() { wait "$SCRAPER_PID"; }
start_scraper
printf 'OWNED=%s\n' "$SCRAPER_OWNED"
''', extra_env={"TEST_SCRAPER_DIR": directory})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("OWNED=true", result.stdout)
            self.assertNotIn("UNEXPECTED_HTTP", result.stdout)
            self.assertIn("-m uvicorn app.main:app", (root / "service.log").read_text())

    def test_web_start_and_signal_cleanup_preserve_independent_scraper(self):
        result = self.shell('''
stop_port() { printf 'STOP:%s\n' "$1"; }
start_backend() { return 0; }
start_frontend() { return 0; }
verify_stack() { return 0; }
monitor_stack() { trap -p TERM; }
start_web
stop_owned_services
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stop_owned_services", result.stdout)
        self.assertNotIn("STOP:8002", result.stdout)
        self.assertIn("STOP:8000", result.stdout)
        self.assertIn("STOP:3000", result.stdout)

    def test_monitor_failure_preserves_independent_scraper(self):
        result = self.shell('''
stop_port() { printf 'STOP:%s\n' "$1"; }
sleep() { return 0; }
url_ready() { return 1; }
port_pids() { return 0; }
monitor_stack
''')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("STOP:8000", result.stdout)
        self.assertNotIn("STOP:8002", result.stdout)

    def test_owned_child_cleanup_is_distinct_from_explicit_stop_all(self):
        result = self.shell('''
stop_port() { printf 'STOP:%s\n' "$1"; }
alive=true
pid_alive() { $alive; }
ps() { printf '%s\n' "$$"; }
kill() { printf 'KILL:%s\n' "$*"; alive=false; }
SCRAPER_OWNED=true
SCRAPER_PID=123
stop_owned_services
printf 'EXPLICIT_ALL\n'
stop_all
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        before, after = result.stdout.split("EXPLICIT_ALL")
        self.assertIn("KILL:123", before)
        self.assertNotIn("STOP:8002", before)
        self.assertIn("STOP:8002", after)

    def test_reused_pid_is_not_treated_as_our_child(self):
        result = self.shell('''
stop_port() { return 0; }
pid_alive() { return 0; }
ps() { printf '1\n'; }
kill() { echo UNEXPECTED_KILL; }
SCRAPER_OWNED=true
SCRAPER_PID=123
stop_owned_services
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("UNEXPECTED_KILL", result.stdout)

    def test_launchagent_management_only_stops_web_services(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.shell('''
LAUNCH_PLIST="$TEST_LAUNCH_DIR/absent.plist"
stop_port() { printf 'STOP:%s\n' "$1"; }
guard_launchd_privacy_access() { return 0; }
write_launch_agent() { return 0; }
load_launch_agent() { return 0; }
verify_service_urls() { return 0; }
launchctl() { echo FAKE_LAUNCHCTL; }
install_service
restart_service
uninstall_service
''', extra_env={"TEST_LAUNCH_DIR": directory})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("STOP:8002", result.stdout)


if __name__ == "__main__":
    unittest.main()
