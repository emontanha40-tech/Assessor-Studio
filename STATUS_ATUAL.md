# STATUS ATUAL — Assessor Studio (Connect)
Atualizado em: 2026-11-30

## 000000000000000. Resposta ao vivo (branch `claude/resposta-ao-vivo`, 2026-12-01)
- **Feito:** o texto do CEO aparece enquanto ele escreve (balão que cresce; a resposta final o substitui). `STUDIO_STREAM_TEXTO=0` desliga. +5 testes e teste no navegador (um balão só, formatação, sem emoji, sem erro de JS). 
- **Atenção:** o formato real dos eventos parciais do Claude **ainda não foi visto no servidor**. Conferir após atualizar; se não aparecer texto ao vivo, a resposta final continua chegando normalmente.
- **Falta:** ícones próprios nos painéis secundários; revisar a fatia A que o CEO fez; reinício automático sem confirmação; atualizar o servidor com tudo isso.

## 00000000000000. Conversa sem fila (branch `claude/conversa-sem-fila`, 2026-12-01)
- **Feito:** só obra espera a fila do projeto; conversa, pergunta e plano respondem na hora (um "Olá" chegou a esperar 17 min atrás de uma obra). +4 testes e 3 testes de fila ajustados (mensagem de obra); 246 testes, só falha o do token do GitHub.
- **Já na `main`:** pedido leve, testes confiáveis, sem emojis, progresso sem comandos crus (PR #15).
- **Falta:** resposta ao vivo (palavra por palavra); ícones próprios nos painéis secundários; revisar a fatia A que o CEO fez; reinício automático sem confirmação; atualizar o servidor com tudo isso.

## 0000000000000. Progresso sem comandos crus (branch `claude/progresso-limpo`, 2026-12-01)
- **Feito:** a linha laranja mostra frases em português ("Rodando os testes", "Lendo o projeto"…) no lugar do comando de terminal; o cartão "Aprovar?" segue mostrando o comando completo. +2 testes (244; só falha o do token do GitHub).
- **Falta:** resposta ao vivo (palavra por palavra); conversa sem esperar obra (fila por projeto); ícones próprios nos painéis secundários; revisar a fatia A que o CEO fez; reinício automático sem confirmação; modo "aplicar?" para obras.

## 000000000000. Sem emojis (branch `claude/sem-emojis`, 2026-12-01)
- **Regra nova do pastor:** nada de emojis na interface; só ícones premium.
- **Feito:** `app/texto_limpo.py` limpa respostas, histórico, etapas, progresso, rodapés e opções; `tema-claude.js` limpa a tela e desenha os cartões "Aprovar?" com ícones SVG (conferido no navegador: sem emoji, sem erro de JS). +9 testes (242; só falha o do token do GitHub).
- **Falta:** ícones próprios para os painéis secundários; linha de progresso sem comandos crus; resposta ao vivo; conversa sem esperar obra; revisar a fatia A que o CEO fez.

## 00000000000. Testes confiáveis (branch `claude/testes-confiaveis`, 2026-12-01)
- **Pedido leve no ar** (PR #12; servidor atualizado e reiniciado às 19:03): "Olá" responde em **5,6 s**, curto e natural, sem o molde de entrega.
- **Falha achada pelo pastor no iPhone:** o CEO disse que a fatia A estava feita, mas os testes não rodaram (`fastapi` ausente no Python do sistema). Mudança podia passar sem teste.
- **Feito:** `PATH` do agente começa pelo Python do projeto; testes reais na cópia isolada **antes de aplicar** (falha bloqueia; sem teste avisa). +8 testes (233; só falha o do token do GitHub).
- **Falta:** sem emojis (ícones premium), linha de progresso sem comandos crus, resposta ao vivo, conversa sem esperar obra, revisar a fatia A que o CEO fez numa cópia isolada.

## 0000000000. Pedido leve (branch `claude/pedido-leve`, 2026-12-01)
- **Caminho rápido no ar** (PR #11, servidor atualizado e reiniciado): um "Olá" responde em **8,2 s** (antes ~150 s). Botões brancos funcionando.
- **Fatia 1 (esta):** com a sessão ligada, o pedido ao Claude é enxuto (sem o molde fixo de entrega e sem a "autonomia total"). `STUDIO_PROMPT_LEVE=0` volta ao antigo. +3 testes.
- **Falta:** resposta ao vivo (palavra por palavra); conversa não espera obra (fila por projeto); limpar Gemini/Ollama do roteador; conferir no iPhone o tom das respostas.

## 000000000. Caminho rápido do CEO (branch `claude/caminho-rapido`, 2026-12-01)
- **Ligado no servidor** `STUDIO_SESSION_MODE=1` (reinício às 17:21; testes reais com o Claude: memória, retomada e permissões com aprovação de uso único ✅). Teste no iPhone: o CEO respondeu, mas **levou ~3 min** (resposta do modelo: 8 s).
- **Causa (registros do servidor):** `cli_session.wants()` só usava o Claude na camada "claude"; o Seletor escolhia camadas baratas e o roteador antigo tentava IA local (`ollama/qwen3.5:2b`, tempo esgotado) e Gemini (`gemini-3.8-flash-high`, modelo inválido) antes de responder.
- **Feito nesta fatia:** sessão do Claude para todo pedido automático; sem briefing e sem rodapés do Mentalista; tela não desenha o briefing antigo do histórico. +4 testes. Detalhes em `docs/SESSAO-CONTINUA.md`.
- **Falta:** fila por projeto (obras longas travam a conversa), resposta ao vivo, limpar Gemini/Ollama do roteador.

## 00000000. Etapa 3, fatia 1 — ambiente mínimo do agente (branch `claude/etapa3-ambiente-minimo`, 2026-11-30)
- **Feito:** o agente (`claude`) deixou de herdar todas as variáveis do servidor. `permissions.ambiente_do_agente()` entrega só uma lista fixa (PATH, HOME, idioma, proxy/certificados, login do Claude…). Chaves e senhas (`FAL_KEY`, `GEMINI_API_KEY`, PINs, tokens) **não chegam mais ao agente**. `STUDIO_AGENT_ENV_EXTRA=NOME1,PREFIXO_*` libera nomes específicos; `STUDIO_AGENT_ENV=total` volta ao antigo (emergência).
- **Testes:** +5 (lista, extras, modo total, ambiente do servidor intacto, e o CLI de mentira confirma que não recebe as chaves). Suíte: 217, só a falha de ambiente (token do GitHub).
- **Risco a conferir no servidor:** se o login do Claude usar uma variável que não está na lista, o agente pede login. Rodar `scripts/sessao_smoke.py` e, se falhar, usar `STUDIO_AGENT_ENV_EXTRA` com o nome da variável. Plano completo em `docs/ETAPA3-ISOLAMENTO.md` (PR #7).
- **Falta (etapa 3):** sondar o servidor (Docker?), contêiner descartável, internet por lista, registro em tabela, texto do cartão.

## 0000000. Etapa 2 + visual "CEO" — PRONTA PARA REVISÃO (branch `claude/etapa2-permissoes-aprovacao`, 2026-11-30)
**Não juntar na `main` sem pedido do pastor. Antes de ligar `STUDIO_SESSION_MODE=1` no servidor, rodar `python3 scripts/sessao_smoke.py` e `python3 scripts/permissoes_smoke.py` (o formato real dos eventos e de `permission_denials` só foi testado com um CLI de mentira).**
- **Feito, testado e conferido em capturas (iPhone 390 e 360 px, claro; sem rolagem lateral, sem erros, contraste AA):** tema "Conversa" (`static/tema-claude.css`/`.js`: modo claro sempre, ícones de 44 px, laranja `#C6613F`); app renomeado para **CEO**; cabeçalho limpo (abas saíram; Repositórios, Time de IAs, QG dos Agentes e Dicionário estão no menu ⋯, que agora é opaco; **a aba CEO Executivo foi escondida**, o backend dela continua); 152 trocas de cor única em `index.html` + regra de botões/ícones; **linha laranja de progresso** (símbolo girando + palavra da operação + tempo, sem barras grandes); **botões brancos de sugestão** (`app/guided.py`: o agente devolve `---OPCOES---`, o servidor tira do texto e entrega `options`; opções de reserva por tipo de pedido); sem "Briefing da Missão" a cada envio (volta com `localStorage.studioBriefing='1'`); cartão "Aprovar?" já desenhado na tela (backend ainda não).
- **Acompanhamento só em português** (23 textos do servidor; ferramentas desconhecidas e falas do agente em inglês não aparecem) e **rapidez calibrada** (consulta de tarefa 1,5 s, progresso 0,5 s, resposta em cascata).
- **Testes:** 147 (146 passam; a falha é só de ambiente, falta token do GitHub). Bug achado e corrigido pelos testes: a linha `---VOZ---` era confundida com uma opção.
- **Feito (ligações do Programador Sênior, `app/fatias.py`, `docs/FATIAS.md`):** refinador (pedido grande sem numeração e pedido vago viram etapas/plano com opções), **seletor por fatia** (ajudante e custo por etapa; orçamento esgotado para a fila) e **QA entre fatias** (sintaxe; testes com `STUDIO_QA_FATIA=testes`; reprovou = fila para). 167 testes (166 passam). Achado: o Arquiteto trata "melhora o app" como conversa/modelo local.
- **Feito (permissões, `docs/PERMISSOES.md`):** `app/permissions.py` (3 níveis: livre / pede aprovação / sempre bloqueado), `app/approvals.py` + `app/routes_approvals.py` (cartão "Aprovar?": uso único, comando exato, vale 30 min, permissão nasce no servidor), vigilância "ainda anda" (corta só sem atividade por 300 s ou passando de 3600 s). `STUDIO_PERMISSIONS=livre` volta ao antigo. Suíte: 212 testes, só a falha de ambiente (token do GitHub). Testado no navegador: cartão vem do servidor, Recusar funciona.
- **Limites:** só vale com `STUDIO_SESSION_MODE=1`; aprovação feita em cópia isolada roda na pasta principal; sessão não é retomada em worktree; não é isolamento (próximo passo de big tech: contêiner descartável sem suas chaves).
- **Já descoberto:** o worktree isolado já é o padrão para pedidos de construção.

## 000000. Etapa 1 — conversa contínua (2026-11-30, branch `claude/etapa1-sessao-estilo-progresso`)
- **`app/cli_session.py` + `docs/SESSAO-CONTINUA.md`:** Claude Code em modo conversa — memória por usuário/projeto/pasta (`--resume`), estilo de conversa como instrução de sistema (português simples, avisar passos, honestidade, **perguntar antes de ações de fora**) e progresso real do `stream-json` na linha "Programador" do Escritório Vivo. **Desligado por padrão** (`STUDIO_SESSION_MODE=1`).
- **Segurança do encaixe:** falha de login/cota/CLI cai no caminho antigo; estouro de tempo não repete; retomada que falha recomeça uma vez; "Limpar contexto" esquece a sessão; prompt vai por stdin.
- **Testes:** +30 (fake do CLI em `tests/fake_claude.py`). Flags conferidas no CLI 2.1.332. **Não validado com o Claude real:** rodar `python3 scripts/sessao_smoke.py` no servidor antes de ligar.
- **Falta (etapa 2):** trocar `--dangerously-skip-permissions` por política + cartão "Aprovar?"; worktree por padrão; vigilância "ainda anda" no lugar do tempo fixo. Otimização de custo: com sessão retomada, o pipeline ainda reenvia contexto/histórico em todo pedido.

## 00000. MCP com token + correção do login (2026-11-30, branch `claude/mcp-token-e-login`)
- **Token de acesso ao MCP** (`app/mcp_auth.py`, `docs/MCP-TOKEN.md`): `Authorization: Bearer mcp_...`, só o hash fica no banco (`mcp_tokens` em `jobs.db`), validade 1–365 dias, revogável, escopos `read` (7 ferramentas só de leitura, conferidas no código do Assessor-Programacao; `memoria_anotar` grava e fica só no `full`) e `full` (só admin cria). Token não cria token. 60 chamadas/min. Cookie (PIN) segue com acesso total.
- **Login:** o IP vem da conexão real; `X-Forwarded-For` só vale vindo de proxy de confiança (`STUDIO_TRUSTED_PROXIES`, padrão 127.0.0.1/::1) — fim do desvio do bloqueio por cabeçalho forjado. Novo limite por usuário (20 erros/15 min, qualquer IP).
- **Segurança do plano B do MCP:** se a extensão falhar, só acesso total usa o servidor base (que não confere escopo).
- **Testes:** +27 (IP, janela deslizante, tokens, escopos, e2e com token, login). `scripts/mcp_smoke.py` aceita `--token`.
- **Atenção no servidor:** se o app ficar atrás de proxy que não seja a própria máquina, configurar `STUDIO_TRUSTED_PROXIES`, senão todos aparecem com o IP do proxy e compartilham o bloqueio.
- **Regras de engenharia sênior no projeto:** copiadas do Assessor-Programacao para `docs/` e referenciadas em `CLAUDE.md`, `GEMINI.md` e `AGENTS.md` (bloco `regras-engenheiro-senior-v1`, colocado no FIM dos arquivos: o Studio injeta só os primeiros 1.200 caracteres nos comandos dos agentes e as regras já entram pela biblioteca, então no início seriam custo repetido). Se a fonte mudar, atualizar a cópia (cabeçalho indica o commit de origem).
- **Suíte com a biblioteca real:** 104 testes, 1 falha só de ambiente (sem token do GitHub fora do servidor).
- **Falta:** testar com o Claude conectado de verdade; ferramentas de leitura novas (tarefas/QA/lições); registro das chamadas em tabela; ferramentas de ação com confirmação.

## 0000. Auditoria — prioridade baixa (2026-11-30, branch `claude/prioridade-baixa`)
- **Nenhum erro engolido em silêncio em `app/`:** os 53 `except Exception` restantes agora registram no log (aviso de uma linha + detalhe completo em nível DEBUG; as sondas "serviço no ar?" só em DEBUG para não poluir). Teste `tests/test_sem_erros_silenciosos.py` (roda no CI) falha se alguém voltar a esconder um erro.
- **Código duplicado removido:** `app/routes_auxiliary.py` (cópia não ligada de rotas que continuam no `main.py`) foi apagado; o `main.py` segue com as versões ativas.
- **Falta:** retomar automaticamente tarefas do chat após reinício (precisa de decisão: refazer código sozinho tem risco); dividir o restante do `main.py` (~3.200 linhas); MCP com ações (hoje só leitura).

## 000. Auditoria — prioridade média (2026-11-30, branch `claude/prioridade-media`, parte da `claude/auditoria-prioridade-alta`)
- **Agentes colaboram de verdade (`app/evolution.py`):** a retrospectiva lê fatos de `jobs.db` (erros, interrupções, selos de QA) e só propõe quando há evidência (sem mais frases fixas nem repetição). Aprovar põe a habilidade **em prova**; a nota só sobe quando o indicador melhora (`comprovada`); se não melhorar, a habilidade é retirada. As lições entram no prompt do CEO (Conexão 6) e da Sala de Programação. Tela da Sala de Evolução mostra evidência e estado. RH não duplica mais a mesma anotação.
- **Fábrica Noturna executa:** `STUDIO_NIGHT_FACTORY=1` liga o executor (janela 22h–6h, fuso `STUDIO_TZ`, uma tarefa por vez, QA ao final; pedidos interrompidos por reinício voltam à fila, até 2 tentativas). **Desligada por padrão.**
- **MCP:** teste de ponta a ponta (`tests/test_mcp_e2e.py`) e `scripts/mcp_smoke.py <url> <usuario> <pin>` para conferir o servidor no ar. Corrigido: as rotas MCP agora vêm de `app/routes_mcp.py` (antes o módulo era código morto e as chamadas não eram registradas no log).
- **main.py:** saíram dele as rotas de evolução e as de MCP (3.411 → ~3.240 linhas). `routes_auxiliary.py` (cópia não ligada) foi apagado na prioridade baixa.
- **Testes:** +26 (evolução, fábrica noturna, executor, MCP).

## 00. Auditoria — prioridade alta (2026-11-30, branch `claude/auditoria-prioridade-alta`)
- **Logs:** `app/logging_setup.py` grava em console e `data/logs/studio.log` (rotativo, segredos ocultos; nível via `STUDIO_LOG_LEVEL`). 34 erros que antes eram engolidos em silêncio (`except Exception: pass`) agora são registrados; erros não tratados viram log + resposta 500 amigável; chamadas MCP registradas (ferramenta, usuário, tempo); tarefas interrompidas por reinício são contadas no log.
- **Login:** PIN ausente gera PIN aleatório de 6 dígitos (fim do 2026/2027 padrão); aviso no log se o PIN for fraco (`STUDIO_REQUIRE_STRONG_PIN=1` recusa subir); limite de 5 erros em 5 min → bloqueio de 5 min (HTTP 429); sessão agora tem data de emissão e expira em 30 dias; cookie `secure` em HTTPS. **Efeito:** todos precisam entrar de novo uma vez (formato novo do cookie).
- **Caminhos configuráveis:** `app/config.py` (`STUDIO_PROJECTS_ROOT`, `STUDIO_PROJECTS_ROOT_ESPOSA`, `ASSESSOR_ROOT`); padrão igual ao do servidor atual.
- **Dados pessoais fora do Git:** `data/iphone_inbox`, `backoffice`, `missions`, `ceo_history.json` saíram do controle de versão e entraram no `.gitignore` (continuam no disco; ficam no histórico antigo do Git).
- **CI:** `.github/workflows/testes.yml` (sintaxe + testes que não dependem do Assessor-Programacao).
- **Testes:** +12 sem dependências (`test_security`, `test_logging`) e +3 de login completo (`test_login_seguranca`).
- **Falta:** retomada automática de tarefas após reinício; dividir `main.py`; trocar os 45 `except Exception` restantes que devolvem valor padrão por tratamento específico.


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
