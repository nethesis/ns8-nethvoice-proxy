# Copyright (C) 2026 Nethesis S.r.l.
# SPDX-License-Identifier: GPL-3.0-or-later

"""Proxy-wide statistics from the existing RTPengine loopback CLI."""

import json
import socket
import time

from .runner import CheckUnavailable

TIMEOUT = 4
MAX_BYTES = 1024 * 1024
ROLES = {"internal", "external", "local"}
TIMEOUT_KEYS = {
    "timeout": "timeoutsessions",
    "silent": "silenttimeoutsessions",
    "offer": "offertimeoutsessions",
    "final": "finaltimeoutsessions",
}


def read_stats():
    deadline = time.monotonic() + TIMEOUT
    data = bytearray()
    with socket.create_connection(("127.0.0.1", 2224), TIMEOUT) as sock:
        sock.sendall(b"list jsonstats\n")
        while len(data) <= MAX_BYTES:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            sock.settimeout(remaining)
            chunk = sock.recv(min(65536, MAX_BYTES + 1 - len(data)))
            if not chunk:
                return json.loads(data)
            data.extend(chunk)
    raise ValueError("oversized reply")


def count(mapping, key):
    value = mapping[key]
    if type(value) is not int or value < 0:
        raise ValueError("invalid count")
    return value


def render(stats):
    current = stats["currentstatistics"]
    total = stats["totalstatistics"]
    lines = []

    def family(name, kind, help_text, values):
        name = "nethvoice_proxy_rtpengine_" + name
        lines.extend([f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"])
        lines.extend(f"{name}{labels} {value}" for labels, value in values)

    for name, kind, help_text, source, key in (
        ("sessions", "gauge", "Current relay sessions", current, "sessionstotal"),
        ("transcoded_media", "gauge", "Media currently being transcoded", current, "transcodedmedia"),
        ("uptime_seconds", "gauge", "Seconds since RTPengine started", total, "uptime"),
        ("relayed_packets_total", "counter", "Packets counted by the relay, including packets dropped before forwarding",
         total, "relayedpackets"),
        ("packet_errors_total", "counter", "Packet processing errors in the relay", total, "relayedpacketerrors"),
        ("rejected_sessions_total", "counter", "Rejected relay sessions", total, "rejectedsessions"),
    ):
        family(name, kind, help_text, [("", count(source, key))])
    family("session_timeouts_total", "counter", "Relay sessions closed by timeout", [
        (f'{{reason="{reason}"}}', count(total, key)) for reason, key in TIMEOUT_KEYS.items()
    ])
    pools = {}
    if not isinstance(stats["interfaces"], list):
        raise ValueError("invalid interface list")
    for interface in stats["interfaces"]:
        role = interface["name"]
        if role not in ROLES:
            continue
        free = count(interface["ports"], "free")
        capacity = count(interface["ports"], "totals")
        if free > capacity or role in pools:
            raise ValueError("invalid role pool")
        pools[role] = (free, capacity)
    if not pools:
        raise ValueError("missing role pools")
    for idx, name in enumerate(("ports_free", "ports_capacity")):
        family(name, "gauge", "UDP ports " + ("available" if idx == 0 else "configured") + " by interface role", [
            (f'{{role="{role}"}}', pools[role][idx]) for role in sorted(pools)
        ])
    return "\n".join(lines) + "\n"


def collect(read=read_stats):
    try:
        return render(read())
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        # The reply includes local addresses and other private data.
        raise CheckUnavailable("RTPengine statistics unavailable or invalid") from None
