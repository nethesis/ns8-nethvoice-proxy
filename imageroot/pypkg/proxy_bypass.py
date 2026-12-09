#!/usr/bin/env python3

#
# Copyright (C) 2026 Nethesis S.r.l.
# SPDX-License-Identifier: GPL-3.0-or-later
#

# Proxy bypass: the SIP traffic over UDP of some source addresses, such as a
# local gateway, is redirected to the SIP port of a NethVoice instance of the
# same node and never reaches Kamailio.

import fcntl
import ipaddress
import json
import os

import sip_ports

# A rich rule with a negative priority is evaluated before the ones without
# priority, such as the redirect rules of the local networks: the bypass wins
# even when the source address belongs to a local network.
RULE_PRIORITY = -10

# Mark of the redirect rules, after the "log prefix" that carries the name of
# the module. A rich rule has no field for a comment: the prefix of a log
# element is the only free text, and it tells for good which module created
# the rule, whatever the address and the port of the proxy become. firewalld
# 1.3 keeps the element in the rule and creates no log for a redirect; the
# level and the limit keep quiet a version that would create it.
MARK_OPTIONS = "level=debug limit value=2/d"

# Rich rules of the proxy bypass that are, or may be, in the firewall. The
# file is written before the firewall changes and again after them, so the
# rules of a failed change are still known and removed by the next one. It is
# not part of the backup: the rules belong to the node.
APPLIED_RULES_FILE = "bypass_rules.json"
LOCK_FILE = "bypass_rules.lock"
REMOVAL_FILE = "bypass_rules.removal"


def parse_sources(value):
    """Return the bypass sources saved in the BYPASS_SOURCES variable, a
    comma-separated list of address:module_id:port:module_uuid items. The
    port is the one the firewall rule was created with. The UUID of the
    NethVoice instance is missing in the items saved by the first builds of
    the proxy bypass."""
    sources = []
    for item in (value or "").split(","):
        fields = item.split(":")
        if len(fields) not in (3, 4) or not fields[2].isdigit():
            continue
        source = {"address": fields[0], "module_id": fields[1], "port": int(fields[2])}
        if len(fields) == 4 and fields[3]:
            source["module_uuid"] = fields[3]
        sources.append(source)
    return sources


def format_sources(sources):
    """Return the value of the BYPASS_SOURCES variable."""
    items = []
    for source in sources:
        item = f'{source["address"]}:{source["module_id"]}:{source["port"]}'
        if source.get("module_uuid"):
            item += f':{source["module_uuid"]}'
        items.append(item)
    return ",".join(items)


