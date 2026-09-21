import os
import glob
import json
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

from bridge.schema import is_expired

VAULT_PRIMARY = r"C:\Users\arthu\Obsidian Vault\Art2Brain"
VAULT_JUNCTION = r"C:\Users\arthu\Vault\Art2Brain"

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
