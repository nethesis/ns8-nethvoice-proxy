import io
import runpy
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parents[2] / "imageroot"
sys.path.insert(0, str(ROOT / "pypkg"))
from proxymetrics import kamailio, kamailio_stats, rtpengine, systemd


def stats():
    return {
        "currentstatistics": {"sessionstotal": 2, "transcodedmedia": 0},
        "totalstatistics": dict.fromkeys(
            ["uptime", "relayedpackets", "relayedpacketerrors", "rejectedsessions",
             *rtpengine.TIMEOUT_KEYS.values()], 0),
        "interfaces": [
            {"name": role, "address": "private-address", "ports": {"free": 5, "totals": 10}}
            for role in ("internal", "external", "local")
        ],
    }


class RelayTests(unittest.TestCase):
    def test_role_aliases_and_reset(self):
        reply = stats()
        reply["totalstatistics"]["relayedpackets"] = 400
        text = rtpengine.collect(lambda: reply)
        self.assertIn("relayed_packets_total 400\n", text)
        self.assertIn('ports_free{role="local"} 5\n', text)
        self.assertIn('ports_capacity{role="external"} 10\n', text)
        self.assertEqual(len([s for s in text.splitlines() if not s.startswith("#")]), 16)
        self.assertNotIn("private-address", text)
        self.assertIn("relayed_packets_total 0\n", rtpengine.render(stats()))

    def test_socket_read_is_bounded(self):
        with patch.object(rtpengine.socket, "create_connection") as connect:
            sock = connect.return_value.__enter__.return_value
            sock.recv.side_effect = [b'{"test":', b'5}', b'']
            self.assertEqual(rtpengine.read_stats(), {"test": 5})
            sock.sendall.assert_called_once_with(b"list jsonstats\n")
            with patch.object(rtpengine, "MAX_BYTES", 8):
                sock.recv.side_effect = [b'012345678']
                with self.assertRaises(rtpengine.CheckUnavailable):
                    rtpengine.collect()
            sock.recv.side_effect = TimeoutError
            with self.assertRaises(rtpengine.CheckUnavailable):
                rtpengine.collect()

    def test_entrypoint_isolates_bad_reply(self):
        reply = stats()
        reply["interfaces"][0]["ports"]["free"] = "private-address"
        output, error = io.StringIO(), io.StringIO()
        collect = rtpengine.collect
        with patch.object(rtpengine, "collect", lambda: collect(lambda: reply)), \
             patch.object(kamailio, "collect", return_value=""), \
             patch.object(systemd, "collect", return_value=""), \
             patch.multiple(kamailio_stats, collect_tm=MagicMock(return_value=""),
                            collect_stats=MagicMock(return_value=""), collect_dispatcher=MagicMock(return_value="")), \
             redirect_stdout(output), redirect_stderr(error):
            runpy.run_path(str(ROOT / "bin/export-metrics"), run_name="__main__")
        self.assertIn('collector="rtpengine"} 0', output.getvalue())
        self.assertIn('collector="kamailio"} 1', output.getvalue())
        self.assertNotIn("private-address", error.getvalue() + output.getvalue())
        self.assertNotIn("nethvoice_proxy_rtpengine_", output.getvalue())
