#
# Copyright (C) 2026 Nethesis S.r.l.
# SPDX-License-Identifier: GPL-3.0-or-later
#

import io
import json
import os
import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

IMAGEROOT = Path(__file__).resolve().parents[2] / "imageroot"
sys.path.insert(0, str(IMAGEROOT / "pypkg"))

VALIDATOR = "actions/configure-module/10validate_local_networks"


class LocalNetworksTest(unittest.TestCase):
    """The validation of the local networks, run as configure-module and
    restore-module do, with an agent module that keeps the environment file
    in memory."""

    address = "192.168.10.1"

    def setUp(self):
        self.envfile = {"MODULE_ID": "nethvoice-proxy1", "NODE_ID": "1", "AGENT_ID": "module/nethvoice-proxy1"}
        self.configured = []
        agent = types.ModuleType("agent")
        agent.tasks = types.ModuleType("agent.tasks")
        agent.tasks.run = self.task
        agent.set_weight = lambda *_: None
        agent.set_status = lambda *_: None
        agent.set_env = self.envfile.__setitem__
        agent.unset_env = lambda name: self.envfile.pop(name, None)
        agent.assert_exp = self.assertTrue
        agent.redis_connect = lambda **_: None
        agent.list_service_providers = lambda *_: []
        patcher = mock.patch.dict(sys.modules, {"agent": agent, "agent.tasks": agent.tasks})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_script(self, path, stdin=""):
        """Run a step with the environment of the module, as the agent
        does, and return its exit code and what it wrote."""
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, self.envfile, clear=True), mock.patch("sys.stdin", io.StringIO(stdin)), mock.patch("sys.stdout", stdout), mock.patch("time.sleep"):
            try:
                runpy.run_path(str(IMAGEROOT / path), run_name="__main__")
            except SystemExit as ex:
                return ex.code, stdout.getvalue()
        return 0, stdout.getvalue()

    def validate(self, networks):
        return self.run_script(VALIDATOR, json.dumps({"local_networks": networks}))[0]

    def task(self, agent_id, action, data):
        """The actions restore-module runs on the module itself."""
        if action == "get-available-interfaces":
            return {"exit_code": 0, "output": {"data": [{"addresses": [{"address": self.address}]}]}}
        self.assertEqual(action, "configure-module")
        exit_code = self.run_script(VALIDATOR, json.dumps(data))[0]
        if exit_code == 0:
            self.configured.append(data)
        return {"exit_code": exit_code}

    def restore(self, config):
        with tempfile.TemporaryDirectory() as backup:
            Path(backup, "config_dump.json").write_text(json.dumps(config))
            previous = os.getcwd()
            os.chdir(backup)
            try:
                return self.run_script("actions/restore-module/71restore_config")
            finally:
                os.chdir(previous)

    def test_networks(self):
        self.assertEqual(self.validate(["192.168.10.0/24", "10.0.0.0/8", "192.168.20.7"]), 0)
        self.assertEqual(self.validate(["192.168.10.0/33"]), 3)
        self.assertEqual(self.validate(["office"]), 3)

    def test_new_network_with_prefix_0_is_refused(self):
        self.assertEqual(self.validate(["0.0.0.0/0"]), 3)
        self.envfile["LOCALNETWORKS"] = "192.168.10.0/24"
        self.assertEqual(self.validate(["192.168.10.0/24", "0.0.0.0/0"]), 3)

    def test_saved_network_with_prefix_0_is_accepted(self):
        self.envfile["LOCALNETWORKS"] = "192.168.10.0/24,0.0.0.0/0"
        self.assertEqual(self.validate(["192.168.10.0/24", "0.0.0.0/0"]), 0)

    def test_backup_with_prefix_0_is_restored_on_a_new_module(self):
        config = {"addresses": {"address": self.address}, "local_networks": ["192.168.10.0/24", "0.0.0.0/0"]}
        self.restore(config)
        self.assertEqual(self.configured, [config])
        # Only the restore accepts it: the next save of a new one is refused
        self.assertNotIn("RESTORED_LOCALNETWORKS", self.envfile)
        self.assertEqual(self.validate(["0.0.0.0/0"]), 3)

    def test_restore_that_fails_leaves_no_accepted_network(self):
        config = {"addresses": {"address": self.address}, "local_networks": ["office"]}
        with self.assertRaises(AssertionError):
            self.restore(config)
        self.assertEqual(self.configured, [])
        self.assertNotIn("RESTORED_LOCALNETWORKS", self.envfile)


if __name__ == "__main__":
    unittest.main()
