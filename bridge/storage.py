import os
import re
import glob
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from bridge.schema import is_expired, normalize_agent, SCHEMA_VERSION

VAULT_PRIMARY = r"C:\Users\arthu\Obsidian Vault\Art2Brain"
VAULT_JUNCTION = r"C:\Users\arthu\Vault\Art2Brain"

CHANNEL_ROLES: Dict[str, Dict[str, Any]] = {
    "arthur": {
        "label": "Arthur",
        "role": "Ordenação & Aprovação",
        "kind": "human",
        "tone": "#cbd5e1",
        "status": "active",
    },
    "antigravity": {
        "label": "Antigravity",
        "role": "Harness Principal (Dia a Dia & Orquestração)",
        "kind": "primary",
        "tone": "#c4a7ff",
        "status": "active",
    },
    "claude": {
        "label": "Claude Code",
        "role": "Dev, Gestão, Versionamento & Auditoria",
        "kind": "peer",
        "tone": "#ffba91",
        "status": "rejoining",
    },
    "codex": {
        "label": "Codex",
        "role": "Dev, Revisão & Auditoria (alias cortex)",
        "kind": "peer",
        "tone": "#77d5be",
        "status": "active",
    },
    "dsh": {
        "label": "DeepSeek (DSH)",
        "role": "API Baixo Custo & Observador",
        "kind": "api",
        "tone": "#8ab4ff",
        "status": "active",
    },
}


def get_vault_root() -> str:
    env_v = os.environ.get("INTER_HARNESS_VAULT_DIR")
    if env_v:
        return env_v
    return VAULT_PRIMARY if os.path.exists(VAULT_PRIMARY) else VAULT_JUNCTION


def get_inbox_dir() -> str:
    return os.path.join(get_vault_root(), "00 - Inbox")


def get_inbox_index_file() -> str:
    return os.path.join(get_inbox_dir(), "Inbox.md")


def get_spool_dir() -> str:
    env_s = os.environ.get("INTER_HARNESS_SPOOL_DIR")
    if env_s:
        return env_s
    return os.path.expanduser(r"~\.inter-harness\spool")


def get_archive_dir() -> str:
    return os.path.join(get_spool_dir(), "archive")


# Aliases mantidos para compatibilidade
VAULT_ROOT = get_vault_root()
INBOX_DIR = get_inbox_dir()
INBOX_INDEX_FILE = get_inbox_index_file()
SPOOL_DIR = get_spool_dir()
ARCHIVE_DIR = get_archive_dir()


def ensure_directories() -> None:
    """Garante que as pastas de inbox do vault e do spool local existam."""
    os.makedirs(get_inbox_dir(), exist_ok=True)
    os.makedirs(get_spool_dir(), exist_ok=True)
    os.makedirs(get_archive_dir(), exist_ok=True)


def write_handoff_markdown(
    sender: str,
    receiver: str,
    subject: str,
    action: str,
    git_info: Dict[str, Any],
    details: Optional[str] = None,
    proposed_actions: Optional[List[Dict[str, Any]]] = None,
    dt: Optional[datetime] = None
) -> Tuple[str, str]:
    """
    Gera o arquivo Markdown canônico de handoff em 00 - Inbox/ e atualiza o Inbox.md.
    Retorna (caminho_absoluto, caminho_relativo_no_vault).
    """
    ensure_directories()
    inbox_dir = get_inbox_dir()
    index_file = get_inbox_index_file()

    if dt is None:
        dt = datetime.now()

    timestamp_str = dt.strftime("%Y-%m-%d %H:%M:%S")
    slug_ts = dt.strftime("%Y%m%d_%H%M%S")
    filename = f"Handoff_{sender}_para_{receiver}_{slug_ts}.md"
    filepath = os.path.join(inbox_dir, filename)
    relative_path = f"00 - Inbox/{filename}"

    repo_display = f"`{git_info.get('repo', 'N/A')}` @ `{git_info.get('branch', 'N/A')}` (`{git_info.get('commit', '0000000')}`)"

    acoes_md = "- Nenhuma ação de escrita proposta."
    if proposed_actions:
        linhas = []
        for ac in proposed_actions:
            linhas.append(f"- **[{ac.get('classe', 'read').upper()}]** (`{ac.get('maquina', 'local')}`): `{ac.get('comando', '')}`")
        acoes_md = "\n".join(linhas)

    detalhes_md = details.strip() if details else "Sem detalhes adicionais informados."

    markdown_content = f"""# 🤝 Handoff Agêntico — {timestamp_str}

**Origem**: `{sender}` ➔ **Destino**: `{receiver}`
**Ação Solicitada**: `{action}`
**Repositório & Branch**: {repo_display}
**Assunto**: {subject}

---

## 🎯 Contexto & Instruções
{detalhes_md}

---

## 📋 Ações Propostas (`acoes`)
{acoes_md}

---
*Registrado automaticamente via Inter-Harness Bridge (Protocolo `inter-harness/1`).*
*Ground Truth canônico em Git: `[[{filename[:-3]}]]`.*
"""

    with open(filepath, "w", encoding="utf-8") as f:
        f.write(markdown_content)

    # Atualiza Inbox.md sob a seção ## 🤝 Handoffs Ativos & Em Andamento
    inbox_entry = f"- 🤝 [[{filename[:-3]}]] — Handoff `{sender}` ➔ `{receiver}` ({timestamp_str}): {subject}\n"
    if os.path.exists(index_file):
        try:
            with open(index_file, "r", encoding="utf-8") as f:
                content = f.read()
            marker = "## 🤝 Handoffs Ativos & Em Andamento\n\n"
            idx = content.find(marker)
            if idx != -1:
                insert_at = idx + len(marker)
                new_content = content[:insert_at] + inbox_entry + content[insert_at:]
            else:
                new_content = content + "\n" + inbox_entry

            with open(index_file, "w", encoding="utf-8") as f:
                f.write(new_content)
        except Exception:
            pass

    # Auto-commit no Git do Vault para consolidar Ground Truth sem trabalho manual
    vault_root = get_vault_root()
    if os.path.exists(os.path.join(vault_root, ".git")):
        try:
            import subprocess
            subprocess.run(
                ["git", "-C", vault_root, "add", filepath, index_file],
                capture_output=True,
                timeout=5
            )
            subj_clean = subject.replace('"', '').replace("'", "")[:60]
            subprocess.run(
                ["git", "-C", vault_root, "commit", "-m", f"docs(handoff): {sender} -> {receiver}: {subj_clean}"],
                capture_output=True,
                timeout=5
            )
        except Exception:
            pass

    return filepath, relative_path


