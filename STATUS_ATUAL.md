# STATUS ATUAL — Assessor Studio (Connect)
Atualizado em: 2026-11-29 23:17 UTC

## 0. Selo de Qualidade automático (2026-11-29)
- **Causa do QA_PENDENTE_OU_ERRO:** (1) o último job de cada projeto foi marcado `error` por "Serviço reiniciado durante a tarefa" (reinício automático pós-entrega derrubou job na fila/rodando); (2) o Selo antigo aprovava qualquer job `done` sem rodar teste algum; (3) `pytest` não está instalado no servidor — teste real nunca rodaria por ele.
- **Correção aditiva:** `app/qa_seal.py` roda teste REAL ao fim de todo job (py_compile + `unittest discover`) e grava em tabela própria `qa_seals` (jobs.db). QA_OK só com testes passando; falha → `QA_ALERTA`; sem teste/timeout/erro → `QA_PENDENTE_OU_ERRO`.
- **CEO:** `ceo_brain` lê o selo por projeto (job `done` sem selo = não OK; job interrompido por reinício só vira OK após revalidação) e `qa_guard_reply` anexa "⏳ Em validação" se o CEO disser "pronto" sem QA_OK. Visível em `GET /api/ceo/brain` (`observability_qa.qa_by_project`).
- **Revalidação:** `POST /api/qa/revalidate {"project": "..."}` reexecuta o teste real e grava o selo no job mais recente.
- **Validação no sandbox:** 35/35 testes OK; teste real do projeto = QA_OK (35 testes). `ASSESSOR_QA_SEAL_DISABLE=1` desliga o selo (uso em testes).
- **Falta:** após o reinício do serviço, chamar `/api/qa/revalidate` para Assessor-Studio e confirmar QA_OK na produção.

## 1. Concluído
- **Cérebro do CEO — 5 Conexões Aditivas (`app/ceo_brain.py` + `app/main.py`):** plugadas no motor de decisão do CEO e na nova rota `GET /api/ceo/brain` de forma estritamente aditiva e sem tocar em `pastoreio.app.br`:
  1. **Memória real dos 6 projetos Connect:** leitura resiliente de `STATUS_ATUAL.md`/`STATUS.md` de Agiliza AI, Studio Visual Pro, Studio Real Face, Pastor One, PixCard e Assessor-Studio.
  2. **Radar de saúde dos serviços:** portas locais e systemd em modo somente leitura (com blindagem total de `pastoreio.app.br`).
  3. **Regras de Ouro:** evolução aditiva, bloqueio de dados fictícios e proteção estrita de credenciais injetadas nas decisões.
  4. **Observabilidade e Cota:** métricas de agentes, tempo médio de entrega e saúde das 8 ferramentas MCP.
  5. **Selo de QA / Guardião:** o CEO só reporta 'pronto' quando o teste real da Sala de Programação confirmar OK (`QA_OK`).
  - **Blindagem e Formato:** sanitização automática de IPs (`100.82.176.70`, `127.0.0.1`), senhas, tokens e domínio `pastoreio.app.br`; formato executivo de 2 blocos mantido.
  - **Validação:** 30/30 testes aprovados na suíte completa (`tests/test_ceo_brain.py` e demais módulos).

## 2. Pendente
- Testar os dois jobs sequenciais despachados pelo CEO que já estão aguardando ordenados na fila de execução do Assessor-Studio.
- (Opcional - Fatia 5): Persistência de jobs em disco para retomada automática após reinício do serviço.

## 3. Arquivos Principais
- `app/ceo_brain.py` (5 conexões do CEO, sanitização, radar somente leitura)
- `app/main.py` (injeção no prompt do CEO, `GET /api/ceo/brain`, mutex por projeto, heartbeat)
- `tests/test_ceo_brain.py` (testes automatizados das 5 conexões e sanitização)