def acquire_lock():
    """Wait for the exclusive lock of the proxy bypass and return it. The
    lock is released when the returned file is closed or the process ends.
    configure-module, destroy-module and the handler of the NethVoice events
    read the saved sources and change the firewall while they hold it, so
    one of them cannot apply a list the other has just replaced."""
    lock = open(os.path.join(os.environ.get("AGENT_STATE_DIR", "."), LOCK_FILE), "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def listen_address(env=None):
    """Return the address the proxy listens on: the private one behind NAT,
    otherwise the public one."""
    env = os.environ if env is None else env
    return env.get("PRIVATE_IP") or env.get("PUBLIC_IP") or ""


def owner_mark(env=None):
    """Return the mark of the redirect rules of this module."""
    env = os.environ if env is None else env
    return f'{env.get("MODULE_ID") or "nethvoice-proxy"}-bypass'


def rules(sources, sip_port, destination="", mark=None):
    """Rich rules of the bypass sources. The first one redirects the SIP
    traffic over UDP to the NethVoice instance: it matches only destination,
    the address the proxy listens on, so the traffic the source sends to
    another address of the node is left alone. The second one opens the SIP
    port of the instance: Asterisk writes it in its Contact header, so the
    source sends there the requests that follow the first one, such as ACK
    and BYE.

    The redirect carries the mark of this module, see MARK_OPTIONS. An empty
    mark gives the rules as the first builds of the proxy bypass created
    them."""
    mark = owner_mark() if mark is None else mark
    result = []
    for source in sources:
        match = f'rule priority={RULE_PRIORITY} family=ipv4 source address={source["address"]}'
        to_proxy = f"{match} destination address={destination}" if destination else match
        redirect = f'{to_proxy} forward-port port={sip_port} protocol=udp to-port={source["port"]}'
        if mark:
            redirect += f" log prefix={mark} {MARK_OPTIONS}"
        result.append(redirect)
        result.append(f'{match} port port={source["port"]} protocol=udp accept')
    return result


def _redirect_key(rule):
    """Return the comparable form of a redirect rule without its target
    port, or None for another kind of rule."""
    key = sip_ports.rule_key(rule)
    if "forward-port" not in key:
        return None
    return frozenset(token for token in key if not token.startswith("to-port="))


def _is_marked(rule):
    """Tell if a redirect rule carries the mark of a proxy."""
    return any(token.startswith("prefix=") for token in sip_ports.rule_key(rule))


def stale_rules(applied_rules, new_rules, firewall_rules, mark="", unmarked=()):
    """Return the rules to remove from the firewall: the applied ones that
    are not part of the new ones, and every redirect of the firewall that
    was created here and is not one of the new rules.

    The update of a NethVoice instance that moves its SIP port rewrites
    the target port of the redirect rules, and can add its rewritten
    redirect after the rule was removed here. So a
    redirect created here is searched whatever its target port is: it is a
    redirect with mark, or one equal to one of unmarked, the redirects the
    first builds of the proxy bypass created without a mark. Any other rule
    is left alone, even when it looks like the ones created here."""
    new_keys = {sip_ports.rule_key(rule) for rule in new_rules}
    unmarked_keys = {_redirect_key(rule) for rule in unmarked}
    stale = []
    for listed in firewall_rules:
        key = sip_ports.rule_key(listed)
        redirect = _redirect_key(listed)
        if key in new_keys or redirect is None:
            continue
        if (mark and f"prefix={mark}" in key) or redirect in unmarked_keys:
            stale.append(listed)
    stale += [rule for rule in applied_rules if sip_ports.rule_key(rule) not in new_keys]
    return list(dict.fromkeys(stale))


def _applied_rules_path():
    return os.path.join(os.environ.get("AGENT_STATE_DIR", "."), APPLIED_RULES_FILE)


def read_applied_rules():
    """Return (rules, unmarked, pending) as recorded by the last firewall
    change: the rules that are, or may be, in the firewall, the redirects
    that the first builds of the proxy bypass created without a mark, and
    whether that change did not complete. Without the
    file, the rules are the ones of the saved sources as those builds
    created them, with no destination address."""
    try:
        with open(_applied_rules_path()) as fp:
            state = json.load(fp)
    except FileNotFoundError:
        state = rules(parse_sources(os.environ.get("BYPASS_SOURCES")), sip_ports.get_ports()[0], mark="")
    # The first builds wrote only the list of rules
    if isinstance(state, list):
        state = {"rules": state}
    unmarked = list(state.get("unmarked", []))
    # The redirects without a mark are never forgotten: one of them can
    # come back with another target port, see stale_rules
    for rule in state["rules"]:
        if _redirect_key(rule) is not None and not _is_marked(rule) and rule not in unmarked:
            unmarked.append(rule)
    return state["rules"], unmarked, bool(state.get("pending"))


def write_applied_rules(applied_rules, unmarked, pending=False):
    path = _applied_rules_path()
    with open(path + ".tmp", "w") as fp:
        json.dump({"rules": applied_rules, "unmarked": unmarked, "pending": pending}, fp)
    os.replace(path + ".tmp", path)


def _removal_path():
    return os.path.join(os.environ.get("AGENT_STATE_DIR", "."), REMOVAL_FILE)


def begin_removal():
    """Called by destroy-module while it holds the lock, before it clears
    the saved sources. From now on reconcile refuses to create rules: a
    configure-module that was waiting for the lock cannot create them again
    after the cleanup, before the agent stops.

    The rules of the first builds are known only from the saved sources:
    they are recorded here, so that the action still finds them when it is
    run again after a failure."""
    applied_rules, unmarked, pending = read_applied_rules()
    if applied_rules and not os.path.exists(_applied_rules_path()):
        write_applied_rules(applied_rules, unmarked, pending)
    with open(_removal_path(), "w"):
        pass


def cancel_removal():
    """Called by destroy-module when it fails: the module stays, and can be
    configured again."""
    try:
        os.unlink(_removal_path())
    except FileNotFoundError:
        pass


def reconcile(sources, sip_port, destination, firewall=None):
    """Make the firewall match the bypass sources and raise an exception on
    failure. firewall is the agent module. The firewall is not changed when
    it already matches: every change reloads it.

    The rules are listed from the saved configuration of firewalld, and a
    change saves the rules before it reloads firewalld. After a change that
    did not complete, the saved rules can match while the running ones do
    not: the next call reloads firewalld even with nothing to change."""
    if firewall is None:
        import agent as firewall

    if sources and os.path.exists(_removal_path()):
        raise RuntimeError("The module is being removed: the proxy bypass rules are not created")
    applied_rules, unmarked, pending = read_applied_rules()
    new_rules = rules(sources, sip_port, destination)
    # A module that never had a bypass source has nothing to look for
    if not applied_rules and not new_rules and not os.path.exists(_applied_rules_path()):
        return

    current = firewall.list_rich_rules(raise_on_error=True)
    current_keys = {sip_ports.rule_key(rule) for rule in current}
    stale = [
        rule for rule in stale_rules(applied_rules, new_rules, current, owner_mark(), unmarked)
        if sip_ports.rule_key(rule) in current_keys
    ]
    missing = [rule for rule in new_rules if sip_ports.rule_key(rule) not in current_keys]
    if stale or missing or pending:
        # Record the rules before changing them: if this change fails
        # halfway the next one still knows what to remove, and that
        # firewalld has to be reloaded
        recorded = list(dict.fromkeys(applied_rules + new_rules + stale))
        write_applied_rules(recorded, unmarked, pending=True)
        if not stale and not missing:
            # Only the reload is left. The node has no action for it, and
            # its actions refuse an empty list: adding the rules that are
            # in place, or removing the ones that are gone, changes nothing
            # and reloads firewalld
            new_keys = {sip_ports.rule_key(rule) for rule in new_rules}
            if new_rules:
                missing = new_rules
            else:
                stale = [rule for rule in recorded if sip_ports.rule_key(rule) not in new_keys]
        if stale and not firewall.remove_rich_rules(stale):
            raise RuntimeError("Failed to remove the proxy bypass rules")
        if missing and not firewall.add_rich_rules(missing):
            raise RuntimeError("Failed to add the proxy bypass rules")
        # The node actions do not report the failure of a single rule
        current_keys = {sip_ports.rule_key(rule) for rule in firewall.list_rich_rules(raise_on_error=True)}
        if any(sip_ports.rule_key(rule) in current_keys for rule in stale):
            raise RuntimeError("Some proxy bypass rules were not removed")
        if not all(sip_ports.rule_key(rule) in current_keys for rule in new_rules):
            raise RuntimeError("Some proxy bypass rules were not added")
    write_applied_rules(new_rules, unmarked)


def validate_sources(sources, instance_ports, saved_sources=()):
    """Return a list of (value, error) for the invalid bypass sources.
    instance_ports maps the NethVoice instances of the node to their SIP
    port. An instance that is gone is accepted for a source already saved,
    so that the saved configuration can always be applied again."""
    errors = []
    seen = set()
    saved = {(source["address"], source["module_id"]) for source in saved_sources}
    for source in sources:
        address = source["address"]
        try:
            ip = ipaddress.IPv4Address(address)
        except ValueError:
            errors.append((address, "bypass_source_address_not_valid"))
            continue
        # Addresses a device cannot send traffic from
        if ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip in ipaddress.IPv4Network("0.0.0.0/8"):
            errors.append((address, "bypass_source_address_not_valid"))
            continue
        if address in seen:
            errors.append((address, "bypass_source_duplicated"))
            continue
        seen.add(address)
        module_id = source["module_id"]
        if module_id not in instance_ports and (address, module_id) not in saved:
            errors.append((module_id, "bypass_source_instance_not_found"))
    return errors


def resolve_sources(sources, instance_ports, instance_uuids=None):
    """Return (resolved, missing): the sources with the SIP port and the UUID
    of their NethVoice instance, and the ones whose instance is not on the
    node."""
    resolved = []
    missing = []
    for source in sources:
        port = instance_ports.get(source["module_id"])
        if port is None:
            missing.append(source)
            continue
        item = {"address": source["address"], "module_id": source["module_id"], "port": port}
        module_uuid = (instance_uuids or {}).get(source["module_id"])
        if module_uuid:
            item["module_uuid"] = module_uuid
        resolved.append(item)
    return resolved, missing


def restored_sources(sources, instance_uuids):
    """Return the sources of a backup for this node. The module ID of the
    backup can belong to another NethVoice instance here, so the instance is
    found by its UUID and the source gets its current module ID. A source
    whose instance is not on the node is left out."""
    module_ids = {module_uuid: module_id for module_id, module_uuid in instance_uuids.items()}
    return [
        {"address": source["address"], "module_id": module_ids[source["module_uuid"]]}
        for source in sources
        if source.get("module_uuid") in module_ids
    ]


def follow_instance_ports(env, instance_ports, firewall=None):
    """Move the rules of the saved sources to the current SIP port of their
    NethVoice instance. env is the environment read while holding the lock.
    Return the sources to save, or None when they did not change.

    The rules of an instance that is not on the node are removed: the node
    gives its SIP port to another module. Its source stays in the saved
    list with the port it had, until remove_instance or the next
    configure-module drops it: if the instance is found again, the next
    call creates its rules again."""
    saved_sources = parse_sources(env.get("BYPASS_SOURCES"))
    if not saved_sources and not os.path.exists(_applied_rules_path()):
        return None
    sources = [
        dict(source, port=instance_ports.get(source["module_id"], source["port"]))
        for source in saved_sources
    ]
    on_the_node = [source for source in sources if source["module_id"] in instance_ports]
    reconcile(on_the_node, sip_ports.get_ports(env)[0], listen_address(env), firewall)
    return None if sources == saved_sources else sources


def remove_instance(env, module_id, instance_ports, firewall=None):
    """Remove the sources of a NethVoice instance that was removed from the
    cluster, with their rules. env is the environment read while holding the
    lock. Return the sources to save, or None when they did not change.

    An instance with no saved source can still have rules: a
    configure-module that failed after it created them leaves them
    recorded, with no source saved. The firewall is read only when the
    recorded rules are not the ones of the saved sources."""
    saved_sources = parse_sources(env.get("BYPASS_SOURCES"))
    sources = [source for source in saved_sources if source["module_id"] != module_id]
    if sources == saved_sources:
        applied_rules, _, pending = read_applied_rules()
        on_the_node = [source for source in saved_sources if source["module_id"] in instance_ports]
        expected = {
            sip_ports.rule_key(rule)
            for rule in rules(on_the_node, sip_ports.get_ports(env)[0], listen_address(env))
        }
        if not pending and all(sip_ports.rule_key(rule) in expected for rule in applied_rules):
            return None
    followed = follow_instance_ports(dict(env, BYPASS_SOURCES=format_sources(sources)), instance_ports, firewall)
    if followed is not None:
        return followed
    return None if sources == saved_sources else sources


def local_instances():
    """Return the SIP port over UDP and the UUID of the NethVoice instances
    of this node, by module ID."""
    import agent

    rdb = agent.redis_connect(use_replica=True)
    providers = agent.list_service_providers(rdb, "sip", "udp", {"node_id": os.environ["NODE_ID"]})
    return {
        provider["module_id"]: {"port": int(provider["port"]), "module_uuid": provider.get("module_uuid") or ""}
        for provider in providers
    }


def local_instance_ports():
    """Return the SIP port over UDP of the NethVoice instances of this node,
    by module ID."""
    return {module_id: instance["port"] for module_id, instance in local_instances().items()}
