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
