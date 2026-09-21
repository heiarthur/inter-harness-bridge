import unittest
import os
import tempfile
import json
from bridge.storage import (
    write_handoff_markdown,
    write_spool_message,
    read_spool_message
)
from bridge.schema import generate_message_id, SCHEMA_VERSION


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.vault_dir = os.path.join(self.tmp_dir.name, "vault")
        self.spool_dir = os.path.join(self.tmp_dir.name, "spool")
        os.makedirs(self.vault_dir, exist_ok=True)
        os.makedirs(self.spool_dir, exist_ok=True)

        os.environ["INTER_HARNESS_VAULT_DIR"] = self.vault_dir
        os.environ["INTER_HARNESS_SPOOL_DIR"] = self.spool_dir

    def tearDown(self):
        os.environ.pop("INTER_HARNESS_VAULT_DIR", None)
        os.environ.pop("INTER_HARNESS_SPOOL_DIR", None)
        self.tmp_dir.cleanup()

    def test_handoff_markdown_generation(self):
        git_info = {"repo": "test_repo", "branch": "main", "commit": "1234567"}
        abs_path, rel_path = write_handoff_markdown(
            sender="test_sender",
            receiver="test_receiver",
            subject="Assunto de teste unitario",
            action="REVIEW",
            git_info=git_info,
            details="Instrucoes de teste"
        )
        self.assertTrue(os.path.exists(abs_path))
        self.assertTrue(rel_path.startswith("00 - Inbox/Handoff_test_sender_para_test_receiver_"))

        with open(abs_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("Assunto de teste unitario", content)
        self.assertIn("`test_repo` @ `main` (`1234567`)", content)

    def test_spool_message_write_and_read(self):
        from datetime import datetime, timedelta
        msg_id = generate_message_id()
        payload = {
            "schema": SCHEMA_VERSION,
            "id": msg_id,
            "depth": 0,
            "auto": False,
            "from": {"agent": "antigravity", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
            "to": {"agent": "unit_test_agent", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
            "action": "FYI",
            "subject": "Spool write and read test",
            "handoff": "00 - Inbox/Handoff_test.md",
            "git": {"repo": "test", "branch": "test", "commit": "test"},
            "expires_at": (datetime.now() + timedelta(days=1)).isoformat()
        }

        spool_path = write_spool_message(payload)
        self.assertTrue(os.path.exists(spool_path))

        read_msg = read_spool_message("unit_test_agent", clear=True)
        self.assertIsNotNone(read_msg)
        self.assertEqual(read_msg["id"], msg_id)
        self.assertEqual(read_msg["subject"], "Spool write and read test")

        # After clearing, read should return None
        read_again = read_spool_message("unit_test_agent")
        self.assertIsNone(read_again)

    def test_fifo_queue_multi_message_ordering(self):
        """Testa se múltiplas mensagens em rajada preservam ordem FIFO estrita (F1/R1)."""
        from datetime import datetime, timedelta
        import time

        ids = []
        for i in range(3):
            m_id = generate_message_id()
            ids.append(m_id)
            p = {
                "schema": SCHEMA_VERSION,
                "id": m_id,
                "depth": 0,
                "auto": False,
                "from": {"agent": "antigravity", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
                "to": {"agent": "fifo_agent", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
                "action": "FYI",
                "subject": f"Mensagem {i}",
                "handoff": "00 - Inbox/Handoff_test.md",
                "git": {"repo": "test", "branch": "test", "commit": "test"},
                "expires_at": (datetime.now() + timedelta(days=1)).isoformat()
            }
            write_spool_message(p)
            time.sleep(0.01)

        # Deve consumir exatamente na ordem em que foram gravadas (FIFO)
        m0 = read_spool_message("fifo_agent", clear=True)
        self.assertIsNotNone(m0)
        self.assertEqual(m0["id"], ids[0])

        m1 = read_spool_message("fifo_agent", clear=True)
        self.assertIsNotNone(m1)
        self.assertEqual(m1["id"], ids[1])

        m2 = read_spool_message("fifo_agent", clear=True)
        self.assertIsNotNone(m2)
        self.assertEqual(m2["id"], ids[2])

        # Fila deve estar vazia
        self.assertIsNone(read_spool_message("fifo_agent"))


if __name__ == "__main__":
    unittest.main()
