import os
import json
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

VAULT_PRIMARY = r"C:\Users\arthu\Obsidian Vault\Art2Brain"
VAULT_JUNCTION = r"C:\Users\arthu\Vault\Art2Brain"

VAULT_ROOT = VAULT_PRIMARY if os.path.exists(VAULT_PRIMARY) else VAULT_JUNCTION
INBOX_DIR = os.path.join(VAULT_ROOT, "00 - Inbox")
INBOX_INDEX_FILE = os.path.join(INBOX_DIR, "Inbox.md")

SPOOL_DIR = os.path.expanduser(r"~\.inter-harness\spool")
ARCHIVE_DIR = os.path.join(SPOOL_DIR, "archive")


def ensure_directories() -> None:
    """Garante que as pastas de inbox do vault e do spool local existam."""
    os.makedirs(INBOX_DIR, exist_ok=True)
    os.makedirs(SPOOL_DIR, exist_ok=True)
    os.makedirs(ARCHIVE_DIR, exist_ok=True)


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
    if dt is None:
        dt = datetime.now()

    timestamp_str = dt.strftime("%Y-%m-%d %H:%M:%S")
    slug_ts = dt.strftime("%Y%m%d_%H%M%S")
    filename = f"Handoff_{sender}_para_{receiver}_{slug_ts}.md"
    filepath = os.path.join(INBOX_DIR, filename)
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
    if os.path.exists(INBOX_INDEX_FILE):
        try:
            with open(INBOX_INDEX_FILE, "r", encoding="utf-8") as f:
                content = f.read()
            marker = "## 🤝 Handoffs Ativos & Em Andamento\n\n"
            idx = content.find(marker)
            if idx != -1:
                insert_at = idx + len(marker)
                new_content = content[:insert_at] + inbox_entry + content[insert_at:]
            else:
                new_content = content + "\n" + inbox_entry

            with open(INBOX_INDEX_FILE, "w", encoding="utf-8") as f:
                f.write(new_content)
        except Exception:
            pass

    return filepath, relative_path


def write_spool_message(message: Dict[str, Any]) -> str:
    """
    Grava o payload JSON efêmero na fila do destinatário e arquiva no histórico.
    Retorna o caminho do arquivo de spool atualizado.
    """
    ensure_directories()
    recipient = message.get("to", {}).get("agent", "unknown")
    spool_file = os.path.join(SPOOL_DIR, f"inbox_{recipient}.json")
    archive_file = os.path.join(ARCHIVE_DIR, f"{message['id']}.json")

    with open(spool_file, "w", encoding="utf-8") as f:
        json.dump(message, f, ensure_ascii=False, indent=2)

    with open(archive_file, "w", encoding="utf-8") as f:
        json.dump(message, f, ensure_ascii=False, indent=2)

    return spool_file


def read_spool_message(recipient: str, clear: bool = False) -> Optional[Dict[str, Any]]:
    """Lê a mensagem mais recente pendente para o destinatário na fila efêmera."""
    spool_file = os.path.join(SPOOL_DIR, f"inbox_{recipient}.json")
    if not os.path.exists(spool_file):
        return None
    try:
        with open(spool_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if clear:
            os.remove(spool_file)
        return data
    except Exception:
        return None
