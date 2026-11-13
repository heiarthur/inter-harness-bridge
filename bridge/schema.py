import os
import re
import secrets
import hashlib
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional

SCHEMA_VERSION = "inter-harness/1"
MAX_DEPTH = 3
VALID_ACTIONS = ("FYI", "REVIEW", "AUDIT", "REQUEST_APPROVAL", "BATCH_DONE")
VALID_CLASSES = ("read", "write", "credential", "destructive")
VALID_AGENTS = ("antigravity", "claude", "codex", "dsh")
AGENT_ALIASES = {
    "cortex": "codex",
    "gemini": "antigravity",
    "deepseek": "dsh",
}


def normalize_agent(name: str) -> str:
    """Normaliza identificador de harness resolvendo aliases históricos (ex.: cortex -> codex)."""
    cleaned = (name or "").strip().lower()
    return AGENT_ALIASES.get(cleaned, cleaned)


class ValidationError(Exception):
    """Exceção levantada quando um payload não obedece ao contrato inter-harness/1."""
    pass


def generate_message_id(dt: Optional[datetime] = None) -> str:
    """Gera um identificador único no padrão ih_YYYYMMDDTHHMMSS_<6hex>."""
    if dt is None:
        dt = datetime.now()
    ts = dt.strftime("%Y%m%dT%H%M%S")
    rand_suffix = secrets.token_hex(3)
    return f"ih_{ts}_{rand_suffix}"


def compute_file_sha256(filepath: str) -> str:
    """Calcula o hash SHA-256 do arquivo fornecido."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Arquivo não encontrado para cálculo de SHA-256: {filepath}")
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def validate_message(data: Dict[str, Any]) -> None:
    """
    Valida um dicionário de mensagem contra as regras do contrato inter-harness/1.
    Levanta ValidationError se houver inconsistências.
    """
    if not isinstance(data, dict):
        raise ValidationError("O payload da mensagem deve ser um objeto JSON (dict).")

    if data.get("schema") != SCHEMA_VERSION:
        raise ValidationError(f"Schema inválido: '{data.get('schema')}'. Esperado: '{SCHEMA_VERSION}'.")

    msg_id = data.get("id")
    if not msg_id or not re.match(r"^ih_\d{8}T\d{6}_[0-9a-f]{6}$", msg_id):
        raise ValidationError(f"ID de mensagem inválido: '{msg_id}'. Padrão esperado: 'ih_YYYYMMDDTHHMMSS_<6hex>'.")

    depth = data.get("depth", 0)
    if not isinstance(depth, int) or depth < 0:
        raise ValidationError(f"depth inválido: '{depth}'. Deve ser um inteiro >= 0.")
    if depth > MAX_DEPTH:
        raise ValidationError(f"Guarda de laço acionada: depth {depth} excede o limite máximo permitido ({MAX_DEPTH}).")

    if "auto" not in data or not isinstance(data["auto"], bool):
        raise ValidationError("O campo 'auto' é obrigatório e deve ser booleano.")

    for participant in ("from", "to"):
        part_data = data.get(participant)
        if not isinstance(part_data, dict):
            raise ValidationError(f"Campo '{participant}' deve ser um objeto com agent, org e machine.")
        for field in ("agent", "org", "machine"):
            val = part_data.get(field)
            if not val or not isinstance(val, str):
                raise ValidationError(f"Campo '{participant}.{field}' é obrigatório e deve ser string.")
            if field == "agent" and not re.match(r"^[a-zA-Z0-9_\-\.]+$", val):
                raise ValidationError(f"Identificador de agente inválido em '{participant}.agent': '{val}'.")

    action = data.get("action")
    if action not in VALID_ACTIONS:
        raise ValidationError(f"Ação inválida: '{action}'. Válidas: {', '.join(VALID_ACTIONS)}.")

    subject = data.get("subject")
    if not subject or not isinstance(subject, str) or "\n" in subject or len(subject) > 200:
        raise ValidationError("O campo 'subject' deve ser uma string de linha única com até 200 caracteres.")

    handoff = data.get("handoff")
    if not handoff or not isinstance(handoff, str):
        raise ValidationError("O campo 'handoff' é obrigatório e deve ser o caminho relativo do arquivo no vault.")

    git_info = data.get("git")
    if not isinstance(git_info, dict):
        raise ValidationError("O campo 'git' é obrigatório e deve conter repo, branch e commit.")
    for field in ("repo", "branch", "commit"):
        if not git_info.get(field) or not isinstance(git_info[field], str):
            raise ValidationError(f"Campo 'git.{field}' é obrigatório.")

    if action == "REQUEST_APPROVAL":
        sha = data.get("plan_sha256")
        if not sha or not isinstance(sha, str) or len(sha) != 64:
            raise ValidationError("Ações 'REQUEST_APPROVAL' exigem 'plan_sha256' válido (64 caracteres hexadecimais).")

    acoes = data.get("acoes", [])
    if not isinstance(acoes, list):
        raise ValidationError("O campo 'acoes' deve ser uma lista.")
    for acao in acoes:
        if not isinstance(acao, dict):
            raise ValidationError("Cada item em 'acoes' deve ser um objeto.")
        if acao.get("classe") not in VALID_CLASSES:
            raise ValidationError(f"Classe de ação inválida: '{acao.get('classe')}'. Válidas: {', '.join(VALID_CLASSES)}.")
        if not acao.get("maquina") or not acao.get("comando"):
            raise ValidationError("Cada ação deve conter 'maquina' e 'comando'.")

    expires_at = data.get("expires_at")
    if not expires_at or not isinstance(expires_at, str):
        raise ValidationError("O campo 'expires_at' é obrigatório em formato ISO-8601.")
    try:
        datetime.fromisoformat(expires_at)
    except Exception as e:
        raise ValidationError(f"Formato inválido para 'expires_at': {e}")


def is_expired(expires_at_str: str) -> bool:
    """Verifica se o timestamp ISO-8601 já expirou em relação ao tempo atual."""
    try:
        exp_dt = datetime.fromisoformat(expires_at_str)
        now = datetime.now(timezone.utc) if exp_dt.tzinfo else datetime.now()
        return now > exp_dt
    except Exception:
        return True
