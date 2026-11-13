import os
import re
import sys
import json
import argparse
from datetime import datetime, timedelta
from typing import Optional, Sequence

from bridge.schema import (
    generate_message_id,
    compute_file_sha256,
    validate_message,
    is_expired,
    normalize_agent,
    ValidationError,
    SCHEMA_VERSION,
    MAX_DEPTH,
    VALID_ACTIONS,
)
from bridge.context import get_git_info, DEFAULT_MACHINE
from bridge.storage import (
    write_handoff_markdown,
    write_spool_message,
    read_spool_message,
    get_vault_root,
    get_spool_dir,
    get_archive_dir,
)
from bridge.notify import dispatch_alerts
from bridge.awakener import awaken_claude, awaken_codex, signal_watcher, watch_for_message

AGENT_CHOICES = ("antigravity", "claude", "codex", "cortex", "dsh")


def cmd_send(args: argparse.Namespace) -> int:
    sender = normalize_agent(args.sender)
    recipient = normalize_agent(args.to)
    action = args.action.upper()
    subject = args.subject.strip()

    # F2: Validação imediata de remetente e destinatário para evitar Directory Traversal
    if not re.match(r"^[a-zA-Z0-9_\-\.]+$", sender) or not re.match(r"^[a-zA-Z0-9_\-\.]+$", recipient):
        print("[ERRO DE SEGURANÇA] Identificador de remetente ou destinatário inválido.", file=sys.stderr)
        return 1

    git_info = get_git_info(args.repo)
    vault_root = get_vault_root()

    # Tratamento do arquivo de handoff
    if args.handoff:
        if os.path.isabs(args.handoff):
            abs_handoff = args.handoff
            rel_handoff = os.path.relpath(abs_handoff, vault_root).replace("\\", "/")
        else:
            rel_handoff = args.handoff.replace("\\", "/")
            abs_handoff = os.path.join(vault_root, rel_handoff)
    else:
        abs_handoff, rel_handoff = write_handoff_markdown(
            sender=sender,
            receiver=recipient,
            subject=subject,
            action=action,
            git_info=git_info,
            details=args.details,
            proposed_actions=None
        )

    # Se a ação for REQUEST_APPROVAL, calcula obrigatoriamente o SHA-256 do arquivo de handoff
    plan_sha256 = None
    if action == "REQUEST_APPROVAL":
        if not os.path.exists(abs_handoff):
            print(f"[ERRO] Arquivo de handoff não encontrado para hash: {abs_handoff}", file=sys.stderr)
            return 1
        plan_sha256 = compute_file_sha256(abs_handoff)

    expires_dt = datetime.now() + timedelta(minutes=30)
    expires_at = expires_dt.isoformat()
    msg_id = generate_message_id()

    payload = {
        "schema": SCHEMA_VERSION,
        "id": msg_id,
        "correlation_id": args.correlation_id,
        "depth": args.depth,
        "auto": args.auto,
        "from": {
            "agent": sender,
            "org": "automatu",
            "machine": DEFAULT_MACHINE
        },
        "to": {
            "agent": recipient,
            "org": "automatu",
            "machine": DEFAULT_MACHINE
        },
        "action": action,
        "subject": subject,
        "handoff": rel_handoff,
        "git": {
            "repo": git_info["repo"],
            "branch": git_info["branch"],
            "commit": git_info["commit"]
        },
        "acoes": [],
        "expires_at": expires_at
    }

    if plan_sha256:
        payload["plan_sha256"] = plan_sha256

    if args.acoes:
        try:
            parsed_acoes = json.loads(args.acoes)
            if isinstance(parsed_acoes, list):
                payload["acoes"] = parsed_acoes
            else:
                payload["acoes"] = [parsed_acoes]
        except Exception:
            payload["acoes"] = [{
                "maquina": DEFAULT_MACHINE,
                "classe": "read",
                "comando": args.acoes
            }]

    try:
        validate_message(payload)
    except ValidationError as e:
        print(f"[ERRO DE CONTRATO] {e}", file=sys.stderr)
        return 1

    # 1. Grava no spool efêmero e histórico
    write_spool_message(payload)

    # 2. Dispara alertas higienizados (áudio + toast + push Telegram seguro)
    dispatch_alerts(payload)

    # 3. Dispara mecanismo de despertar (respeitando guarda de laço)
    if args.depth >= MAX_DEPTH:
        print(f"[*] Guarda de laço ativa: depth={args.depth} atingiu o teto máximo ({MAX_DEPTH}). Mensagem gravada ({msg_id}) sem despertar automático.")
    elif args.auto and args.depth >= 1:
        print(f"[*] Guarda de laço ativa: encadeamento 'auto=True' com depth={args.depth}. Suprimindo despertar automático.")
    elif recipient == "claude":
        print(f"[*] Mensagem depositada no spool ({msg_id}). Acordando Claude Code...")
        peer_res = awaken_claude(payload, wait_for_response=args.wait)
        if args.wait:
            print(f"[*] Resposta do Claude Code (exit code {peer_res.get('exit_code')}):")
            print(peer_res.get("output", ""))
            if peer_res.get("error"):
                print(f"[Aviso Claude] {peer_res.get('error')}", file=sys.stderr)
    elif recipient == "codex":
        print(f"[*] Mensagem depositada no spool ({msg_id}). Acordando Codex...")
        peer_res = awaken_codex(payload, wait_for_response=args.wait)
        if args.wait:
            print(f"[*] Resposta do Codex (exit code {peer_res.get('exit_code')}):")
            print(peer_res.get("output", ""))
            if peer_res.get("error"):
                print(f"[Aviso Codex] {peer_res.get('error')}", file=sys.stderr)
    elif recipient == "antigravity":
        print(f"[*] Mensagem depositada no spool ({msg_id}). Sinalizando watcher do Antigravity...")
        signal_watcher("antigravity")
    else:
        print(f"[*] Mensagem depositada no spool ({msg_id}) para '{recipient}'.")

    print(json.dumps({
        "status": "SUCCESS",
        "id": msg_id,
        "action": action,
        "recipient": recipient,
        "handoff": rel_handoff,
        "plan_sha256": plan_sha256
    }, indent=2))
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    raw_harness = args.harness.strip().lower()
    harness = normalize_agent(raw_harness)
    msg = read_spool_message(harness, clear=args.clear)
    if not msg and raw_harness != harness:
        msg = read_spool_message(raw_harness, clear=args.clear)
    if not msg:
        print(f"Nenhuma mensagem pendente no spool para '{harness}'.")
        return 0

    print(json.dumps(msg, indent=2, ensure_ascii=False))
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    target = normalize_agent(args.for_agent)
    timeout = args.timeout

    print(f"[*] Watcher reativo ativo para '{target}' (timeout: {timeout}s)...", file=sys.stderr)
    msg = watch_for_message(target, timeout_seconds=timeout)
    if not msg:
        print(f"[TIMEOUT] Nenhuma mensagem recebida para '{target}'.", file=sys.stderr)
        return 2

    print("=" * 60)
    print(f"🔔 NOVO HANDOFF RECEBIDO: {msg.get('from', {}).get('agent', 'peer').upper()} ➔ {target.upper()}")
    print("=" * 60)
    print(f"ID:       {msg.get('id')}")
    print(f"Ação:     {msg.get('action')}")
    print(f"Assunto:  {msg.get('subject')}")
    print(f"Handoff:  {msg.get('handoff')}")
    print(f"Repo:     {msg.get('git', {}).get('repo')} @ {msg.get('git', {}).get('branch')} ({msg.get('git', {}).get('commit')})")
    if msg.get("plan_sha256"):
        print(f"SHA-256:  {msg.get('plan_sha256')}")
    print("=" * 60)
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    msg_id = args.id
    archive_file = os.path.join(get_archive_dir(), f"{msg_id}.json")
    if not os.path.exists(archive_file):
        print(f"[ERRO] Requisição '{msg_id}' não encontrada no histórico de spool.", file=sys.stderr)
        return 1

    with open(archive_file, "r", encoding="utf-8") as f:
        msg = json.load(f)

    if is_expired(msg.get("expires_at", "")):
        print(f"[ERRO] A requisição '{msg_id}' expirou em {msg.get('expires_at')}.", file=sys.stderr)
        return 1

    expected_hash = msg.get("plan_sha256")
    if not expected_hash:
        print(f"[ERRO] Requisição '{msg_id}' não possui plano vinculado por hash.", file=sys.stderr)
        return 1

    handoff_rel = msg.get("handoff", "")
    handoff_abs = os.path.join(get_vault_root(), handoff_rel)
    if not os.path.exists(handoff_abs):
        print(f"[ERRO] Arquivo de handoff '{handoff_abs}' não existe no vault.", file=sys.stderr)
        return 1

    current_hash = compute_file_sha256(handoff_abs)
    if current_hash != expected_hash:
        print(f"[ERRO DE INTEGRIDADE] O hash do arquivo ({current_hash}) não confere com o plano aprovado ({expected_hash})!", file=sys.stderr)
        return 1

    approvals_dir = os.path.join(get_spool_dir(), "approvals")
    os.makedirs(approvals_dir, exist_ok=True)
    approval_record = {
        "id": msg_id,
        "approved_by": "Arthur",
        "approved_at": datetime.now().isoformat(),
        "plan_sha256": current_hash,
        "handoff": handoff_rel
    }
    with open(os.path.join(approvals_dir, f"{msg_id}.approved.json"), "w", encoding="utf-8") as f:
        json.dump(approval_record, f, indent=2, ensure_ascii=False)

    print(f"✅ [APROVADO] Plano {msg_id} validado com sucesso!")
    print(f"Hash SHA-256 correspondente: {current_hash}")
    print(f"Registro de aprovação gravado em spool/approvals/{msg_id}.approved.json")
    return 0


