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
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

IMAGEROOT = Path(__file__).resolve().parents[2] / "imageroot"
sys.path.insert(0, str(IMAGEROOT / "pypkg"))

import proxy_bypass  # noqa: E402
import sip_ports  # noqa: E402

GATEWAY = {"address": "192.168.10.245", "module_id": "nethvoice1", "port": 20999}


class SourcesFormatTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(proxy_bypass.parse_sources(None), [])
        self.assertEqual(proxy_bypass.parse_sources(""), [])
        self.assertEqual(proxy_bypass.format_sources([]), "")

    def test_round_trip(self):
        sources = [GATEWAY, {"address": "10.0.0.7", "module_id": "nethvoice12", "port": 21000}]
        value = proxy_bypass.format_sources(sources)
        self.assertEqual(value, "192.168.10.245:nethvoice1:20999,10.0.0.7:nethvoice12:21000")
        self.assertEqual(proxy_bypass.parse_sources(value), sources)

    def test_malformed_items_are_skipped(self):
        self.assertEqual(
            proxy_bypass.parse_sources("192.168.10.245:nethvoice1:20999,broken,1.2.3.4:nethvoice1:port"),
            [GATEWAY],
        )


@mock.patch.dict(os.environ, {"MODULE_ID": "nethvoice-proxy1"})
class RulesTest(unittest.TestCase):
    def test_redirect_and_accept_for_each_source(self):
        self.assertEqual(
            proxy_bypass.rules([GATEWAY], 5060),
            [
                "rule priority=-10 family=ipv4 source address=192.168.10.245 forward-port port=5060 protocol=udp to-port=20999"
                " log prefix=nethvoice-proxy1-bypass level=debug limit value=2/d",
                "rule priority=-10 family=ipv4 source address=192.168.10.245 port port=20999 protocol=udp accept",
            ],
        )

    def test_follows_the_sip_port_of_the_proxy(self):
        self.assertIn("forward-port port=5070 protocol=udp", proxy_bypass.rules([GATEWAY], 5070)[0])

    def test_no_sources(self):
        self.assertEqual(proxy_bypass.rules([], 5060), [])

    def test_matches_the_rule_listed_by_firewalld(self):
        listed = (
            'rule priority="-10" family="ipv4" source address="192.168.10.245" forward-port port="5060" protocol="udp" '
            'to-port="20999" log prefix="nethvoice-proxy1-bypass" level="debug" limit value="2/d"'
        )
        self.assertEqual(sip_ports.rule_key(proxy_bypass.rules([GATEWAY], 5060)[0]), sip_ports.rule_key(listed))

    def test_redirect_carries_the_mark_of_the_module(self):
        redirect, accept = proxy_bypass.rules([GATEWAY], 5060)
        self.assertIn("log prefix=nethvoice-proxy1-bypass ", redirect)
        # firewalld creates a log for a rule that opens a port
        self.assertNotIn("log", accept)
        with mock.patch.dict(os.environ, {"MODULE_ID": "nethvoice-proxy12"}):
            self.assertIn("log prefix=nethvoice-proxy12-bypass ", proxy_bypass.rules([GATEWAY], 5060)[0])

    def test_rules_of_the_first_builds_have_no_mark(self):
        self.assertEqual(
            proxy_bypass.rules([GATEWAY], 5060, mark="")[0],
            "rule priority=-10 family=ipv4 source address=192.168.10.245 forward-port port=5060 protocol=udp to-port=20999",
        )

    def test_evaluated_before_the_local_networks_rules(self):
        # The rules of the local networks have no priority, so firewalld
        # evaluates them after the ones with a negative priority
        self.assertLess(proxy_bypass.RULE_PRIORITY, 0)
        for rule in sip_ports.port_forward_rules(["192.168.10.0/24"], 5060, 5061):
            self.assertNotIn("priority", rule)


@mock.patch.dict(os.environ, {"MODULE_ID": "nethvoice-proxy1"})
class DestinationTest(unittest.TestCase):
    def test_redirect_matches_the_address_of_the_proxy(self):
        redirect, accept = proxy_bypass.rules([GATEWAY], 5060, "192.168.10.1")
        self.assertEqual(
            redirect,
            "rule priority=-10 family=ipv4 source address=192.168.10.245 destination address=192.168.10.1 "
            "forward-port port=5060 protocol=udp to-port=20999 log prefix=nethvoice-proxy1-bypass level=debug limit value=2/d",
        )
        self.assertNotIn("destination", accept)

    def test_listen_address(self):
        self.assertEqual(proxy_bypass.listen_address({"PRIVATE_IP": "192.168.10.1", "PUBLIC_IP": "203.0.113.1"}), "192.168.10.1")
        self.assertEqual(proxy_bypass.listen_address({"PRIVATE_IP": "", "PUBLIC_IP": "203.0.113.1"}), "203.0.113.1")
        self.assertEqual(proxy_bypass.listen_address({}), "")


