# Conversa contínua com o agente (etapa 1)

Objetivo: aproximar o Assessor de Programação da dinâmica de conversa que o pastor tem com o Claude no chat.

## O que muda (quando ligado)
1. **Memória da conversa:** o Studio guarda o `session_id` do Claude por usuário + projeto + pasta e usa `--resume` na mensagem seguinte. Expira em 24 h (`STUDIO_SESSION_TTL_H`) ou após 60 mensagens (`STUDIO_SESSION_MAX_TURNS`). O botão **Limpar contexto** esquece a sessão.
2. **Estilo de conversa:** o agente recebe instruções de sistema (`ESTILO` em `app/cli_session.py`): português simples, avisar o que vai fazer, trabalhar em fatias, relatar com honestidade e **parar para perguntar antes de ações de fora** (GitHub, Pull Request, produção, apagar dados, mensagens a terceiros). Com a memória, a resposta do pastor chega na mensagem seguinte e o agente continua.
3. **Progresso real:** o fluxo `stream-json` é traduzido em frases ("Lendo app/main.py", "Editando…", "Rodando: …") e aparece no Escritório Vivo na linha **Programador**. Atualiza no máximo a cada 1,5 s; comandos têm segredos ocultados.

## Como ligar
`STUDIO_SESSION_MODE=1` (desligado por padrão). Só vale quando a escolha efetiva é o Claude (camada `claude` ou provedor `claude`). Gemini, Codex e camadas baratas seguem o caminho antigo.

## Segurança do encaixe
- Se a sessão falhar por login, cota ou CLI ausente, o Studio usa o caminho antigo (e avisa o circuito de falhas do motor).
- Se estourar o tempo, **não repete** a tarefa (ela pode ter alterado arquivos).
- Se a retomada falhar, recomeça uma vez com sessão nova.
- Sessões em worktree isolado não são retomadas (cada worktree é uma pasta nova).
- O comando agora recebe o pedido pela entrada padrão (não pelos argumentos), evitando limite de tamanho e exposição na lista de processos.

## Etapa 2 (feita): permissões
Com `STUDIO_PERMISSIONS=politica` (padrão) o CLI roda com a política de permissões e cartão "Aprovar?" (veja `docs/PERMISSOES.md`); `livre` volta ao `--dangerously-skip-permissions`.

## Conferir no servidor
`python3 scripts/sessao_smoke.py` (2 chamadas curtas ao Claude real). Se o resultado mostrar ❌ em "memória" ou "retomada", **não ligue** `STUDIO_SESSION_MODE`.

## Caminho rápido (2026-12-01)
- **Com `STUDIO_SESSION_MODE=1`, todo pedido automático vai direto à sessão do Claude**, qualquer que seja a camada escolhida pelo Seletor. Antes só a camada "claude" usava a sessão; as outras caíam no roteador de custo (IA local, Gemini…), que no servidor levava minutos (IA local com tempo esgotado, nome de modelo inválido do Gemini). `STUDIO_SESSION_TIERS=claude` volta ao desenho antigo.
- **Sem briefing e sem rodapés do Mentalista** nas respostas ("MISSÃO EM EXECUÇÃO…", "Otimização Automática…", "Higiene Automática…"). `STUDIO_MODO_DETALHADO=1` traz tudo de volta. O briefing antigo que já está no histórico salvo não é mais desenhado na tela (`localStorage.studioBriefing='1'` mostra).
- **Evidência (servidor, 2026-12-01):** um "Olá" levava ~154 s e a resposta do Claude, 8 s. Os registros mostraram `Circuit breaker ABERTO para ollama/qwen3.5:2b (timed out)` e `gemini-3.8-flash-high (invalid model selection)` antes da resposta.
- **Ainda falta:** a fila de uma tarefa por projeto trava a conversa atrás de obras longas (10–17 min); resposta ao vivo (palavra por palavra); consertar ou desligar os modelos Gemini/Ollama do roteador.

## Pedido leve (2026-12-01, fatia 1)
- Com `STUDIO_SESSION_MODE=1` o pedido enviado ao Claude é **enxuto**: contexto do projeto, regras, histórico recente, as opções clicáveis e a linha `---VOZ---`. Saíram o molde fixo "STATUS / O QUE FOI FEITO / PRÓXIMO PASSO" e a instrução de "100% de autonomia" (que contradizia a política de permissões). A resposta passa a ser natural e curta, como no Claude.
- **Antes (teste no iPhone, 2026-12-01 18:44):** um "Olá" respondeu em 8,2 s, mas com "PRÓXIMO PASSO" numerado e "Sugestões" repetindo os botões.
- `STUDIO_PROMPT_LEVE=0` volta ao pedido completo antigo. Sem a sessão ligada nada muda.

