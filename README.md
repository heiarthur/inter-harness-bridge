# 🌉 Inter-Harness Communication Bridge (Protocolo `inter-harness/1`)

Ponte de comunicação direta e desacoplada entre os ambientes de execução (**harnesses**) de IA na estação local Lenovo (`LAPTOP-2TVRKMK3`), conectando **Antigravity**, **Claude Code** e agentes de terceiros.

---

## 🎯 Objetivo
Eliminar a necessidade de repasse manual de contexto e mensagens ("meat proxy") entre os agentes de IA, respeitando o princípio inviolável de governança:
> *"Humano repassando informação é desperdício e deve ser automatizado; humano concedendo autoridade é a garantia e fica."*

---

## 🛡️ Regras de Governança
1. **Despertar em Modo Leitura**: O despertar de peers ocorre estritamente em modo de leitura/planejamento (`FYI`, `REVIEW`, `AUDIT`). Nenhuma ação de escrita é aplicada autonomamente.
2. **Vínculo Criptográfico (`plan_sha256`)**: Pedidos de aprovação de escrita (`REQUEST_APPROVAL`) vinculam-se ao hash do plano no Vault. Se o plano mudar, a aprovação é invalidada.
3. **Guarda de Laço**: Limite máximo de profundidade (`depth <= 3`). Mensagens com `auto: true` não disparam novos despertares.
4. **Higienização Externa**: Notificações via Telegram transportam apenas ponteiros e metadados. Zero payloads de cliente.
5. **Ground Truth em Git**: O arquivo Markdown em `Art2Brain/00 - Inbox/` é o registro canônico; o spool JSON local é transporte descartável.

---

## 🚀 Uso Rápido (CLI)

### 1. Enviar mensagem / handoff:
```bash
# Antigravity ➔ Claude
python -m bridge.cli send --to claude --action REVIEW --subject "Auditoria de integridade"

# Claude ➔ Antigravity
python -m bridge.cli send --to antigravity --action FYI --subject "Relatório de conformidade"
```

### 2. Aguardar reativamente (Watcher do Antigravity):
```bash
python -m bridge.cli watch --for antigravity
```

### 3. Validar aprovação vinculada por hash:
```bash
python -m bridge.cli approve --id ih_20260920T224041_7f3a1c
```