class FakeFirewall:
    """The rich rules of the node, listed with quoted values as firewalld
    does. As the node actions do, a change saves the rules and then reloads
    firewalld: rules are the saved ones, running the ones in use."""

    def __init__(self):
        self.rules = []
        self.running = []
        self.fail_reload = False
        # How many times the rules were changed: each one reloads firewalld
        self.changes = 0
        self.fail_add = False
        self.fail_remove = False

    @staticmethod
    def listed(rule):
        return " ".join(
            f'{token.split("=", 1)[0]}="{token.split("=", 1)[1]}"' if "=" in token and '"' not in token else token
            for token in rule.split()
        )

    def list_rich_rules(self, raise_on_error=False):
        return list(self.rules)

    def add_rich_rules(self, rules):
        self.changes += 1
        # The node actions refuse an empty list
        if self.fail_add or not rules:
            return False
        for rule in rules:
            if self.listed(rule) not in self.rules:
                self.rules.append(self.listed(rule))
        return self.reload()

    def reload(self):
        if self.fail_reload:
            return False
        self.running = list(self.rules)
        return True

    def remove_rich_rules(self, rules):
        self.changes += 1
        if self.fail_remove or not rules:
            return False
        keys = {sip_ports.rule_key(rule) for rule in rules}
        self.rules = [rule for rule in self.rules if sip_ports.rule_key(rule) not in keys]
        return self.reload()