## Testes confiáveis na cópia isolada (2026-12-01)
- **Problema (iPhone, 2026-12-01 19:04):** o CEO disse que a fatia A estava feita, mas "os testes não rodaram, porque falta o `fastapi` neste ambiente". O agente rodava `python3` do sistema, sem as bibliotecas do projeto, e a mudança podia seguir sem ter sido testada.
- **Agora:** o `PATH` do agente começa pelo Python do projeto (`<projeto>/.venv/bin`) e pelo Python do próprio servidor, então `python3 -m unittest` usa as bibliotecas certas (`cli_session.PATH_EXTRA`).
- **Trava antes de aplicar:** depois da revisão, o servidor roda os testes de verdade na cópia isolada (`qa_seal.run_real_qa`). **Teste que falha bloqueia a aplicação** ("Não apliquei… o projeto principal ficou intacto"). **Projeto sem teste ou erro ao testar não bloqueia, mas a resposta avisa** ("Não consegui testar automaticamente…"). Teste que passa mostra quantos.

## Sem emojis (2026-12-01)
- **Regra:** a interface do CEO não usa emojis do teclado, só texto e ícones próprios (traço fino, uma cor). Emojis aparecem como quadradinho vazio na fonte do app e destoam do visual.
- **Servidor:** `app/texto_limpo.py` (`sem_emoji`) limpa tudo o que vai para a tela: resposta final e histórico, etapas e progresso do `hub`, rodapé de tempo e projeto, opções clicáveis. O aviso vira "Atenção:" (não perde o sentido). O Claude também recebe a instrução de não usar emojis.
- **Tela:** `static/tema-claude.js` limpa o texto dos balões do assistente, menus e títulos (menos as mensagens do próprio pastor, `code` e campos de digitação), e vigia o que chega depois. Os cartões "Aprovar?" usam ícones SVG.
- **Limite:** painéis secundários (Repositórios, Time de IAs…) perdem o emoji, mas ainda não têm ícone próprio no lugar.

## Conversa sem esperar a obra (2026-12-01)
- **Problema:** a fila "uma tarefa por projeto" fazia um simples "Olá" esperar a obra de 10 a 17 minutos que estivesse rodando ("Na fila: aguardando outra tarefa…"). Um "Olá" chegou a esperar 1.041 s e terminar com erro.
- **Agora:** só obra (que pode alterar arquivos) entra na fila. Conversa, pergunta e plano (intenções `conversa`, `consulta`, `planejamento`) respondem na hora, em paralelo: esses modos só leem (permissão `plan`), então não disputam arquivos. Aprovações do cartão, `use_worktree` e modos de obra (`executar`, `work`) sempre esperam a fila. A decisão usa a mesma lógica de intenção do pipeline (`_intencao_efetiva`).

## Progresso sem comandos crus (2026-12-01)
- A linha laranja não mostra mais o comando de terminal ("Rodando: cd /home/ubuntu/workspaces/... && wc -l"). `cli_session.traduzir_comando` troca por uma frase curta em português: "Rodando os testes", "Conferindo a sintaxe", "Conferindo as mudanças", "Lendo o projeto", "Enviando ao GitHub", "Mexendo em um serviço"… Comando desconhecido vira "Rodando um comando". Caminhos e segredos nunca aparecem.
- O cartão "Aprovar?" continua mostrando o comando completo, porque é ali que o pastor decide.

## Resposta ao vivo (2026-12-01)
- **Como funciona:** o servidor pede ao Claude o texto aos poucos (`--include-partial-messages`, quando o CLI tem o recurso) e manda cada trecho para a tela pelo WebSocket (`partial_text`, no máximo a cada 0,15 s). A tela mostra um balão que cresce enquanto o CEO escreve (com a mesma formatação da resposta final); quando a resposta final chega, ela substitui o balão. Texto sem emojis, sem os marcadores `---VOZ---` e `---OPCOES---`, e sem segredos.
- **Desligar:** `STUDIO_STREAM_TEXTO=0`. CLI antigo, sem o recurso: segue como antes (só a resposta final).
- **Não validado com o Claude real:** o formato exato dos eventos `stream_event` foi escrito pela documentação do formato e testado com o Claude de mentira. Conferir no servidor depois de atualizar.
