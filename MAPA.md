# MAPA — Assessor-Studio

**Resumo:** Web App Mobile-First (PWA) do Assessor de Programação com Escritório Vivo dos Agentes em tempo real, Chat texto/áudio e multi-usuário (Você / Esposa).
**Raiz isolada:** `/home/ubuntu/workspaces/Projetos/Assessor-Studio`

## Estrutura de Pastas
- `app/` — Backend FastAPI + WebSocket + autenticação + integração com `Assessor-Programacao`
- `static/` — Frontend Mobile-First (PWA, Escritório Vivo SVG animado, Chat + Microfone)
- `tests/` — Testes automatizados
- `docs/` — Ideias, progresso e documentação

## Arquivos-Chave
- `app/main.py` — Servidor FastAPI + WebSocket de eventos dos agentes + API de chat/áudio
- `static/index.html` — Interface Mobile-First (PWA) com Escritório Vivo dos 5 agentes
- `static/manifest.json` — Manifesto PWA ("Adicionar à Tela de Início")

## Regra de Contexto Isolado
- Trabalhe **estritamente dentro desta pasta** (consumindo `Assessor-Programacao` como biblioteca).
- Leia primeiro `MAPA.md` e `STATUS_ATUAL.md`.