class ReconcileTest(unittest.TestCase):
    proxy = "192.168.10.1"

    def setUp(self):
        self.state_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.state_dir.cleanup)
        patcher = mock.patch.dict(
            os.environ, {"AGENT_STATE_DIR": self.state_dir.name, "MODULE_ID": "nethvoice-proxy1"}, clear=True
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.firewall = FakeFirewall()

    def reconcile(self, sources, sip_port=5060, destination=None):
        proxy_bypass.reconcile(sources, sip_port, self.proxy if destination is None else destination, self.firewall)

    def keys(self, rules):
        return {sip_ports.rule_key(rule) for rule in rules}

    def assert_firewall(self, rules):
        self.assertEqual(self.keys(self.firewall.rules), self.keys(rules))

    def test_add_and_remove(self):
        self.reconcile([GATEWAY])
        self.assert_firewall(proxy_bypass.rules([GATEWAY], 5060, self.proxy))
        self.reconcile([])
        self.assert_firewall([])

    def test_other_rules_are_left_alone(self):
        other = 'rule family="ipv4" source address="192.168.10.0/24" forward-port port="5060" protocol="udp" to-port="6060"'
        self.firewall.rules.append(other)
        self.reconcile([GATEWAY])
        self.reconcile([])
        self.assertEqual(self.firewall.rules, [other])

    def test_rules_follow_the_sip_port_and_the_address_of_the_proxy(self):
        self.reconcile([GATEWAY])
        self.reconcile([GATEWAY], sip_port=5070, destination="192.168.20.1")
        self.assert_firewall(proxy_bypass.rules([GATEWAY], 5070, "192.168.20.1"))

    def test_clear_after_a_save_that_failed_later(self):
        # The rules are added, then a later step of the save fails: the
        # sources are not saved in the environment
        self.reconcile([GATEWAY])
        self.assertEqual(os.environ.get("BYPASS_SOURCES"), None)
        self.reconcile([])
        self.assert_firewall([])

    def test_clear_after_a_failed_firewall_change(self):
        self.firewall.fail_add = True
        with self.assertRaises(RuntimeError):
            self.reconcile([GATEWAY])
        # Some of the rules could be in the firewall
        self.firewall.fail_add = False
        self.firewall.add_rich_rules(proxy_bypass.rules([GATEWAY], 5060, self.proxy)[:1])
        self.reconcile([])
        self.assert_firewall([])

    def test_reload_again_after_a_failed_reload(self):
        self.reconcile([GATEWAY])
        # The rules are saved, then the reload of firewalld fails: first
        # for the removal of the old rules, then for the new ones
        self.firewall.fail_reload = True
        with self.assertRaises(RuntimeError):
            self.reconcile([GATEWAY], sip_port=5070)
        with self.assertRaises(RuntimeError):
            self.reconcile([GATEWAY], sip_port=5070)
        moved = [FakeFirewall.listed(rule) for rule in proxy_bypass.rules([GATEWAY], 5070, self.proxy)]
        self.assertCountEqual(self.firewall.rules, moved)
        self.assertNotEqual(self.firewall.running, self.firewall.rules)
        # Still failing: the saved rules match, and it is not a success
        with self.assertRaises(RuntimeError):
            self.reconcile([GATEWAY], sip_port=5070)
        self.firewall.fail_reload = False
        self.reconcile([GATEWAY], sip_port=5070)
        self.assertCountEqual(self.firewall.running, moved)
        # Nothing is pending any more
        self.firewall.changes = 0
        self.reconcile([GATEWAY], sip_port=5070)
        self.assertEqual(self.firewall.changes, 0)

    def test_reload_again_after_a_failed_reload_of_a_removal(self):
        self.reconcile([GATEWAY])
        self.firewall.fail_reload = True
        with self.assertRaises(RuntimeError):
            self.reconcile([])
        self.assertEqual(self.firewall.rules, [])
        self.assertNotEqual(self.firewall.running, [])
        self.firewall.fail_reload = False
        self.reconcile([])
        self.assertEqual(self.firewall.running, [])

    def migrate_instance_port(self, old_port, new_port):
        """What the update of NethVoice does when its SIP port moves."""
        self.firewall.rules = [
            rule.replace(f'to-port="{old_port}"', f'to-port="{new_port}"') if "forward-port" in rule else rule
            for rule in self.firewall.rules
        ]

    def test_instance_port_migration(self):
        self.reconcile([GATEWAY])
        self.migrate_instance_port(20999, 21500)
        moved = dict(GATEWAY, port=21500)
        self.reconcile([moved])
        self.assert_firewall(proxy_bypass.rules([moved], 5060, self.proxy))

    def test_removal_right_after_an_instance_port_migration(self):
        self.reconcile([GATEWAY])
        self.migrate_instance_port(20999, 21500)
        self.reconcile([])
        self.assert_firewall([])

    def test_rules_of_the_first_builds_are_replaced(self):
        # No file of the applied rules: they come from the saved sources
        legacy = proxy_bypass.rules([GATEWAY], 5060, mark="")
        self.firewall.add_rich_rules(legacy)
        with mock.patch.dict(os.environ, {"BYPASS_SOURCES": proxy_bypass.format_sources([GATEWAY])}):
            self.reconcile([GATEWAY])
        self.assert_firewall(proxy_bypass.rules([GATEWAY], 5060, self.proxy))


    def test_failed_removal_is_reported_and_can_be_retried(self):
        # destroy-module must fail, and still know the rules at the next run
        self.reconcile([GATEWAY])
        self.firewall.fail_remove = True
        with self.assertRaises(RuntimeError):
            self.reconcile([])
        self.firewall.fail_remove = False
        self.reconcile([])
        self.assert_firewall([])

    def test_redirect_added_again_by_the_instance_update_after_a_clear(self):
        # The update of NethVoice read the old redirect, the list was
        # cleared here, then the update added its rewritten redirect
        self.reconcile([GATEWAY])
        self.reconcile([])
        self.firewall.add_rich_rules(proxy_bypass.rules([dict(GATEWAY, port=21500)], 5060, self.proxy)[:1])
        self.reconcile([])
        self.assert_firewall([])

    def test_redirects_added_by_hand_are_left_alone(self):
        by_hand = [
            'rule family="ipv4" source address="192.168.10.50" forward-port port="5060" protocol="udp" to-port="20999"',
            'rule priority="-10" family="ipv4" source address="192.168.10.51" forward-port port="5060" protocol="udp" to-port="20999"',
            # The form of the redirects created here, without the mark
            f'rule priority="-10" family="ipv4" source address="192.168.10.52" destination address="{self.proxy}" '
            'forward-port port="5060" protocol="udp" to-port="20999"',
        ]
        self.firewall.rules.extend(by_hand)
        self.reconcile([GATEWAY])
        self.reconcile([])
        self.assertEqual(self.firewall.rules, by_hand)

    def test_rule_at_a_former_address_of_the_proxy_is_left_alone(self):
        # The proxy moved to another address, and the former one is used
        # by hand to forward the SIP traffic to another host
        self.reconcile([GATEWAY])
        self.reconcile([GATEWAY], destination="192.168.20.1")
        by_hand = [
            f'rule priority="-10" family="ipv4" destination address="{self.proxy}" '
            'forward-port port="5060" protocol="udp" to-port="5060" to-addr="192.168.10.9"',
            f'rule priority="-10" family="ipv4" source address="192.168.10.52" destination address="{self.proxy}" '
            'forward-port port="5060" protocol="udp" to-port="21000"',
        ]
        self.firewall.rules.extend(by_hand)
        self.reconcile([GATEWAY], destination="192.168.20.1")
        self.reconcile([], destination="192.168.20.1")
        self.assertEqual(self.firewall.rules, by_hand)

    def test_rules_of_another_proxy_are_left_alone(self):
        with mock.patch.dict(os.environ, {"MODULE_ID": "nethvoice-proxy11"}):
            other = [FakeFirewall.listed(rule) for rule in proxy_bypass.rules([GATEWAY], 5080, "192.168.30.1")[:1]]
        self.firewall.rules.extend(other)
        self.reconcile([GATEWAY])
        self.reconcile([])
        self.assertEqual(self.firewall.rules, other)

    def test_firewall_is_not_changed_when_the_rules_are_in_place(self):
        self.reconcile([GATEWAY])
        self.firewall.changes = 0
        self.reconcile([GATEWAY])
        self.assertIsNone(self.follow(self.env([GATEWAY]), {"nethvoice1": 20999}))
        self.assertEqual(self.firewall.changes, 0)

    def test_only_the_missing_rules_are_added(self):
        other = {"address": "192.168.10.246", "module_id": "nethvoice1", "port": 20999}
        self.reconcile([GATEWAY])
        self.firewall.add_rich_rules = mock.Mock(wraps=self.firewall.add_rich_rules)
        self.reconcile([GATEWAY, other])
        self.firewall.add_rich_rules.assert_called_once_with(proxy_bypass.rules([other], 5060, self.proxy))

    def test_nothing_to_do_without_any_bypass_source_ever(self):
        self.firewall.list_rich_rules = mock.Mock(side_effect=AssertionError("firewall not needed"))
        self.reconcile([])

    def follow(self, env, instance_ports):
        return proxy_bypass.follow_instance_ports(env, instance_ports, self.firewall)

    def env(self, sources):
        return {"BYPASS_SOURCES": proxy_bypass.format_sources(sources), "PUBLIC_IP": self.proxy}

    def test_event_moves_the_rules_to_the_new_instance_port(self):
        self.reconcile([GATEWAY])
        self.migrate_instance_port(20999, 21500)
        moved = dict(GATEWAY, port=21500)
        self.assertEqual(self.follow(self.env([GATEWAY]), {"nethvoice1": 21500}), [moved])
        self.assert_firewall(proxy_bypass.rules([moved], 5060, self.proxy))

    def test_event_with_the_same_port_changes_nothing(self):
        self.reconcile([GATEWAY])
        self.assertIsNone(self.follow(self.env([GATEWAY]), {"nethvoice1": 20999}))
        self.assert_firewall(proxy_bypass.rules([GATEWAY], 5060, self.proxy))

    def test_event_after_the_list_was_cleared_does_not_bring_it_back(self):
        # The handler waits for the lock while configure-module clears the
        # list, then reads the saved sources: none
        self.reconcile([GATEWAY])
        self.reconcile([])
        self.assertIsNone(self.follow(self.env([]), {"nethvoice1": 21500}))
        self.assert_firewall([])

    def test_event_removes_a_redirect_left_by_the_instance_update(self):
        self.reconcile([GATEWAY])
        self.reconcile([])
        self.firewall.add_rich_rules(proxy_bypass.rules([dict(GATEWAY, port=21500)], 5060, self.proxy)[:1])
        self.assertIsNone(self.follow(self.env([]), {"nethvoice1": 21500}))
        self.assert_firewall([])

    def stray_redirect(self, instance_port, sip_port=5060, destination=None):
        """The redirect the update of a NethVoice instance writes after it
        read the old one, which was removed here in the meantime."""
        source = dict(GATEWAY, port=instance_port)
        self.firewall.add_rich_rules(proxy_bypass.rules([source], sip_port, destination or self.proxy)[:1])

    def test_redirect_added_again_at_the_former_address_of_the_proxy(self):
        self.reconcile([GATEWAY])
        self.reconcile([GATEWAY], destination="192.168.20.1")
        self.stray_redirect(21500)
        moved = dict(GATEWAY, port=21500)
        env = dict(self.env([GATEWAY]), PUBLIC_IP="192.168.20.1")
        self.assertEqual(self.follow(env, {"nethvoice1": 21500}), [moved])
        self.assert_firewall(proxy_bypass.rules([moved], 5060, "192.168.20.1"))

    def test_redirect_added_again_at_the_former_sip_port_of_the_proxy(self):
        self.reconcile([GATEWAY])
        self.reconcile([GATEWAY], sip_port=5070)
        self.stray_redirect(21500)
        moved = dict(GATEWAY, port=21500)
        env = dict(self.env([GATEWAY]), SIP_PORT="5070")
        self.assertEqual(self.follow(env, {"nethvoice1": 21500}), [moved])
        self.assert_firewall(proxy_bypass.rules([moved], 5070, self.proxy))

    def test_former_address_is_remembered_after_the_list_was_cleared(self):
        self.reconcile([GATEWAY])
        self.reconcile([GATEWAY], destination="192.168.20.1")
        self.reconcile([], destination="192.168.20.1")
        self.stray_redirect(21500)
        self.reconcile([], destination="192.168.20.1")
        self.assert_firewall([])

    def test_state_file_of_the_first_builds(self):
        # A list of rules, and redirects without the mark
        applied = proxy_bypass.rules([GATEWAY], 5060, self.proxy, mark="")
        self.firewall.add_rich_rules(applied)
        with open(os.path.join(self.state_dir.name, proxy_bypass.APPLIED_RULES_FILE), "w") as fp:
            json.dump(applied, fp)
        self.reconcile([])
        self.assert_firewall([])

    def test_state_file_of_the_builds_without_the_mark(self):
        # The rules, and the addresses and SIP ports of the proxy
        applied = proxy_bypass.rules([GATEWAY], 5060, self.proxy, mark="")
        self.firewall.add_rich_rules(applied)
        with open(os.path.join(self.state_dir.name, proxy_bypass.APPLIED_RULES_FILE), "w") as fp:
            json.dump({"rules": applied, "endpoints": [[self.proxy, 5060]]}, fp)
        self.reconcile([GATEWAY])
        self.assert_firewall(proxy_bypass.rules([GATEWAY], 5060, self.proxy))
        # The update of a NethVoice instance writes the old redirect back,
        # with its new port
        stray = proxy_bypass.rules([dict(GATEWAY, port=21500)], 5060, self.proxy, mark="")[:1]
        self.firewall.add_rich_rules(stray)
        self.reconcile([])
        self.assert_firewall([])

    def test_event_removes_the_rules_of_an_instance_that_is_not_on_the_node(self):
        other = {"address": "192.168.10.246", "module_id": "nethvoice2", "port": 21000}
        self.reconcile([GATEWAY, other])
        # The source is kept: the rules come back if the instance does
        self.assertIsNone(self.follow(self.env([GATEWAY, other]), {"nethvoice2": 21000}))
        self.assert_firewall(proxy_bypass.rules([other], 5060, self.proxy))
        self.assertIsNone(self.follow(self.env([GATEWAY, other]), {"nethvoice1": 20999, "nethvoice2": 21000}))
        self.assert_firewall(proxy_bypass.rules([GATEWAY, other], 5060, self.proxy))

    def test_removed_instance_loses_its_sources_and_rules(self):
        other = {"address": "192.168.10.246", "module_id": "nethvoice2", "port": 21000}
        self.reconcile([GATEWAY, other])
        sources = proxy_bypass.remove_instance(self.env([GATEWAY, other]), "nethvoice1", {"nethvoice2": 21000}, self.firewall)
        self.assertEqual(sources, [other])
        self.assert_firewall(proxy_bypass.rules([other], 5060, self.proxy))

    def test_removed_instance_with_the_only_source(self):
        self.reconcile([GATEWAY])
        self.assertEqual(proxy_bypass.remove_instance(self.env([GATEWAY]), "nethvoice1", {}, self.firewall), [])
        self.assert_firewall([])

    def test_removal_of_another_module_changes_nothing(self):
        self.reconcile([GATEWAY])
        self.firewall.list_rich_rules = mock.Mock(side_effect=AssertionError("firewall not needed"))
        self.assertIsNone(proxy_bypass.remove_instance(self.env([GATEWAY]), "mail1", {"nethvoice1": 20999}, self.firewall))

    def test_lock_makes_the_event_wait_for_configure(self):
        events = []
        configure_lock = proxy_bypass.acquire_lock()

        def handler():
            with proxy_bypass.acquire_lock():
                events.append("event")

        thread = threading.Thread(target=handler)
        thread.start()
        time.sleep(0.2)
        events.append("configure")
        configure_lock.close()
        thread.join(5)
        self.assertEqual(events, ["configure", "event"])


class ScriptsTest(unittest.TestCase):
    """The steps of the actions and the event handlers, run with an agent
    module that keeps the environment file and the firewall in memory."""

    proxy = "192.168.10.1"

    def setUp(self):
        self.state_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.state_dir.cleanup)
        self.firewall = FakeFirewall()
        self.instances = {"nethvoice1": 20999}
        # The environment file of the module
        self.envfile = {
            "MODULE_ID": "nethvoice-proxy1",
            "NODE_ID": "1",
            "PUBLIC_IP": self.proxy,
            "BYPASS_SOURCES": proxy_bypass.format_sources([GATEWAY]),
        }
        agent = types.ModuleType("agent")
        agent.SD_INFO = agent.SD_NOTICE = agent.SD_WARNING = ""
        agent.list_rich_rules = self.firewall.list_rich_rules
        agent.add_rich_rules = self.firewall.add_rich_rules
        agent.remove_rich_rules = self.firewall.remove_rich_rules
        agent.read_envfile = lambda _: dict(self.envfile)
        agent.set_env = self.envfile.__setitem__
        agent.unset_env = lambda name: self.envfile.pop(name, None)
        agent.assert_exp = self.assertTrue
        agent.remove_public_service = lambda _: True
        agent.redis_connect = lambda **_: None
        agent.list_service_providers = lambda *_: [
            {"module_id": module_id, "port": str(port), "module_uuid": ""}
            for module_id, port in self.instances.items()
        ]
        patcher = mock.patch.dict(sys.modules, {"agent": agent})
        patcher.start()
        self.addCleanup(patcher.stop)
        # The assertions build the rules of this module too
        patcher = mock.patch.dict(os.environ, {"MODULE_ID": self.envfile["MODULE_ID"]})
        patcher.start()
        self.addCleanup(patcher.stop)
        # The rules of the saved source, as configure-module left them
        with self.process():
            proxy_bypass.reconcile([GATEWAY], 5060, self.proxy)

    def process(self):
        """The environment of a step: the agent reads the file when it
        starts the process."""
        return mock.patch.dict(os.environ, dict(self.envfile, AGENT_STATE_DIR=self.state_dir.name), clear=True)

    def run_script(self, path, stdin="", **env):
        """Run a step and return what it wrote to the standard output. env
        are the variables the agent adds to the ones of the module."""
        stdout = io.StringIO()
        with self.process(), mock.patch.dict(os.environ, env), mock.patch("sys.stdin", io.StringIO(stdin)), mock.patch("sys.stderr", io.StringIO()), mock.patch("sys.stdout", stdout):
            try:
                runpy.run_path(str(IMAGEROOT / path), run_name="__main__")
            except SystemExit as ex:
                self.exit_code = ex.code
        return stdout.getvalue()

    def module_removed(self, module_id, source="cluster"):
        self.run_script(
            "events/module-removed/20bypass_rules",
            json.dumps({"module": module_id, "node": 1}),
            AGENT_EVENT_SOURCE=source,
        )

    def pbx_event(self):
        self.run_script("events/pbx-settings-changed/20bypass_rules")

    def test_event_that_waited_for_the_uninstall_does_not_bring_the_rules_back(self):
        self.run_script("actions/destroy-module/20firewall")
        self.assertEqual(self.firewall.rules, [])
        self.assertNotIn("BYPASS_SOURCES", self.envfile)
        self.pbx_event()
        self.assertEqual(self.firewall.rules, [])

    SAVE = json.dumps({"bypass_sources": [{"address": GATEWAY["address"], "module_id": GATEWAY["module_id"]}]})

    def test_save_that_waited_for_the_uninstall_does_not_bring_the_rules_back(self):
        self.run_script("actions/destroy-module/20firewall")
        with self.assertRaises(RuntimeError):
            self.run_script("actions/configure-module/20configure", self.SAVE)
        self.assertEqual(self.firewall.rules, [])
        self.assertNotIn("BYPASS_SOURCES", self.envfile)

    def test_save_after_an_uninstall_that_failed(self):
        self.firewall.fail_remove = True
        with self.assertRaises(RuntimeError):
            self.run_script("actions/destroy-module/20firewall")
        # The module is still there
        self.firewall.fail_remove = False
        self.run_script("actions/configure-module/20configure", self.SAVE)
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([GATEWAY]))
        self.assertCountEqual(
            self.firewall.running,
            [FakeFirewall.listed(rule) for rule in proxy_bypass.rules([GATEWAY], 5060, self.proxy)],
        )

    def test_uninstall_again_with_the_rules_of_the_first_builds(self):
        # Saved sources and unmarked rules, without the file of the rules
        os.unlink(os.path.join(self.state_dir.name, proxy_bypass.APPLIED_RULES_FILE))
        self.firewall.rules = [FakeFirewall.listed(rule) for rule in proxy_bypass.rules([GATEWAY], 5060, mark="")]
        with mock.patch.object(sys.modules["agent"], "list_rich_rules", side_effect=Exception("list failed")):
            with self.assertRaises(Exception):
                self.run_script("actions/destroy-module/20firewall")
        self.assertNotEqual(self.firewall.rules, [])
        self.run_script("actions/destroy-module/20firewall")
        self.assertEqual(self.firewall.rules, [])

    def test_removed_instance_with_rules_of_a_save_that_failed(self):
        # The rules were created, then the save failed before it saved
        # the sources
        del self.envfile["BYPASS_SOURCES"]
        self.assertNotEqual(self.firewall.rules, [])
        del self.instances["nethvoice1"]
        self.module_removed("nethvoice1")
        self.assertEqual(self.firewall.rules, [])
        self.assertNotIn("BYPASS_SOURCES", self.envfile)

    def test_uninstall_that_failed_keeps_the_list_cleared(self):
        self.firewall.fail_remove = True
        with self.assertRaises(RuntimeError):
            self.run_script("actions/destroy-module/20firewall")
        self.assertNotIn("BYPASS_SOURCES", self.envfile)
        # The event handler, or the action run again, removes the rules
        self.firewall.fail_remove = False
        self.pbx_event()
        self.assertEqual(self.firewall.rules, [])

    def test_event_moves_the_rules_and_saves_the_new_port(self):
        self.instances["nethvoice1"] = 21500
        self.pbx_event()
        moved = dict(GATEWAY, port=21500)
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([moved]))
        self.assertEqual(
            {sip_ports.rule_key(rule) for rule in self.firewall.rules},
            {sip_ports.rule_key(rule) for rule in proxy_bypass.rules([moved], 5060, self.proxy)},
        )

    def test_event_recovers_after_a_failed_attempt(self):
        # The instance moved its port, and the firewall refuses the change
        self.instances["nethvoice1"] = 21500
        self.firewall.fail_add = True
        with self.assertRaises(RuntimeError):
            self.pbx_event()
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([GATEWAY]))
        # The next event, or a save of the settings
        self.firewall.fail_add = False
        self.pbx_event()
        moved = dict(GATEWAY, port=21500)
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([moved]))
        self.assertEqual(
            {sip_ports.rule_key(rule) for rule in self.firewall.rules},
            {sip_ports.rule_key(rule) for rule in proxy_bypass.rules([moved], 5060, self.proxy)},
        )

    def test_event_does_not_save_the_new_port_until_firewalld_is_reloaded(self):
        # The instance moved its port: the new rules are saved, then the
        # reload of firewalld fails
        self.instances["nethvoice1"] = 21500
        self.firewall.fail_reload = True
        with self.assertRaises(RuntimeError):
            self.pbx_event()
        with self.assertRaises(RuntimeError):
            self.pbx_event()
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([GATEWAY]))
        self.firewall.fail_reload = False
        self.pbx_event()
        moved = dict(GATEWAY, port=21500)
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([moved]))
        self.assertCountEqual(
            self.firewall.running,
            [FakeFirewall.listed(rule) for rule in proxy_bypass.rules([moved], 5060, self.proxy)],
        )

    def test_event_keeps_the_source_of_an_instance_it_does_not_see(self):
        # The instance is missing from the service discovery
        del self.instances["nethvoice1"]
        self.pbx_event()
        self.assertEqual(self.firewall.rules, [])
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([GATEWAY]))

    def test_event_does_not_change_the_firewall_when_the_rules_are_in_place(self):
        self.firewall.changes = 0
        self.pbx_event()
        self.assertEqual(self.firewall.changes, 0)

    def test_event_without_proxy_bypass(self):
        del self.envfile["BYPASS_SOURCES"]
        os.remove(os.path.join(self.state_dir.name, proxy_bypass.APPLIED_RULES_FILE))
        self.firewall.rules.clear()
        self.firewall.changes = 0
        self.pbx_event()
        self.assertEqual(self.firewall.rules, [])
        self.assertEqual(self.firewall.changes, 0)

    def test_uninstall_removes_a_redirect_rewritten_by_the_instance_update(self):
        # The update of NethVoice moved the redirect to its
        # new port: the mark tells that it is still a rule of this module
        self.firewall.rules = [rule.replace('to-port="20999"', 'to-port="21500"') for rule in self.firewall.rules]
        self.run_script("actions/destroy-module/20firewall")
        self.assertEqual(self.firewall.rules, [])

    def test_rules_file_of_first_builds_keeps_the_former_address_and_port(self):
        # The first builds wrote only the list of rules
        path = os.path.join(self.state_dir.name, proxy_bypass.APPLIED_RULES_FILE)
        with open(path, "w") as fp:
            json.dump(proxy_bypass.rules([GATEWAY], 5060, self.proxy, mark=""), fp)
        self.firewall.rules.clear()
        self.firewall.add_rich_rules(proxy_bypass.rules([GATEWAY], 5060, self.proxy, mark=""))
        # First save with the new build: the proxy moves to another address
        # and SIP port
        self.envfile.update(PUBLIC_IP="192.168.10.2", SIP_PORT="5070")
        with self.process():
            proxy_bypass.reconcile([GATEWAY], 5070, "192.168.10.2")
        current = {sip_ports.rule_key(rule) for rule in proxy_bypass.rules([GATEWAY], 5070, "192.168.10.2")}
        self.assertEqual({sip_ports.rule_key(rule) for rule in self.firewall.rules}, current)
        # The update of a NethVoice instance writes the old redirect back
        self.firewall.add_rich_rules([proxy_bypass.rules([dict(GATEWAY, port=21500)], 5060, self.proxy, mark="")[0]])
        self.pbx_event()
        self.assertEqual({sip_ports.rule_key(rule) for rule in self.firewall.rules}, current)

    def test_removed_instance(self):
        del self.instances["nethvoice1"]
        self.module_removed("nethvoice1")
        self.assertEqual(self.firewall.rules, [])
        self.assertNotIn("BYPASS_SOURCES", self.envfile)

    def test_removal_event_of_another_sender_is_ignored(self):
        # The instance is still on the node, and a module publishes the
        # event the cluster publishes when it removes one
        rules = list(self.firewall.rules)
        self.module_removed("nethvoice1", source="module/mail1")
        self.assertEqual(self.firewall.rules, rules)
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([GATEWAY]))

    def test_removal_of_another_module(self):
        rules = list(self.firewall.rules)
        self.module_removed("mail1")
        self.assertEqual(self.firewall.rules, rules)
        self.assertEqual(self.envfile["BYPASS_SOURCES"], proxy_bypass.format_sources([GATEWAY]))


