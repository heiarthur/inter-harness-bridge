import os
import time
import shutil
import subprocess
from typing import Dict, Any, List, Optional

from bridge.schema import normalize_agent
from bridge.storage import get_spool_dir, get_inbox_dir, read_spool_message


def get_trigger_file(recipient: str) -> str:
    spool_dir = get_spool_dir()
    norm = normalize_agent(recipient)
    return os.path.join(spool_dir, f"trigger_{norm}.signal")


def _build_peer_prompt(message_data: Dict[str, Any]) -> str:
    handoff_path = message_data.get("handoff", "")
    action = message_data.get("action", "REVIEW")
    subject = message_data.get("subject", "")
    msg_id = message_data.get("id", "")
    current_depth = message_data.get("depth", 0)
    return (
        f"Você recebeu um novo handoff inter-harness ({msg_id}).\n"
        f"Arquivo de handoff canônico no vault: {handoff_path}\n"
        f"Ação solicitada: {action}\n"
        f"Assunto: {subject}\n"
        f"Profundidade: depth={current_depth}\n\n"
        f"DIRETIVA DE GOVERNANÇA: Execute ESTRITAMENTE em modo de leitura/planejamento/auditoria. "
        f"Inspecione o estado vivo e produza um relatório com achados e propostas de ação ('acoes'). "
        f"NÃO execute comandos de escrita, deploy, remoção ou mutação em disco. "
        f"Se responder via bridge send automaticamente, passe obrigatoriamente --depth {current_depth + 1} e --auto."
    )


def _resolve_peer_binary(recipient: str) -> str:
    norm = normalize_agent(recipient)
    if norm == "claude":
        preferred = "claude.cmd" if os.name == "nt" else "claude"
    elif norm == "codex":
        preferred = "codex"
    else:
        preferred = norm

    try:
        from federation.harness_runners import resolve_binary
        return resolve_binary(preferred)
    except Exception:
        return shutil.which(preferred) or preferred


def _dispatch_cli_process(
    cmd: List[str],
    prompt: str,
    msg_id: str,
    spool_dir: str,
    wait_for_response: bool,
    peer_label: str,
) -> Dict[str, Any]:
    if wait_for_response:
        try:
            res = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300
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
                "error": f"Timeout aguardando resposta do {peer_label} CLI."
            }
        except Exception as e:
            return {
                "status": "ERROR",
                "output": "",
                "error": str(e)
            }

    try:
        os.makedirs(spool_dir, exist_ok=True)
        prompt_file = os.path.join(spool_dir, f"prompt_{msg_id}.txt")
        with open(prompt_file, "w", encoding="utf-8") as pf:
            pf.write(prompt)

        with open(prompt_file, "r", encoding="utf-8") as f_in:
            subprocess.Popen(
                cmd,
                stdin=f_in,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False
            )
        return {"status": "DISPATCHED", "mode": "async"}
    except Exception as e:
        return {"status": "ERROR", "error": str(e)}


def awaken_claude(message_data: Dict[str, Any], wait_for_response: bool = False) -> Dict[str, Any]:
    """
    Acorda o Claude Code via CLI em MODO ESTRITO DE LEITURA/PLANEJAMENTO.
    Mecanicamente restrito com --permission-mode plan.
    """
    prompt = _build_peer_prompt(message_data)
    msg_id = message_data.get("id", "")
    inbox_dir = get_inbox_dir()
    spool_dir = get_spool_dir()

    add_dirs: List[str] = []
    if os.path.exists(inbox_dir):
        add_dirs.extend(["--add-dir", inbox_dir])
    if os.path.exists(spool_dir):
        add_dirs.extend(["--add-dir", spool_dir])

    claude_bin = _resolve_peer_binary("claude")
    cmd = [claude_bin, "-p", "--permission-mode", "plan"] + add_dirs
    return _dispatch_cli_process(cmd, prompt, msg_id, spool_dir, wait_for_response, "Claude Code")


def awaken_codex(message_data: Dict[str, Any], wait_for_response: bool = False) -> Dict[str, Any]:
    """
    Acorda o Codex CLI em modo estrito de leitura/revisão/auditoria (sandbox_mode=read-only).
    """
    prompt = _build_peer_prompt(message_data)
    msg_id = message_data.get("id", "")
    spool_dir = get_spool_dir()
    codex_bin = _resolve_peer_binary("codex")
    cmd = [
        codex_bin,
        "exec",
        "--ignore-user-config",
        "-c", 'approval_policy="never"',
        "-c", 'sandbox_mode="read-only"',
        "--json",
        "-",
    ]
    return _dispatch_cli_process(cmd, prompt, msg_id, spool_dir, wait_for_response, "Codex")


def signal_watcher(recipient: str) -> None:
    """Cria um arquivo de sinalização para acordar o processo watcher do agente."""
    spool_dir = get_spool_dir()
    os.makedirs(spool_dir, exist_ok=True)
    trigger_file = get_trigger_file(recipient)
    with open(trigger_file, "w", encoding="utf-8") as f:
        f.write(str(time.time()))


def watch_for_message(recipient: str, timeout_seconds: int = 3600) -> Optional[Dict[str, Any]]:
    """
    Bloqueia a execução aguardando a chegada de uma nova mensagem para o destinatário.
    Quando o trigger é acionado ou nova mensagem chega no spool, consome o spool, limpa o sinal e encerra com sucesso.
    """
    target = normalize_agent(recipient)
    spool_dir = get_spool_dir()
    os.makedirs(spool_dir, exist_ok=True)
    trigger_file = get_trigger_file(target)
    inbox_folder = os.path.join(spool_dir, f"inbox_{target}")
    mirror_file = os.path.join(spool_dir, f"inbox_{target}.json")

    start_time = time.time()

    # Se o sinal já existir antes de iniciar, remove para aguardar o próximo evento
    if os.path.exists(trigger_file):
        try:
            os.remove(trigger_file)
        except Exception:
            pass

    while time.time() - start_time < timeout_seconds:
        has_trigger = os.path.exists(trigger_file)
        has_folder_msg = os.path.exists(inbox_folder) and bool(os.listdir(inbox_folder))
        has_new_mirror = False
        if os.path.exists(mirror_file):
            try:
                has_new_mirror = os.path.getmtime(mirror_file) >= (start_time - 0.1)
            except Exception:
                pass

        if has_trigger or has_folder_msg or has_new_mirror:
            msg = read_spool_message(target, clear=True, skip_expired=True)
            if msg:
                if os.path.exists(trigger_file):
                    try:
                        os.remove(trigger_file)
                    except Exception:
                        pass
                return msg
        time.sleep(0.5)

    return None
