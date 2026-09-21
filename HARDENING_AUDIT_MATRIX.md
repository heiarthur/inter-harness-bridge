# Matriz Canônica de Hardening e Auditoria (Protocolo `inter-harness/1`)

Esta matriz documenta os requisitos de segurança, robustez e higiene apontados pelo **Claude Code** em auditoria adversária e o respectivo status de implementação no repositório `inter-harness-bridge`.

---

## 🔴 P0 — Governança e Segurança Mecânica

| Item | Descrição do Requisito | Status | Implementação Técnica |
|---|---|---|---|
| **G1** | Despertar restrito a leitura de forma mecânica (não apenas declarativa no prompt). | ✅ **CONCLUÍDO** | Invocação do Claude CLI com `--permission-mode plan` e `--add-dir` restrito ao Vault e Spool (`bridge/awakener.py`). |
| **G2** | Guarda de laço mecânica (Loop Guard). Suprimir despertares recursivos. | ✅ **CONCLUÍDO** | `depth >= 3` ou (`auto=True` com `depth >= 1`) suprime o comando de despertar automaticamente em `bridge/cli.py`. |
| **G3** | Blindagem contra injeção de comandos PowerShell (`$()`). | ✅ **CONCLUÍDO** | Título e corpo do Toast passados via variáveis de ambiente (`$env:BRIDGE_TOAST_TITLE`/`BODY`), eliminando interpolação de strings (`bridge/notify.py`). |

---

## 🟠 P1 — Correção e Robustez Operacional

| Item | Descrição do Requisito | Status | Implementação Técnica |
|---|---|---|---|
| **R1** | Fila multi-mensagem FIFO (evitar perda em rajadas simultâneas). | ✅ **CONCLUÍDO** | Armazenamento desacoplado em `spool/inbox_<agente>/<msg_id>.json` com ordenação temporal por `mtime` (`bridge/storage.py`). |
| **R2** | Despertar assíncrono não bloqueante (`async`). | ✅ **CONCLUÍDO** | No ramo async, prompt gravado em arquivo temporário e processo desacoplado disparado via `subprocess.Popen` sem chamar `communicate()` (`bridge/awakener.py`). |
| **R3** | Verificação de TTL / Expiração na leitura. | ✅ **CONCLUÍDO** | `read_spool_message` valida `is_expired()` e descarta mensagens expiradas da fila ativa (`bridge/storage.py`). |
| **R4** | Consumo atômico de mensagens (`clear=True`). | ✅ **CONCLUÍDO** | `watch_for_message` consome a mensagem e sincroniza o `mirror_file` (`bridge/storage.py`). |
| **R5** | Eliminação de race condition em sinais de despertar. | ✅ **CONCLUÍDO** | Watcher verifica trigger, pasta FIFO e mirror simultaneamente, consumindo e limpando o sinal (`bridge/awakener.py`). |
| **R6** | Sanitização e validação antecipada de remetente e destinatário. | ✅ **CONCLUÍDO** | Validação por regex estrito (`^[a-zA-Z0-9_\-\.]+$`) no início de `cmd_send`, impedindo Directory Traversal (`bridge/cli.py`). |

---

## 🟡 P2 — Higiene, Rastreabilidade e Repositório

| Item | Descrição do Requisito | Status | Implementação Técnica |
|---|---|---|---|
| **H1** | Isolamento completo da suíte de testes. | ✅ **CONCLUÍDO** | Testes usam `tempfile.TemporaryDirectory` e monkeypatch das variáveis de ambiente de Vault e Spool (`tests/test_storage.py`, `tests/test_awakener.py`). |
| **H2** | Expurgo de mensagens de teste do archive de produção. | ✅ **CONCLUÍDO** | 11 fixtures órfãs expurgadas do histórico em `~/.inter-harness/spool/archive/`. |
| **H3** | Repositório com remoto Git para sincronização Dual-Notebook. | ✅ **CONCLUÍDO** | Repositório privado criado no GitHub: `https://github.com/heiarthur/inter-harness-bridge` (`main`). |
| **H4** | Chat ID do Telegram configurável. | ✅ **CONCLUÍDO** | `chat_id` lido via `TELEGRAM_ARTHUR_CHAT_ID` com fallback seguro (`bridge/notify.py`). |
| **H5** | Pacote instalável com entry points padronizados. | ✅ **CONCLUÍDO** | Adicionado `pyproject.toml` com scripts de console `bridge`, `comunique-claude` e `comunique-antigravity`. Instalado em modo editável (`pip install -e .`). |
| **F6** | Escapar entidades HTML nas mensagens do Telegram. | ✅ **CONCLUÍDO** | `html.escape()` aplicado a todos os campos dinâmicos no payload Telegram (`bridge/notify.py`). |
| **F7** | Auto-commit de handoffs no Git do Vault. | ✅ **CONCLUÍDO** | `write_handoff_markdown` comita automaticamente o handoff e o `Inbox.md` no Git do Vault (`bridge/storage.py`). |
| **F8** | Testes independentes de calendário / TTL dinâmico. | ✅ **CONCLUÍDO** | Prazos de expiração nos testes calculados dinamicamente via `datetime.now() + timedelta(...)`. |