class DeviceAddressTest(unittest.TestCase):
    def test_addresses_a_device_cannot_have(self):
        for address in ("0.0.0.0", "0.1.2.3", "127.0.0.1", "169.254.1.1", "224.0.0.1", "240.0.0.1", "255.255.255.255"):
            source = {"address": address, "module_id": "nethvoice1"}
            self.assertEqual(
                proxy_bypass.validate_sources([source], {"nethvoice1": 20999}),
                [(address, "bypass_source_address_not_valid")],
                address,
            )

    def test_private_and_public_addresses(self):
        for address in ("192.168.10.245", "10.0.0.7", "172.16.5.4", "203.0.113.9"):
            source = {"address": address, "module_id": "nethvoice1"}
            self.assertEqual(proxy_bypass.validate_sources([source], {"nethvoice1": 20999}), [], address)


class RestoredSourcesTest(unittest.TestCase):
    uuid = "11111111-2222-4333-8444-555555555555"

    def source(self, **fields):
        return dict({"address": "192.168.10.245", "module_id": "nethvoice1", "module_uuid": self.uuid}, **fields)

    def test_instance_found_by_uuid_with_its_current_module_id(self):
        self.assertEqual(
            proxy_bypass.restored_sources([self.source()], {"nethvoice7": self.uuid}),
            [{"address": "192.168.10.245", "module_id": "nethvoice7"}],
        )

    def test_another_instance_with_the_same_module_id_is_not_used(self):
        other = "99999999-2222-4333-8444-555555555555"
        self.assertEqual(proxy_bypass.restored_sources([self.source()], {"nethvoice1": other}), [])

    def test_source_without_uuid_is_left_out(self):
        source = {"address": "192.168.10.245", "module_id": "nethvoice1"}
        self.assertEqual(proxy_bypass.restored_sources([source], {"nethvoice1": self.uuid}), [])

    def test_uuid_is_saved_with_the_source(self):
        resolved, missing = proxy_bypass.resolve_sources(
            [{"address": "192.168.10.245", "module_id": "nethvoice1"}], {"nethvoice1": 20999}, {"nethvoice1": self.uuid}
        )
        self.assertEqual(missing, [])
        value = proxy_bypass.format_sources(resolved)
        self.assertEqual(value, f"192.168.10.245:nethvoice1:20999:{self.uuid}")
        self.assertEqual(proxy_bypass.parse_sources(value), [dict(GATEWAY, module_uuid=self.uuid)])


