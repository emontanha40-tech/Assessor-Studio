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
