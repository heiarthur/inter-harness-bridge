import hashlib
import json
import math
import uuid
from datetime import datetime, timezone

VERSION = "federation-bus/2.1"
MANAGERS = ("gemini_manager", "claude_manager", "codex_manager", "deepseek_manager")
SIGNALS = {"RUN_TASK", "RETRY_DELTA", "AUDIT_REQUEST", "ESCALATE_HUMAN", "TERMINATE"}
STATUSES = {"pending_routing", "pending_execution", "in_progress", "completed", "failed", "awaiting_human", "terminated"}

def now():
    return datetime.now(timezone.utc).isoformat()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def fingerprint(msg):
    keys = ("turn_id", "root_turn_id", "task_ref", "task_sha256", "report_ref", "report_sha256", "phase", "retry_target", "intent", "action_class", "payload_ref", "payload_sha256", "verification", "target", "workspace")
    return digest(json.dumps({k: msg.get(k) for k in keys}, sort_keys=True).encode())

def validate_turn_message(msg):
    if msg.get("schema") != VERSION:
        raise ValueError("Invalid schema")
    for key in ("turn_id", "timestamp", "intent", "correlation_id", "payload_ref", "workspace"):
        if not isinstance(msg.get(key), str) or not msg[key]:
            raise ValueError(f"Missing {key}")
    uuid.UUID(msg["turn_id"])
    uuid.UUID(msg['root_turn_id'])
    if msg.get('parent_turn_id') is None and msg['root_turn_id'] != msg['turn_id']:
        raise ValueError('Root turn must reference itself')
    for ref, sha in [('task_ref', 'task_sha256'), ('report_ref', 'report_sha256')]:
        if ref == 'report_ref' and msg.get(ref) is None and msg.get(sha) is None:
            continue
        if not isinstance(msg.get(ref), str) or not msg[ref]:
            raise ValueError('Missing provenance reference')
        h = msg.get(sha, '')
        if not isinstance(h, str) or len(h) != 64 or any(c not in '0123456789abcdef' for c in h):
            raise ValueError('Invalid provenance hash')
    if msg.get('phase') not in ('plan', 'write'):
        raise ValueError('Invalid phase')
    if msg.get("signal") not in SIGNALS or msg.get("status") not in STATUSES:
        raise ValueError("Invalid signal/status")
    if msg.get("sender") not in (*MANAGERS, "human", "bus") or msg.get("target") not in (*MANAGERS, "auto", "human_review", "terminate_completed"):
        raise ValueError("Invalid sender/target")
    if msg.get("action_class") not in {"read", "plan", "write", "credential", "destructive"}:
        raise ValueError("Invalid action class")
    if type(msg.get("depth")) is not int or msg["depth"] < 0:
        raise ValueError("Invalid depth")
    h = msg.get("payload_sha256", "")
    if len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
        raise ValueError("Invalid payload hash")
    v = msg.get("verification", {})
    if not isinstance(v.get("argv"), list) or any(not isinstance(x, str) or not x for x in v["argv"]):
        raise ValueError("Verification requires argv")
    if type(v.get("expected_exit_code")) is not int:
        raise ValueError("Invalid expected exit code")
    return msg

def validate_verdict(value):
    choices = {"next_target": (*MANAGERS, "human_review", "terminate_completed"),
               "semantic_integrity": ("resolve_legitimo", "altera_teste_indevido", "tautologia_ou_mock_vazio", "inconclusivo"),
               "risk_level": ("low_safe", "medium_review_needed", "high_critical")}
    for key, options in choices.items():
        answer = value[key]
        confidence = answer["confidence"]
        if answer["choice"] not in options or type(confidence) not in (int, float) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("Invalid Jev verdict")
    return value