def write_spool_message(message: Dict[str, Any]) -> str:
    """
    Grava o payload JSON efêmero na fila (FIFO) do destinatário e arquiva no histórico.
    Retorna o caminho do arquivo na fila.
    """
    ensure_directories()
    spool_dir = get_spool_dir()
    archive_dir = get_archive_dir()

    recipient = message.get("to", {}).get("agent", "unknown")
    inbox_folder = os.path.join(spool_dir, f"inbox_{recipient}")
    os.makedirs(inbox_folder, exist_ok=True)

    # Gravação na fila multi-mensagem
    queue_file = os.path.join(inbox_folder, f"{message['id']}.json")
    with open(queue_file, "w", encoding="utf-8") as f:
        json.dump(message, f, ensure_ascii=False, indent=2)

    # Arquivo no histórico imutável
    archive_file = os.path.join(archive_dir, f"{message['id']}.json")
    with open(archive_file, "w", encoding="utf-8") as f:
        json.dump(message, f, ensure_ascii=False, indent=2)

    # Mirror para compatibilidade simples
    mirror_file = os.path.join(spool_dir, f"inbox_{recipient}.json")
    with open(mirror_file, "w", encoding="utf-8") as f:
        json.dump(message, f, ensure_ascii=False, indent=2)

    return queue_file


def read_spool_message(recipient: str, clear: bool = False, skip_expired: bool = True) -> Optional[Dict[str, Any]]:
    """
    Lê a mensagem mais antiga não-expirada da fila FIFO do destinatário.
    Se clear=True, consome e remove da fila ativa.
    """
    spool_dir = get_spool_dir()
    inbox_folder = os.path.join(spool_dir, f"inbox_{recipient}")
    mirror_file = os.path.join(spool_dir, f"inbox_{recipient}.json")

    if os.path.exists(inbox_folder):
        files = sorted(
            glob.glob(os.path.join(inbox_folder, "*.json")),
            key=lambda p: (os.path.getmtime(p), p)
        )
        for fpath in files:
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    msg = json.load(f)

                if skip_expired and is_expired(msg.get("expires_at", "")):
                    # Remove mensagem expirada da fila ativa
                    os.remove(fpath)
                    continue

                if clear:
                    os.remove(fpath)
                    # Se ainda restarem mensagens na fila, espelha a próxima; caso contrário, limpa o mirror
                    remaining = sorted(glob.glob(os.path.join(inbox_folder, "*.json")))
                    if remaining:
                        try:
                            with open(remaining[0], "r", encoding="utf-8") as rf:
                                next_msg = json.load(rf)
                            with open(mirror_file, "w", encoding="utf-8") as mf:
                                json.dump(next_msg, mf, ensure_ascii=False, indent=2)
                        except Exception:
                            pass
                    elif os.path.exists(mirror_file):
                        try:
                            os.remove(mirror_file)
                        except Exception:
                            pass
                return msg
            except Exception:
                continue

    # Fallback para slot único se a pasta não tiver itens
    if os.path.exists(mirror_file):
        try:
            with open(mirror_file, "r", encoding="utf-8") as f:
                msg = json.load(f)
            if skip_expired and is_expired(msg.get("expires_at", "")):
                if clear:
                    os.remove(mirror_file)
                return None
            if clear:
                os.remove(mirror_file)
            return msg
        except Exception:
            return None

    return None


