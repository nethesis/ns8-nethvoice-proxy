#
# Copyright (C) 2026 Nethesis S.r.l.
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""Aggregate local SIP proxy statistics without routing or subscriber labels."""

from .kamailio import rpc
from .runner import CheckUnavailable

MAX_BYTES = 1024 * 1024
PREFIX = "nethvoice_proxy_kamailio_"
STATES = {"A": "active", "I": "inactive", "T": "trying", "D": "disabled"}
STATS = (
    ("shmem.free_size", "shared_memory_free_bytes", "Available shared memory in bytes", "gauge"),
    ("shmem.total_size", "shared_memory_capacity_bytes", "Shared memory capacity in bytes", "gauge"),
    ("tcp.connect_failed", "tcp_connect_failures_total", "Failed outbound TCP connection attempts", "counter"),
    ("tcp.con_reset", "tcp_resets_total", "Resets received on established TCP connections", "counter"),
)


def number(record, key):
    value = record.get(key) if isinstance(record, dict) else None
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 20:
        value = int(value)
    if type(value) is not int or value < 0:
        raise CheckUnavailable("Missing or invalid Kamailio numeric statistic")
    return value


def scalar(name, help_text, kind, value):
    name = PREFIX + name
    return f"# HELP {name} {help_text}\n# TYPE {name} {kind}\n{name} {value}\n"


def collect_tm(call=rpc):
    result = call("tm.stats", [], max_bytes=MAX_BYTES)
    return scalar("transactions", "Current SIP transactions", "gauge", number(result, "current")) + scalar(
        "waiting_transactions", "Current transactions waiting for cleanup", "gauge", number(result, "waiting")
    )


def collect_stats(call=rpc):
    result = call("stats.fetch", [s[0] for s in STATS], max_bytes=MAX_BYTES)
    return "".join(scalar(name, description, kind, number(result, field)) for field, name, description, kind in STATS)


def collect_dispatcher(call=rpc):
    result = call("dispatcher.list", ["short"], max_bytes=MAX_BYTES)
    count = number(result, "NRSETS")
    records = result.get("RECORDS")
    if not isinstance(records, list) or len(records) != count:
        raise CheckUnavailable("Incomplete dispatcher sets")
    states = dict.fromkeys(STATES.values(), 0)
    try:
        for record in records:
            targets = record["SET"]["TARGETS"]
            if not isinstance(targets, list):
                raise ValueError
            for target in targets:
                flags = target["DEST"]["FLAGS"]
                if not isinstance(flags, str) or len(flags) != 2 or flags[1] not in "PX":
                    raise ValueError
                states[STATES[flags[0]]] += 1
    except (KeyError, TypeError, ValueError):
        raise CheckUnavailable("Invalid dispatcher destination state") from None
    name = PREFIX + "dispatcher_destinations"
    lines = [f"# HELP {name} Loaded routing entries by dispatcher state", f"# TYPE {name} gauge"]
    lines.extend(f'{name}{{state="{state}"}} {total}' for state, total in states.items())
    return "\n".join(lines) + "\n"
