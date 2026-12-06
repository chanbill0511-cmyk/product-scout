import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("rolling", Path(__file__).parents[1]/"rolling.py")
rolling = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rolling)


class RollingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        target = patch.object(rolling, "ROOT", self.root)
        target.start()
        self.addCleanup(target.stop)
        rolling.save("active", "blue")
        rolling.save("nginx.conf", "old")

    def test_dead_candidate_cannot_replace_working_slot(self):
        with patch.object(rolling, "healthy", return_value=False), patch.object(rolling, "reload_proxy") as reload:
            with self.assertRaises(RuntimeError):
                rolling.switch("green")
            reload.assert_not_called()
        self.assertEqual(rolling.active(), "blue")

    def test_failed_public_validation_reloads_previous_config(self):
        with patch.object(rolling,"healthy",side_effect=lambda slot,public=False: not public), \
             patch.object(rolling,"render",return_value="new"), patch.object(rolling.time,"sleep"), \
             patch.object(rolling,"reload_proxy") as reload:
            with self.assertRaises(RuntimeError):
                rolling.switch("green")
        self.assertEqual([c.args[0] for c in reload.call_args_list],["new","old"])
        self.assertEqual(rolling.active(),"blue")
        self.assertFalse((self.root/"transition").exists())
        self.assertEqual(json.loads((self.root/"events.jsonl").read_text())["action"],"reverted")

    def test_publication_requires_three_consecutive_checks(self):
        states=iter([True,False,True,True,True])
        with patch.object(rolling,"healthy",side_effect=lambda slot,public=False: next(states) if public else True), \
             patch.object(rolling,"render",return_value="new"), patch.object(rolling.time,"sleep") as delay, \
             patch.object(rolling,"reload_proxy"):
            rolling.switch("green")
        self.assertEqual(delay.call_count,5)
        self.assertEqual(rolling.active(),"green")

    def test_only_read_methods_receive_backup_upstream(self):
        body=rolling.routing({"blue":{"ports":[13001,18001]},"green":{"ports":[13002,18002]},
                              "public":[3000,8000]},"green")
        self.assertIn("default 127.0.0.1:18002; GET api_read; HEAD api_read;",body)
        self.assertNotIn("non_idempotent",body)
        self.assertNotIn("0.0.0.0",body)

    def test_legacy_interruption_and_committed_interruption(self):
        with patch.object(rolling, "healthy", return_value=True), \
             patch.object(rolling, "render", side_effect=lambda slot: slot), \
             patch.object(rolling, "reload_proxy") as reload, patch.object(rolling.time, "sleep"):
            rolling.save("transition", "blue")
            rolling.guard_tick(None, 0)
            reload.assert_called_with("blue")
            rolling.save("active", "green")
            rolling.save("transition", json.dumps(dict(old="blue", before={}, after={"blocked":"blue"})))
            rolling.guard_tick(None, 0)
            reload.assert_called_with("green")
            self.assertEqual(rolling.read_state("guard.json"), {"blocked": "blue"})
            self.assertFalse((self.root/"transition").exists())

    def test_interruption_never_restores_dead_predecessor(self):
        rolling.save("transition", "blue")
        with patch.object(rolling, "healthy", side_effect=lambda slot, **kw: slot == "green"), \
             patch.object(rolling, "render", side_effect=lambda slot: slot), \
             patch.object(rolling, "reload_proxy") as reload, patch.object(rolling.time, "sleep"):
            rolling.guard_tick(None, 0)
            reload.assert_called_once_with("green")
            self.assertEqual(rolling.active(), "green")

    def test_worker_drain_then_missing_heartbeat_rolls_back_once(self):
        with patch.object(rolling, "healthy", return_value=True), \
             patch.object(rolling, "render", return_value="new"), patch.object(rolling.time, "sleep"), \
             patch.object(rolling, "reload_proxy") as reload, patch.object(rolling.time, "time") as now:
            now.return_value = 1000
            rolling.save("worker.json", json.dumps(dict(slot="blue", stamp=1000)))
            rolling.switch("green")
            with rolling.exclusive("worker.lock"):
                now.return_value = 2000
                rolling.guard_tick(None, 0)
                self.assertNotIn("missing", rolling.read_state("guard.json"))
            rolling.guard_tick(None, 0)
            now.return_value = 2089
            rolling.guard_tick(None, 0)
            self.assertEqual(rolling.active(), "green")
            now.return_value = 2091
            rolling.guard_tick(None, 0)
            self.assertEqual(rolling.active(), "blue")
            with patch.object(rolling, "healthy", side_effect=lambda slot, **kw: slot == "green"):
                rolling.guard_tick("blue", 10)
                rolling.switch("green", automatic=True)
            self.assertEqual(reload.call_count, 2)

    def test_worker_recovery_resets_failure_and_observation_expires(self):
        with patch.object(rolling.time, "time") as now:
            state = {"observe": "blue"}
            now.return_value = 1000
            self.assertFalse(rolling.worker_failed("blue", state))
            rolling.save("worker.json", json.dumps(dict(slot="blue", stamp=1091)))
            now.return_value = 1091
            self.assertFalse(rolling.worker_failed("blue", state))
            self.assertNotIn("missing", state)
            now.return_value = 1601
            self.assertFalse(rolling.worker_failed("blue", state))
            self.assertEqual(state, {})

    def test_staging_recovery_retries_and_refuses_changed_ownership(self):
        import sys
        stage_spec = importlib.util.spec_from_file_location("rolling_stage", Path(__file__).parents[1]/"rolling_stage.py")
        stage = importlib.util.module_from_spec(stage_spec)
        with patch.dict(sys.modules, rolling=rolling, rolling_stage=stage):
            stage_spec.loader.exec_module(stage)
            prior = {"source": "/prior"}
            cfg = {"blue": {"source": "/live"}, "green": {"source": "/candidate"}}
            rolling.save("deployment.json", json.dumps(cfg))
            rolling.save("staging.json", json.dumps(dict(slot="green", live=cfg["blue"], prior=prior,
                                                          candidate=cfg["green"])))
            with patch.object(stage, "healthy", return_value=True), patch.object(stage, "update_agents", side_effect=[RuntimeError, None]) as update, \
                 patch.object(rolling, "healthy", return_value=True):
                rolling.save("active", "green")
                with self.assertRaises(RuntimeError):
                    rolling.guard_tick(None, 0)
                update.assert_not_called()
                rolling.save("active", "blue")
                with self.assertRaises(RuntimeError):
                    rolling.guard_tick(None, 0)
                self.assertTrue((self.root/"staging.json").exists())
                rolling.guard_tick(None, 0)
                update.assert_called_with("green", Path("/prior"))
                self.assertEqual(rolling.config(), {"blue": cfg["blue"], "green": prior})
                self.assertFalse((self.root/"staging.json").exists())

    def test_failed_automatic_publication_does_not_repeat_reloads(self):
        with patch.object(rolling, "healthy", side_effect=lambda slot, public=False: slot == "green" and not public), \
             patch.object(rolling, "render", return_value="new"), patch.object(rolling.time, "sleep"), \
             patch.object(rolling, "reload_proxy") as reload:
            with self.assertRaises(RuntimeError):
                rolling.guard_tick("blue", 2)
            rolling.guard_tick("blue", 3)
            self.assertEqual(reload.call_count, 2)
            self.assertEqual(rolling.read_state("guard.json"), {"blocked": "green"})
