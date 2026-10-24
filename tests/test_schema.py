import unittest
from datetime import datetime, timedelta
from bridge.schema import (
    generate_message_id,
    validate_message,
    ValidationError,
    SCHEMA_VERSION
)


class TestSchema(unittest.TestCase):
    def setUp(self):
        self.valid_payload = {
            "schema": SCHEMA_VERSION,
            "id": generate_message_id(),
            "correlation_id": None,
            "depth": 0,
            "auto": False,
            "from": {"agent": "antigravity", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
            "to": {"agent": "claude", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"},
            "action": "REVIEW",
            "subject": "Auditoria de integridade da bridge",
            "handoff": "00 - Inbox/Handoff_teste.md",
            "git": {"repo": "Art2brain", "branch": "master", "commit": "1d2e2ef"},
            "acoes": [],
            "expires_at": (datetime.now() + timedelta(minutes=30)).isoformat()
        }

    def test_valid_payload_passes(self):
        validate_message(self.valid_payload)

    def test_invalid_schema_rejected(self):
        payload = dict(self.valid_payload)
        payload["schema"] = "invalid/99"
        with self.assertRaises(ValidationError):
            validate_message(payload)

    def test_loop_guard_depth_exceeded(self):
        payload = dict(self.valid_payload)
        payload["depth"] = 4
        with self.assertRaises(ValidationError):
            validate_message(payload)

    def test_request_approval_requires_sha256(self):
        payload = dict(self.valid_payload)
        payload["action"] = "REQUEST_APPROVAL"
        with self.assertRaises(ValidationError):
            validate_message(payload)

        payload["plan_sha256"] = "a" * 64
        validate_message(payload)

    def test_batch_done_and_dsh_agent_passes(self):
        payload = dict(self.valid_payload)
        payload["action"] = "BATCH_DONE"
        payload["from"] = {"agent": "dsh", "org": "automatu", "machine": "vps-hostinger"}
        payload["to"] = {"agent": "antigravity", "org": "automatu", "machine": "LAPTOP-2TVRKMK3"}
        validate_message(payload)


if __name__ == "__main__":
    unittest.main()

