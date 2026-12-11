#
# Copyright (C) 2026 Nethesis S.r.l.
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""Trunk registrations relayed by Kamailio for the NethVoice instances.

Used by the NethVoiceTrunkUnreachable alert (etc/metrics/alert-rules/proxy-telephony.yml):

- nethvoice_proxy_trunk_registration_status_code{nethvoice,trunk}: SIP code of
  the last answer, 408 when the provider did not answer
- nethvoice_proxy_trunk_options_status_code{nethvoice,trunk}: SIP code of the
  last answer to the OPTIONS (qualify) of an IP trunk, 408 when the provider
  did not answer. Any other code means the provider is alive.

Kamailio stores the last answer in the nvtrunkreg htable with key
"<Asterisk address>|<To user>@<To domain>" (kamailio.cfg, route
NV_TRUNK_REG_REPLY), and in the nvtrunkopt htable with key
"<Asterisk address>|<host>:<port>" of the To URI (route NV_TRUNK_OPT_TAG).
The Asterisk address "<ip>:<port>" is the source of the request, the same
as a dispatcher destination: it is mapped to the NethVoice module id with
the dispatcher table, where the description is the NethVoice MODULE_ID.
The dispatcher set id is not used: an instance has several sets (its
domain and each trunk routing rule) and the set Kamailio matches can change
when the sets change. Entries of an address that is not in the table belong
to a removed instance and are skipped. Only UDP is tracked: see route
NV_TRUNK_REG_TAG.
"""

import concurrent.futures
import http.client
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.parse

from .runner import CheckUnavailable

TIMEOUT = 4
RPC_URL = "http://127.0.0.1:5060/RPC"
REGISTRATIONS = "nvtrunkreg"
OPTIONS = "nvtrunkopt"


def escape(value):
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _stop_read(sock):
    # A peer can keep sending small chunks faster than the socket idle timeout.
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def rpc(method, params, url=RPC_URL, *, max_bytes=None):
    """Call the module's loopback RPC endpoint directly, bypassing HTTP proxies."""
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": 1})
    dest = urllib.parse.urlsplit(url)
    conn = http.client.HTTPConnection(dest.hostname, dest.port, timeout=TIMEOUT)
    end = time.monotonic() + TIMEOUT
    timer = None
    try:
        conn.connect()
        if max_bytes is not None:
            timer = threading.Timer(max(0, end - time.monotonic()), _stop_read, (conn.sock,))
            timer.start()
        conn.request("POST", dest.path, body, {"Content-Type": "application/json"})
        with conn.getresponse() as response:
            status = response.status
            declared = response.length
            if max_bytes is not None and declared is not None and declared > max_bytes:
                raise CheckUnavailable("Kamailio JSON-RPC response exceeded its limit")
            data = response.read() if max_bytes is None else response.read(max_bytes + 1)
            if max_bytes is not None and declared is not None and len(data) != declared:
                raise CheckUnavailable("Incomplete Kamailio JSON-RPC response")
            if max_bytes is not None and (len(data) > max_bytes or time.monotonic() >= end):
                raise CheckUnavailable("Kamailio JSON-RPC response exceeded its limit")
        try:
            answer = json.loads(data)
        except (ValueError, RecursionError):
            answer = None
        if max_bytes is not None and (not isinstance(answer, dict) or answer.get("jsonrpc") != "2.0"
                                      or type(answer.get("id")) is not int or answer["id"] != 1):
            raise CheckUnavailable("Invalid Kamailio JSON-RPC reply")
        error = answer.get("error") if isinstance(answer, dict) else None
        if status != 200 or error is not None:
            message = error.get("message") if isinstance(error, dict) else None
            if (method == "dispatcher.list" and status in (200, 500)
                    and message == "No Destination Sets" and error.get("code") == 500):
                return {"NRSETS": 0, "RECORDS": []}
            # Only the legacy trunk collector exposes the daemon's error message.
            reason = "HTTP %d" % status if status != 200 else "RPC error"
            if max_bytes is None and message:
                reason = message
            raise CheckUnavailable("Kamailio JSON-RPC %s failed: %s" % (method, reason))
        if not isinstance(answer, dict) or "result" not in answer:
            raise CheckUnavailable("Invalid Kamailio JSON-RPC reply")
        return answer["result"]
    except (OSError, http.client.HTTPException):
        raise CheckUnavailable("Kamailio JSON-RPC not reachable") from None
    finally:
        if timer is not None:
            timer.cancel()
        conn.close()


