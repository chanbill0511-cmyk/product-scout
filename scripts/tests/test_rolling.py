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
