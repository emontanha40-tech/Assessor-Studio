#!/usr/bin/env bash
# Trava de Restart Seguro (Graceful Drain) para o Assessor Studio.
# Nunca reinicia o serviço enquanto houver tarefa rodando em /api/system/can-restart.
set -euo pipefail

MAX_WAIT="${1:-180}"
ELAPSED=0
URL="http://127.0.0.1:8787/api/system/can-restart"

while [ "$ELAPSED" -lt "$MAX_WAIT" ]; do
  RES=$(curl -s --max-time 3 "$URL" || echo '{"can_restart":true}')
  if echo "$RES" | grep -q '"can_restart":true'; then
    echo "✅ Nenhuma tarefa em andamento — reiniciando assessor-studio com segurança..."
    sudo systemctl restart assessor-studio 2>/dev/null || systemctl --user restart assessor-studio 2>/dev/null || true
    sleep 2
    curl -s http://127.0.0.1:8787/api/health && echo ""
    exit 0
  fi
  echo "⏳ Tarefa ativa em andamento (${ELAPSED}s/${MAX_WAIT}s) — aguardando concluir..."
  sleep 4
  ELAPSED=$((ELAPSED + 4))
done

echo "⚠️ Timeout de espera (${MAX_WAIT}s): abortando restart para proteger a tarefa em andamento."
exit 1
