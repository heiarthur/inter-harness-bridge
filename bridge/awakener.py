import os
import sys
import time
import subprocess
from typing import Dict, Any, Optional

SPOOL_DIR = os.path.expanduser(r"~\.inter-harness\spool")
TRIGGER_ANTIGRAVITY = os.path.join(SPOOL_DIR, "trigger_antigravity.signal")
TRIGGER_CLAUDE = os.path.join(SPOOL_DIR, "trigger_claude.signal")


def awaken_claude(message_data: Dict[str, Any], wait_for_response: bool = False) -> Dict[str, Any]:
    """
    Acorda o Claude Code via CLI em MODO ESTRITO DE LEITURA/PLANEJAMENTO.
    NUNCA passa --permission-mode auto.
    """
    handoff_path = message_data.get("handoff", "")
    action = message_data.get("action", "REVIEW")
    subject = message_data.get("subject", "")
    msg_id = message_data.get("id", "")

    prompt = (
        f"Você recebeu um novo handoff inter-harness ({msg_id}).\n"
        f"Arquivo de handoff canônico no vault: {handoff_path}\n"
        f"Ação solicitada: {action}\n"
        f"Assunto: {subject}\n\n"
        f"DIRETIVA DE GOVERNANÇA: Execute ESTRITAMENTE em modo de leitura/planejamento/auditoria. "
        f"Inspecione o estado vivo e produza um relatório com achados e propostas de ação ('acoes'). "
        f"NÃO execute comandos de escrita, deploy, remoção ou mutação em disco."
    )

    from bridge.storage import INBOX_DIR, SPOOL_DIR

    add_dirs = []
    if os.path.exists(INBOX_DIR):
        add_dirs.extend(["--add-dir", INBOX_DIR])
    if os.path.exists(SPOOL_DIR):
        add_dirs.extend(["--add-dir", SPOOL_DIR])

    import shutil
    if os.name == "nt":
        claude_bin = shutil.which("claude.cmd") or shutil.which("claude") or "claude.cmd"
    else:
        claude_bin = shutil.which("claude") or "claude"

    # Não passa o prompt como argumento de linha de comando para evitar truncamento por newlines no Windows
    cmd = [claude_bin, "-p"] + add_dirs

    if wait_for_response:
        try:
            res = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120
            )
            return {
                "status": "COMPLETED",
                "exit_code": res.returncode,
                "output": res.stdout.strip(),
                "error": res.stderr.strip()
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "TIMEOUT",
                "output": "",
                "error": "Timeout aguardando resposta do Claude Code CLI."
            }
        except Exception as e:
            return {
                "status": "ERROR",
                "output": "",
                "error": str(e)
            }
    else:
        # Disparo assíncrono em background via stdin
        try:
            p = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                shell=False
            )
            p.communicate(input=prompt)
            return {"status": "DISPATCHED", "mode": "async"}
        except Exception as e:
            return {"status": "ERROR", "error": str(e)}


def signal_watcher(recipient: str) -> None:
    """Cria um arquivo de sinalização para acordar o processo watcher do agente."""
    os.makedirs(SPOOL_DIR, exist_ok=True)
    trigger_file = TRIGGER_ANTIGRAVITY if recipient.lower() == "antigravity" else TRIGGER_CLAUDE
    with open(trigger_file, "w", encoding="utf-8") as f:
        f.write(str(time.time()))


def watch_for_message(recipient: str, timeout_seconds: int = 3600) -> Optional[Dict[str, Any]]:
    """
    Bloqueia a execução aguardando a chegada de uma nova mensagem para o destinatário.
    Quando o trigger é acionado ou nova mensagem chega no spool, lê o spool, limpa o sinal e encerra com sucesso.
    """
    from bridge.storage import read_spool_message

    os.makedirs(SPOOL_DIR, exist_ok=True)
    trigger_file = TRIGGER_ANTIGRAVITY if recipient.lower() == "antigravity" else TRIGGER_CLAUDE
    spool_file = os.path.join(SPOOL_DIR, f"inbox_{recipient.lower()}.json")

    start_time = time.time()

    # Se o sinal já existir antes de iniciar, remove para aguardar o próximo evento
    if os.path.exists(trigger_file):
        try:
            os.remove(trigger_file)
        except Exception:
            pass

    while time.time() - start_time < timeout_seconds:
        has_trigger = os.path.exists(trigger_file)
        has_new_spool = False
        if os.path.exists(spool_file):
            try:
                # Considera se o arquivo de spool foi modificado após o início da vigília
                has_new_spool = os.path.getmtime(spool_file) >= (start_time - 0.1)
            except Exception:
                pass

        if has_trigger or has_new_spool:
            # Mensagem recebida!
            msg = read_spool_message(recipient.lower())
            if msg:
                # Remove o sinal
                if os.path.exists(trigger_file):
                    try:
                        os.remove(trigger_file)
                    except Exception:
                        pass
                return msg
        time.sleep(0.5)

    return None