def cmd_view(args: argparse.Namespace) -> int:
    from federation.state_bus import StateBus
    from federation.viewer import serve
    serve(StateBus(args.workspace), port=args.port, no_browser=args.no_browser)
    return 0


def viewer_main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="war-room", description="Interface gráfica local do Canal Único Inter-Harness")
    parser.add_argument("--workspace", default=".", help="Workspace contendo .chat-room opcional (padrão: diretório atual)")
    parser.add_argument("--port", type=int, default=4242, help="Porta HTTP em 127.0.0.1 (padrão: 4242)")
    parser.add_argument("--no-browser", action="store_true", help="Não abrir o navegador automaticamente")
    args = parser.parse_args(argv)
    return cmd_view(args)


def main() -> None:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="Canal Único Inter-Harness CLI (inter-harness/1)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Subcomando: send
    p_send = subparsers.add_parser("send", help="Envia mensagem/handoff para outro harness")
    p_send.add_argument("--to", required=True, choices=list(AGENT_CHOICES), help="Destinatário")
    p_send.add_argument("--from", dest="sender", default="antigravity", help="Remetente (padrão: antigravity)")
    p_send.add_argument("--action", default="REVIEW", choices=list(VALID_ACTIONS), help="Tipo de ação")
    p_send.add_argument("--subject", required=True, help="Assunto em uma linha")
    p_send.add_argument("--details", default="", help="Detalhes e contexto do handoff")
    p_send.add_argument("--repo", default=None, help="Caminho do repositório Git (padrão: diretório atual)")
    p_send.add_argument("--handoff", default=None, help="Caminho relativo de handoff já existente no vault")
    p_send.add_argument("--correlation-id", default=None, help="ID de correlação para encadeamento")
    p_send.add_argument("--depth", type=int, default=0, help="Profundidade atual (0 a 3)")
    p_send.add_argument("--auto", action="store_true", help="Sinaliza resposta gerada automaticamente")
    p_send.add_argument("--wait", action="store_true", help="Aguarda sincronamente pela resposta do peer CLI")
    p_send.add_argument("--acoes", default=None, help="JSON de ações propostas ou comando único")
    p_send.set_defaults(func=cmd_send)

    # Subcomando: read
    p_read = subparsers.add_parser("read", help="Lê mensagem do spool efêmero")
    p_read.add_argument("--harness", required=True, choices=list(AGENT_CHOICES), help="Qual harness ler")
    p_read.add_argument("--clear", action="store_true", help="Remove mensagem após leitura")
    p_read.set_defaults(func=cmd_read)

    # Subcomando: watch
    p_watch = subparsers.add_parser("watch", help="Aguardar reativamente por nova mensagem")
    p_watch.add_argument("--for", dest="for_agent", default="antigravity", choices=list(AGENT_CHOICES), help="Qual agente aguardar")
    p_watch.add_argument("--timeout", type=int, default=3600, help="Tempo limite em segundos")
    p_watch.set_defaults(func=cmd_watch)

    # Subcomando: approve
    p_approve = subparsers.add_parser("approve", help="Valida plano vinculado por hash para aprovação")
    p_approve.add_argument("--id", required=True, help="ID da mensagem para aprovar")
    p_approve.set_defaults(func=cmd_approve)

    # Subcomando: view / ui
    p_view = subparsers.add_parser("view", aliases=["ui"], help="Abre a interface gráfica War Room do Canal Único")
    p_view.add_argument("--workspace", default=".", help="Workspace com .chat-room opcional (padrão: diretório atual)")
    p_view.add_argument("--port", type=int, default=4242, help="Porta loopback (padrão: 4242)")
    p_view.add_argument("--no-browser", action="store_true", help="Não abrir navegador automaticamente")
    p_view.set_defaults(func=cmd_view)

    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
