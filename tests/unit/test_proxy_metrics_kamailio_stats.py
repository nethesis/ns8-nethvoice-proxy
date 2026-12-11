#
# Copyright (C) 2026 Nethesis S.r.l.
# SPDX-License-Identifier: GPL-3.0-or-later
#

import http.server
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "imageroot" / "pypkg"))

from proxymetrics import kamailio, kamailio_stats as stats
from proxymetrics.runner import CheckUnavailable


class RuntimeTest(unittest.TestCase):
    def test_waiting_is_an_independent_gauge(self):
        call = Mock(return_value={"current": 3, "waiting": 2})
        output = stats.collect_tm(call)
        self.assertIn("kamailio_transactions 3\n", output)
        self.assertIn("kamailio_waiting_transactions 2\n", output)
        call.assert_called_once_with("tm.stats", [], max_bytes=stats.MAX_BYTES)

    def test_snapshot_and_daemon_restart(self):
        fields = ["shmem.free_size", "shmem.total_size", "tcp.connect_failed", "tcp.con_reset"]
        for failures in ("4294967298", "0"):
            call = Mock(return_value=dict(zip(fields, ["100", "300", failures, "1"])))
            output = stats.collect_stats(call)
            self.assertIn("kamailio_tcp_connect_failures_total %s\n" % failures, output)
            self.assertIn("kamailio_shared_memory_free_bytes 100\n", output)
            self.assertIn("kamailio_shared_memory_capacity_bytes 300\n", output)
            self.assertIn("kamailio_tcp_resets_total 1\n", output)
            call.assert_called_once_with("stats.fetch", fields, max_bytes=stats.MAX_BYTES)

    def test_missing_and_invalid_statistics(self):
        for result in ({}, {"current": 0, "waiting": False}, {"current": -1, "waiting": 0}):
            with self.subTest(result=result), self.assertRaises(CheckUnavailable):
                stats.collect_tm(Mock(return_value=result))
        with self.assertRaises(CheckUnavailable):
            stats.collect_stats(Mock(return_value={"shmem.free_size": "0"}))

    def test_dispatcher_counts_each_entry_without_identifiers(self):
        def group(*flags):
            return {"SET": {"TARGETS": [
                {"DEST": {"FLAGS": f, "URI": "sip:subscriber.invalid"}} for f in flags
            ]}}
        call = Mock(return_value={"NRSETS": 2, "RECORDS": [group("AX", "TP"), group("AP", "IX", "DX")]})
        output = stats.collect_dispatcher(call)
        call.assert_called_once_with("dispatcher.list", ["short"], max_bytes=stats.MAX_BYTES)
        for state, total in (("active", 2), ("trying", 1), ("inactive", 1), ("disabled", 1)):
            self.assertIn(f'dispatcher_destinations{{state="{state}"}} {total}\n', output)
        self.assertNotIn("subscriber", output)

    def test_invalid_dispatcher_cannot_look_empty(self):
        for record in ({}, {"NRSETS": 1, "RECORDS": []},
                       {"NRSETS": 1, "RECORDS": [{"SET": {"TARGETS": "sensitive"}}]},
                       {"NRSETS": 1, "RECORDS": [{"SET": {"TARGETS": [{"DEST": {"FLAGS": "sensitive"}}]}}]}):
            with self.subTest(record=record), self.assertRaises(CheckUnavailable) as ctx:
                stats.collect_dispatcher(Mock(return_value=record))
            self.assertNotIn("sensitive", str(ctx.exception))


class ReadTest(unittest.TestCase):
    def serve(self, status, body, delay=0, declared=None):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body) if declared is None else declared))
                self.end_headers()
                for byte in body:
                    try:
                        self.wfile.write(bytes([byte]))
                    except OSError:
                        break
                    if delay:
                        time.sleep(delay)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d/RPC" % server.server_port

    def test_only_known_empty_dispatcher_fault_is_zero(self):
        for message in ("No Destination Sets", "sensitive"):
            body = json.dumps({"id": 1, "jsonrpc": "2.0", "error": {"code": 500, "message": message}}).encode()
            url = self.serve(500, body)
            def call(method, params, **kwargs):
                return kamailio.rpc(method, params, url, **kwargs)
            if message == "sensitive":
                with self.assertRaises(CheckUnavailable) as ctx:
                    stats.collect_dispatcher(call)
                self.assertNotIn(message, str(ctx.exception))
            else:
                self.assertEqual(stats.collect_dispatcher(call).count("} 0\n"), 4)

    def test_short_body_with_valid_json_is_unavailable(self):
        body = b'{"jsonrpc":"2.0","id":1,"result":{"current":1,"waiting":0}}'
        for declared, message in ((len(body) + 1, "Incomplete"), (4097, "exceeded")):
            url = self.serve(200, body, declared=declared)
            with self.subTest(declared=declared), self.assertRaisesRegex(CheckUnavailable, message):
                kamailio.rpc("tm.stats", [], url, max_bytes=4096)

    def test_body_limit_and_absolute_deadline(self):
        for limit, delay in ((8, 0), (4096, .02)):
            url = self.serve(200, b'{"id":1,"jsonrpc":"2.0","result":{"current":1,"waiting":0}}', delay)
            with patch.object(kamailio, "TIMEOUT", .1), self.assertRaises(CheckUnavailable):
                kamailio.rpc("tm.stats", [], url, max_bytes=limit)


if __name__ == "__main__":
    unittest.main()
