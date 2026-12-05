import os
import json
import urllib.request
import urllib.parse
import subprocess
from typing import Dict, Any, Optional


def play_audio_chime() -> None:
    """Emite um bipe suave padrão do sistema Windows sem bloquear a execução."""
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except Exception:
        pass


def show_desktop_toast(title: str, message: str) -> None:
    """
    Exibe uma notificação nativa no Windows usando PowerShell.
    Imune a injeções de comando PowerShell $(...) passando valores via variáveis de ambiente do processo.
    """
    ps_code = """
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
    $textNodes = $template.GetElementsByTagName("text")
    $textNodes.Item(0).AppendChild($template.CreateTextNode($env:BRIDGE_TOAST_TITLE)) | Out-Null
    $textNodes.Item(1).AppendChild($template.CreateTextNode($env:BRIDGE_TOAST_BODY)) | Out-Null
    $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("Inter-Harness Bridge").Show($toast)
    """

    custom_env = os.environ.copy()
    custom_env["BRIDGE_TOAST_TITLE"] = str(title)
    custom_env["BRIDGE_TOAST_BODY"] = str(message)

    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_code],
            env=custom_env,
            capture_output=True,
            timeout=5
        )
    except Exception:
        pass


def get_telegram_token() -> Optional[str]:
    """Obtém o token do bot do Telegram de forma segura via Cofre DPAPI."""
    env_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if env_token:
        return env_token

    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Import-Module ~/.secrets/Cofre.psm1; Get-Segredo telegram_bot_automatu"],
            capture_output=True,
            text=True,
            timeout=5
        )
        token = res.stdout.strip()
        if token and not token.startswith("Get-Segredo"):
            return token
    except Exception:
        pass
    return None


def send_telegram_push(message_data: Dict[str, Any]) -> bool:
    """
    Envia notificação enxuta no Telegram do Arthur.
    REGRA MANDATÓRIA DE HIGIENIZAÇÃO:
    Envia estritamente assunto, id, ação, hash e link do vault. NUNCA transporta payloads de clientes!
    """
    token = get_telegram_token()
    if not token:
        return False

    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or os.environ.get("TELEGRAM_ARTHUR_CHAT_ID")
    if not chat_id:
        return False

    sender = message_data.get("from", {}).get("agent", "agente")
    recipient = message_data.get("to", {}).get("agent", "agente")
    action = message_data.get("action", "INFO")
    subject = message_data.get("subject", "Sem assunto")
    msg_id = message_data.get("id", "N/A")
    plan_hash = message_data.get("plan_sha256", "N/A")
    handoff_rel = message_data.get("handoff", "")

    import html
    safe_subject = html.escape(subject)
    safe_handoff = html.escape(handoff_rel)

    hash_line = f"\n🔐 <b>SHA-256:</b> <code>{plan_hash[:16]}...</code>" if plan_hash != "N/A" else ""

    text = (
        f"🤝 <b>[Inter-Harness] {html.escape(sender).upper()} ➔ {html.escape(recipient).upper()}</b>\n\n"
        f"⚡ <b>Ação:</b> <code>{html.escape(action)}</code>\n"
        f"📌 <b>Assunto:</b> {safe_subject}\n"
        f"🆔 <b>ID:</b> <code>{html.escape(msg_id)}</code>{hash_line}\n"
        f"📄 <b>Vault:</b> <code>{safe_handoff}</code>\n"
    )

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except Exception:
        return False


def dispatch_alerts(message_data: Dict[str, Any]) -> None:
    """Dispara o conjunto de alertas de acordo com o contrato: áudio, toast e push seguro."""
    play_audio_chime()

    sender = message_data.get("from", {}).get("agent", "agente")
    recipient = message_data.get("to", {}).get("agent", "agente")
    action = message_data.get("action", "MSG")
    subject = message_data.get("subject", "")

    title = f"Inter-Harness: {sender} ➔ {recipient}"
    body = f"[{action}] {subject}"
    show_desktop_toast(title, body)

    send_telegram_push(message_data)
