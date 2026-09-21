import unittest
import os
import tempfile
import threading
import time
from bridge.awakener import signal_watcher, watch_for_message
from bridge.storage import write_spool_message
from bridge.schema import generate_message_id, SCHEMA_VERSION


class TestAwakener(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.spool_dir = os.path.join(self.tmp_dir.name, "spool")
        os.makedirs(self.spool_dir, exist_ok=True)
        os.environ["INTER_HARNESS_SPOOL_DIR"] = self.spool_dir

    def tearDown(self):
        os.environ.pop("INTER_HARNESS_SPOOL_DIR", None)
        self.tmp_dir.cleanup()

    def test_signal_and_watch(self):
        from datetime import datetime, timedelta
        msg_id = generate_message_id()
        payload = {
            "schema": SCHEMA_VERSION,
            "id": msg_id,
            "depth": 0,
            "auto": False,
            "from": {"agent": "claude", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
            "to": {"agent": "test_target", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
            "action": "FYI",
            "subject": "Signal and watch test",
            "handoff": "00 - Inbox/Handoff_test.md",
            "git": {"repo": "test", "branch": "test", "commit": "test"},
            "expires_at": (datetime.now() + timedelta(days=1)).isoformat()
        }

        def delayed_signal():
            time.sleep(0.3)
            write_spool_message(payload)
            signal_watcher("test_target")

        t = threading.Thread(target=delayed_signal)
        t.start()

        # Watch deve desbloquear e retornar a mensagem
        received = watch_for_message("test_target", timeout_seconds=5)
        t.join()

        self.assertIsNotNone(received)
        self.assertEqual(received["id"], msg_id)
        self.assertEqual(received["subject"], "Signal and watch test")


if __name__ == "__main__":
    unittest.main()