class ValidateSourcesTest(unittest.TestCase):
    ports = {"nethvoice1": 20999}

    def source(self, address, module_id="nethvoice1"):
        return {"address": address, "module_id": module_id}

    def test_valid(self):
        sources = [self.source("192.168.10.245"), self.source("192.168.10.246")]
        self.assertEqual(proxy_bypass.validate_sources(sources, self.ports), [])

    def test_address_must_be_ipv4(self):
        for address in ("192.168.10", "192.168.10.0/24", "gateway.example.com", "2001:db8::1", ""):
            self.assertEqual(
                proxy_bypass.validate_sources([self.source(address)], self.ports),
                [(address, "bypass_source_address_not_valid")],
            )

    def test_duplicated_address(self):
        sources = [self.source("192.168.10.245"), self.source("192.168.10.245")]
        self.assertEqual(
            proxy_bypass.validate_sources(sources, self.ports),
            [("192.168.10.245", "bypass_source_duplicated")],
        )

    def test_instance_must_be_on_the_node(self):
        self.assertEqual(
            proxy_bypass.validate_sources([self.source("192.168.10.245", "nethvoice2")], self.ports),
            [("nethvoice2", "bypass_source_instance_not_found")],
        )

    def test_saved_source_of_a_missing_instance_is_accepted(self):
        saved = [{"address": "192.168.10.245", "module_id": "nethvoice2", "port": 21000}]
        source = self.source("192.168.10.245", "nethvoice2")
        self.assertEqual(proxy_bypass.validate_sources([source], self.ports, saved), [])
        # only for the same address
        other = self.source("192.168.10.246", "nethvoice2")
        self.assertEqual(
            proxy_bypass.validate_sources([other], self.ports, saved),
            [("nethvoice2", "bypass_source_instance_not_found")],
        )


class ResolveSourcesTest(unittest.TestCase):
    def test_takes_the_current_port_of_the_instance(self):
        # the saved port is replaced by the one the instance has now
        saved = {"address": "192.168.10.245", "module_id": "nethvoice1", "port": 20500}
        self.assertEqual(proxy_bypass.resolve_sources([saved], {"nethvoice1": 20999}), ([GATEWAY], []))

    def test_missing_instance(self):
        source = {"address": "192.168.10.245", "module_id": "nethvoice2"}
        self.assertEqual(proxy_bypass.resolve_sources([GATEWAY, source], {"nethvoice1": 20999}), ([GATEWAY], [source]))


if __name__ == "__main__":
    unittest.main()
