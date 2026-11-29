# STATUS ATUAL — Assessor Studio (Connect)
Atualizado em: 2026-11-29 13:00 UTC

## 1. Concluído
- **Fatia 4 (Fila e Estabilidade de Jobs Validada ao Vivo):** fila/mutex por projeto em `_run_chat_job` (com serialização e proteção contra conflitos de worktree), heartbeat de `updated_at`/`step_label` a cada 15s em `data/jobs.db`, timeouts dinâmicos (`STUDIO_LLM_TIMEOUT`, `STUDIO_LLM_TIMEOUT_LONG`, `STUDIO_LLM_TIMEOUT_NIGHT`=900s). Validada com sucesso em produção com 3 jobs concorrentes no iPhone mantendo a fila íntegra e sem conflito de repositório. Teste: `tests/test_job_queue.py` (4/4 ok).
- **Fatia 3 (Observabilidade MCP & Rotas Auxiliares):** modularização aditiva de `app/main.py` com integração transparente de `mcp_observability.py` (3 novas tools MCP: `docker_containers_status`, `service_recent_logs`, `projects_health_check` com mascaramento de segredos), `observability.py`, `routes_mcp.py` e `routes_auxiliary.py`. Suíte completa de 24/24 testes aprovada sem regressões.
- **CEO Executivo + Despacho Automático:** `POST /api/ceo/chat` com extração automática de `---DISPATCH---` e botão verde `🚀 Despachar para <projeto>` funcionando de ponta a ponta no iPhone.

## 2. Pendente
- Testar os dois jobs sequenciais despachados pelo CEO que já estão aguardando ordenados na fila de execução do Assessor-Studio.
- (Opcional - Fatia 5): Persistência de jobs em disco para retomada automática após reinício do serviço.

## 3. Arquivos Principais
- `app/main.py` (mutex por projeto, heartbeat, rotas MCP estendidas)
- `app/mcp_observability.py` & `app/observability.py` (tools MCP de observabilidade)
- `tests/test_job_queue.py` & `tests/test_mcp_observability.py` & `tests/test_studio.py`

- Checkpoint automático Assessor Studio (2026-11-29 13:00 UTC).
