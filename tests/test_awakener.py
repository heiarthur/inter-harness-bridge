import unittest
import os
import threading
import time
from bridge.awakener import signal_watcher, watch_for_message
from bridge.storage import write_spool_message
from bridge.schema import generate_message_id, SCHEMA_VERSION


class TestAwakener(unittest.TestCase):
    def setUp(self):
        from bridge.storage import SPOOL_DIR
        for fname in ("inbox_test_target.json", "trigger_test_target.signal"):
            p = os.path.join(SPOOL_DIR, fname)
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass

    def tearDown(self):
        self.setUp()

    def test_signal_and_watch(self):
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
            "expires_at": "2026-09-20T23:59:59"
        }

        # Thread para disparar a mensagem após 0.5s
        def delayed_signal():
            time.sleep(0.5)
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