def read_entries(table, call=rpc):
    """Return {key: value} of an htable."""
    entries = {}
    for bucket in call("htable.dump", [table]) or []:
        for item in bucket.get("slot") or []:
            entries[item.get("name")] = item.get("value")
    return entries


def destination_address(destination):
    """Return "<host>:<port>" of a dispatcher destination URI, e.g. "sip:10.5.4.1:20999"."""
    address = destination.strip()
    address = address.split(":", 1)[1] if address.lower().startswith(("sip:", "sips:")) else address
    address = address.split(";")[0].rpartition("@")[2]
    host, _, port = address.partition(":")
    return "%s:%s" % (host, port or "5060") if host else ""


def read_instances(run=subprocess.run):
    """Return {Asterisk address: NethVoice module id} from the dispatcher table."""
    script = 'exec psql -tA -F "|" -U "$POSTGRES_USER" "$POSTGRES_DB" -c "SELECT destination, description FROM dispatcher"'
    result = run(
        ["podman", "exec", "postgres", "sh", "-c", script],
        check=True,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
    )
    instances = {}
    for line in result.stdout.splitlines():
        destination, _, description = line.partition("|")
        address = destination_address(destination)
        if address and description.strip():
            instances[address] = description.strip()
    return instances


def codes_by_trunk(entries, instances, table):
    """Return {(nethvoice, trunk): SIP code} of the htable entries."""
    codes = {}
    for key in sorted(entries, key=str):
        address, _, trunk = str(key).partition("|")
        try:
            code = int(entries[key])
        except (TypeError, ValueError):
            code = None
        if not trunk or code is None:
            print("kamailio: unexpected %s entry %r skipped" % (table, key), file=sys.stderr)
            continue
        if address not in instances:
            # Instance removed: its entries stay in the htable until autoexpire
            continue
        codes[(instances[address], trunk)] = code
    return codes


def render(entries, instances, options=None):
    """Return the metrics in the Prometheus text format.

    entries: nvtrunkreg htable, options: nvtrunkopt htable.
    """
    codes = []
    for (nethvoice, trunk), code in sorted(codes_by_trunk(entries, instances, REGISTRATIONS).items()):
        labels = 'nethvoice="%s",trunk="%s"' % (escape(nethvoice), escape(trunk))
        codes.append("nethvoice_proxy_trunk_registration_status_code{%s} %d" % (labels, code))
    qualify = []
    for (nethvoice, trunk), code in sorted(codes_by_trunk(options or {}, instances, OPTIONS).items()):
        labels = 'nethvoice="%s",trunk="%s"' % (escape(nethvoice), escape(trunk))
        qualify.append("nethvoice_proxy_trunk_options_status_code{%s} %d" % (labels, code))
    lines = [
        "# HELP nethvoice_proxy_trunk_registration_status_code SIP code of the last answer to the trunk registration, 408 without answer",
        "# TYPE nethvoice_proxy_trunk_registration_status_code gauge",
        *codes,
        "# HELP nethvoice_proxy_trunk_options_status_code SIP code of the last answer to the OPTIONS of an IP trunk, 408 without answer",
        "# TYPE nethvoice_proxy_trunk_options_status_code gauge",
        *qualify,
    ]
    return "\n".join(lines) + "\n"


def collect(entries=read_entries, instances=read_instances):
    # The reads do not depend on each other: in parallel, a slow Kamailio or
    # postgres costs one TIMEOUT, not three
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        registrations = pool.submit(entries, REGISTRATIONS)
        options = pool.submit(entries, OPTIONS)
        mapping = pool.submit(instances)
        return render(registrations.result(), mapping.result(), options.result())
