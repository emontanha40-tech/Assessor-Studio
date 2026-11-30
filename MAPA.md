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
- `app/qa_seal.py` — Selo de Qualidade: teste real ao fim de cada job (QA_OK / QA_ALERTA / QA_PENDENTE_OU_ERRO) em `qa_seals`; usado por `app/ceo_brain.py`
- `app/ceo_brain.py` — Cérebro do CEO (5 conexões + Selo de QA por projeto)

- `app/config.py` — caminhos configuráveis por variável de ambiente
- `app/logging_setup.py` — logs em arquivo rotativo com segredos ocultos (`data/logs/studio.log`)
- `app/security.py` — sessão com validade, limite de tentativas de login, checagem de PIN fraco
- `app/evolution.py` / `app/routes_evolution.py` — Sala de Evolução baseada em fatos, com prova e lições compartilhadas
- `app/night_factory.py` — fila + janela + recuperação da Fábrica Noturna (executor em `app/main.py`, opt-in)
- `scripts/mcp_smoke.py` — conferência da conexão MCP no servidor no ar
- `app/mcp_auth.py` — tokens de acesso ao MCP (hash, validade, revogação, escopos); guia em `docs/MCP-TOKEN.md`
- `docs/REGRAS_ENGENHEIRO.md`, `docs/REGRAS_ENGENHEIRO_SENIOR.md` — cópia das regras de engenharia do Assessor-Programacao (fonte única lá; IP do servidor trocado por marcador)
- `app/cli_session.py` — conversa contínua com o Claude (memória, estilo, progresso real); guia em `docs/SESSAO-CONTINUA.md`; `scripts/sessao_smoke.py` confere no servidor