def _parse_frontmatter(head: str) -> Dict[str, str]:
    if not head.startswith("---"):
        return {}
    end = head.find("\n---", 3)
    if end == -1:
        return {}
    meta: Dict[str, str] = {}
    for line in head[3:end].splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        meta[key.strip().lower()] = val.strip().strip("\"'")
    return meta


def _extract_handoff_meta(filepath: Path, inbox_root: Path) -> Dict[str, Any]:
    """Extrai metadados resumidos de um arquivo Handoff_*.md no 00 - Inbox."""
    rel_name = filepath.relative_to(inbox_root).as_posix()
    stat = filepath.stat()
    try:
        with filepath.open("r", encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
    except OSError:
        head = ""

    fm = _parse_frontmatter(head)
    raw_sender = fm.get("origem") or fm.get("from") or ""
    raw_receiver = fm.get("destino") or fm.get("to") or ""
    action = (fm.get("action") or fm.get("acao") or "").upper()
    status = fm.get("status") or ""
    subject = ""
    ts_iso = ""

    m_pair = re.search(r"\*\*Origem\*\*\s*:\s*`([^`]+)`.*?Destino\*\*\s*:\s*`([^`]+)`", head)
    if m_pair:
        raw_sender = raw_sender or m_pair.group(1)
        raw_receiver = raw_receiver or m_pair.group(2)

    m_fname = re.match(r"^Handoff_([a-zA-Z0-9_\-\.]+?)_para_([a-zA-Z0-9_\-\.]+?)_", filepath.name)
    if m_fname:
        raw_sender = raw_sender or m_fname.group(1)
        raw_receiver = raw_receiver or m_fname.group(2)

    m_action = re.search(r"\*\*A[cç][aã]o Solicitada\*\*\s*:\s*`([^`]+)`", head)
    if m_action and not action:
        action = m_action.group(1).strip().upper()

    m_status = re.search(r"\*\*Status Atual\*\*\s*:\s*(.+)", head)
    if m_status and not status:
        status = m_status.group(1).strip()

    m_subj = re.search(r"\*\*Assunto\*\*\s*:\s*(.+)", head)
    if m_subj:
        subject = m_subj.group(1).strip()
    if not subject:
        for line in head.splitlines():
            stripped = line.strip()
            if stripped.startswith("# "):
                title = re.sub(r"^#\s*", "", stripped)
                if not title.startswith("🤝 Handoff Agêntico"):
                    subject = title
                    break
    if not subject and status:
        subject = status[:140]
    if not subject:
        subject = filepath.stem

    m_ts = re.search(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", head)
    if m_ts:
        ts_iso = m_ts.group(1).replace(" ", "T")
    elif m_fts := re.search(r"_(\d{8})_(\d{6})\.md$", filepath.name):
        d, t = m_fts.group(1), m_fts.group(2)
        ts_iso = f"{d[:4]}-{d[4:6]}-{d[6:8]}T{t[:2]}:{t[2:4]}:{t[4:6]}"
    elif fm.get("data") or fm.get("date"):
        ts_iso = (fm.get("data") or fm.get("date") or "") + "T00:00:00"
    else:
        ts_iso = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")

    return {
        "filename": filepath.name,
        "rel_path": rel_name,
        "vault_ref": f"00 - Inbox/{rel_name}",
        "from_raw": raw_sender or "unknown",
        "to_raw": raw_receiver or "unknown",
        "from_agent": normalize_agent(raw_sender or "unknown"),
        "to_agent": normalize_agent(raw_receiver or "unknown"),
        "action": action or "HANDOFF",
        "status": status or "registrado",
        "subject": subject[:180],
        "timestamp": ts_iso,
        "size_bytes": stat.st_size,
    }


def resolve_handoff_file(relative_name: str) -> Optional[Path]:
    """Resolve com segurança um arquivo Handoff_*.md dentro de 00 - Inbox/."""
    if not relative_name or "\\" in relative_name or ".." in relative_name.split("/"):
        return None
    inbox_root = Path(get_inbox_dir()).resolve()
    if not inbox_root.is_dir():
        return None
    candidate = (inbox_root / relative_name).resolve()
    if not candidate.is_relative_to(inbox_root) or not candidate.is_file():
        return None
    if not candidate.name.startswith("Handoff_") or candidate.suffix.lower() != ".md":
        return None
    return candidate


def list_bridge_activity(limit_handoffs: int = 40) -> Dict[str, Any]:
    """Agrega topologia do canal único, handoffs em 00 - Inbox/ e filas/histórico de spool."""
    inbox_root = Path(get_inbox_dir()).resolve()
    spool_root = Path(get_spool_dir()).resolve()

    all_handoffs = (
        sorted(inbox_root.glob("Handoff_*.md"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        if inbox_root.is_dir()
        else []
    )
    handoffs = [_extract_handoff_meta(p, inbox_root) for p in all_handoffs[:limit_handoffs]]

    spool_queues: Dict[str, int] = {}
    recent_spool: List[Dict[str, Any]] = []
    approvals: List[Dict[str, Any]] = []

    if spool_root.is_dir():
        for folder in sorted(spool_root.glob("inbox_*")):
            if folder.is_dir():
                agent_key = normalize_agent(folder.name.removeprefix("inbox_"))
                count = len(list(folder.glob("*.json")))
                spool_queues[agent_key] = spool_queues.get(agent_key, 0) + count

        archive_path = spool_root / "archive"
        if archive_path.is_dir():
            arch_files = sorted(
                archive_path.glob("*.json"),
                key=lambda p: (p.stat().st_mtime, p.name),
                reverse=True,
            )[:25]
            for fpath in arch_files:
                try:
                    data = json.loads(fpath.read_text(encoding="utf-8"))
                    recent_spool.append({
                        "id": data.get("id", fpath.stem),
                        "from_agent": normalize_agent(data.get("from", {}).get("agent", "unknown")),
                        "to_agent": normalize_agent(data.get("to", {}).get("agent", "unknown")),
                        "action": data.get("action", "FYI"),
                        "subject": data.get("subject", ""),
                        "handoff": data.get("handoff", ""),
                        "depth": data.get("depth", 0),
                        "auto": bool(data.get("auto", False)),
                        "expires_at": data.get("expires_at", ""),
                        "expired": is_expired(data.get("expires_at", "")),
                    })
                except (OSError, json.JSONDecodeError, AttributeError):
                    continue

        approvals_dir = spool_root / "approvals"
        if approvals_dir.is_dir():
            app_files = sorted(
                approvals_dir.glob("*.approved.json"),
                key=lambda p: (p.stat().st_mtime, p.name),
                reverse=True,
            )[:15]
            for fpath in app_files:
                try:
                    approvals.append(json.loads(fpath.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue

    edge_counts: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for item in handoffs:
        pair = (item["from_agent"], item["to_agent"])
        slot = edge_counts.setdefault(pair, {"from": pair[0], "to": pair[1], "handoffs": 0, "spool": 0})
        slot["handoffs"] += 1
    for item in recent_spool:
        pair = (item["from_agent"], item["to_agent"])
        slot = edge_counts.setdefault(pair, {"from": pair[0], "to": pair[1], "handoffs": 0, "spool": 0})
        slot["spool"] += 1

    canonical_pairs = [
        ("arthur", "antigravity", "ordenacao"),
        ("antigravity", "claude", "dev_auditoria"),
        ("claude", "antigravity", "retorno_auditoria"),
        ("antigravity", "codex", "dev_auditoria"),
        ("codex", "antigravity", "retorno_auditoria"),
        ("antigravity", "dsh", "api_batch"),
        ("dsh", "antigravity", "batch_done"),
    ]
    for src, dst, kind in canonical_pairs:
        slot = edge_counts.setdefault((src, dst), {"from": src, "to": dst, "handoffs": 0, "spool": 0})
        slot["kind"] = kind

    edges = [
        {**v, "total": v["handoffs"] + v["spool"], "kind": v.get("kind", "observed")}
        for v in edge_counts.values()
        if v["from"] in CHANNEL_ROLES and v["to"] in CHANNEL_ROLES
    ]
    edges.sort(key=lambda e: (-e["total"], e["from"], e["to"]))

    nodes = [
        {
            "id": agent_id,
            **info,
            "pending_spool": spool_queues.get(agent_id, 0),
            "sent_recent": sum(1 for h in handoffs if h["from_agent"] == agent_id),
            "received_recent": sum(1 for h in handoffs if h["to_agent"] == agent_id),
        }
        for agent_id, info in CHANNEL_ROLES.items()
    ]

    return {
        "schema": SCHEMA_VERSION,
        "nodes": nodes,
        "edges": edges,
        "handoffs": handoffs,
        "total_handoffs": len(all_handoffs),
        "spool_queues": spool_queues,
        "recent_spool": recent_spool,
        "approvals": approvals,
        "inbox_dir": str(inbox_root),
        "spool_dir": str(spool_root),
    }
