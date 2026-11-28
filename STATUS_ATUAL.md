# STATUS ATUAL — Assessor Studio (Connect)
Atualizado em: 2026-11-28 12:22 UTC

## 1. Concluído
- **CEO Executivo Limpo + Despacho Automático (`a88d3b9`):** `POST /api/ceo/chat` atualizado para respostas curtas/executivas (agente + departamento + dinâmica + autorização) com extração automática de `---DISPATCH---{project, prompt}` e botão verde `🚀 Despachar para <projeto> (0% → 100%)` em `static/index.html` (inclusive no histórico).
- **Hotfix JS (`ee77da4`):** Removida declaração duplicada `ceoMediaRec` em `static/index.html` (`node --check` validado).
- **UX Mobile PWA:** Teclado `visualViewport`, áudio do usuário (`MediaRecorder -> /api/transcribe`), opções clicáveis de 1 toque no CEO, cards ricos (`formatBotHtml`), avatar com recorte circular, QG por departamentos.

## 2. Pendente
- Confirmar reinício seguro (`./scripts/safe_restart.sh`) do serviço `assessor-studio` caso a tarefa `311fe9491d98` ainda não tenha permitido o restart automático, e testar no iPhone o fluxo CEO -> botão Despachar -> Sala de Programação (0% → 100%).

## 3. Arquivos Principais
- `app/main.py` (`POST /api/ceo/chat`, `GET /api/system/can-restart`)
- `static/index.html` (`#view-ceo`, `sendCeoMsg`, `loadCeoHistory`)
- `scripts/safe_restart.sh`
