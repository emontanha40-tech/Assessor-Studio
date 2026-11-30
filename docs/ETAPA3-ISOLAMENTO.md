# Etapa 3 — isolar o agente (PLANO, nada foi implementado)

Objetivo: se uma regra da política de permissões falhar (ou o agente for enganado por texto malicioso num arquivo ou página), o estrago fica limitado. Base: práticas da OpenAI (Codex: rede desligada e escrita só na pasta do projeto), da OWASP (permissão mínima, texto lido é entrada não confiável) e do próprio Claude Code (regras decidem o que se tenta; o isolamento do sistema decide o que se consegue).

## O que já achei no código (fatos)
- `app/cli_session.py` (`_run_once`) inicia o `claude` com `os.environ.copy()` e só remove `ANTHROPIC_API_KEY`. **O agente herda todas as variáveis do servidor** (chaves como `FAL_KEY`/`GEMINI_API_KEY`, tokens, PINs, se estiverem no ambiente). As regras bloqueiam ler `.env`, mas `env`/`printenv` não são liberados e, mesmo assim, é uma exposição desnecessária.
- Não há isolamento de sistema de arquivos nem de rede: o agente pode ler fora do projeto (a política só nega comandos).
- Docker existe nesta máquina de desenvolvimento; **não sei se existe no servidor** (preciso conferir; `bwrap` não está aqui).

## Fatias (uma por vez, cada uma validada)
1. **Ambiente mínimo (barato, alto valor, sem Docker).** Em vez de copiar tudo, passar ao agente só uma lista fixa: `PATH`, `HOME`, `LANG`, `TERM`, `TZ`, variáveis do login do Claude e as que o projeto realmente precisa. Teste: variável `SEGREDO_TESTE` do servidor não aparece para o agente. Variável `STUDIO_AGENT_ENV_EXTRA` para liberar nomes específicos.
2. **Sondar o servidor.** Script só de leitura: tem Docker/Podman? `bwrap`? Versão do kernel? O login do Claude (arquivos em `~/.claude`) funciona dentro de contêiner? Sem isso, não se decide a fatia 3.
3. **Execução isolada (contêiner descartável).** Imagem com Claude Code + Python/Node; monta **só** a pasta do projeto (ou o worktree) como gravável; `~/.claude` do login em modo restrito; **sem** as chaves do servidor; usuário sem privilégios; limites de CPU/memória/tempo; rede **desligada** por padrão. Escolha: `STUDIO_AGENT_ISOLATION=none|container` (padrão `none`, como hoje).
4. **Rede por lista de sites.** Só o necessário (API do Claude; GitHub só quando aprovado pelo cartão). Reaproveita o cartão "Aprovar?" para "liberar internet nesta tarefa".
5. **Registro das ações em tabela** (quem pediu, o que rodou, aprovado por quem, resultado), sem segredos, para auditoria.
6. **Texto do cartão revisado** contra manipulação: mostrar o comando real, curto, e avisar quando veio de conteúdo lido (arquivo/página) e não do pedido do pastor.

## Ordem e critérios
- Fatia 1 primeiro (não depende de nada, pode ir antes mesmo de ligar a sessão).
- Cada fatia: testes automáticos + teste real no servidor + atualização do `STATUS_ATUAL.md`; só liga depois de ✅.
- Voltar atrás sempre por variável de ambiente.

## Riscos e dúvidas em aberto
- O login por assinatura dentro de contêiner pode exigir montar credenciais do Claude: precisa de decisão do pastor (é ação sensível).
- Contêiner pode ficar mais lento e mudar caminhos (worktree, testes que usam rede).
- Docker no servidor e permissão para usá-lo: a confirmar na fatia 2.
- Isolamento reduz o risco, não elimina: continua valendo a aprovação humana e a revisão antes de produção.
