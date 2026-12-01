# Política de permissões dos agentes (etapa 2)

Troca o `--dangerously-skip-permissions` (tudo liberado) por uma política com três níveis. Vale para a **sessão contínua** (`STUDIO_SESSION_MODE=1`); o caminho antigo continua como era, e a resposta **avisa** quando for usado.

## Os três níveis
| Nível | O que é | Exemplos |
|---|---|---|
| **Livre** (sozinho) | Ler o projeto, editar arquivos **dentro da pasta**, rodar testes e conferir sintaxe, comandos de leitura do Git | `Read`, `Edit` no projeto, `python3 -m unittest`, `git status/diff/log`, `ls`, `grep` |
| **Pede aprovação** (cartão "Aprovar?") | Qualquer outra coisa | `git push`, `git commit`, `systemctl`, `docker`, `pip/npm install`, `curl`, `rm` (sem `-rf`), `mv/cp` |
| **Sempre bloqueado** (sem botão) | Perigoso demais | `sudo`, `rm -rf`, push forçado, `git reset --hard`, `git clean`, mexer em `.env`/chaves, comandos compostos com `|`, `;`, `&&`, `>` |

Em **planejar/orientar** o agente só **lê** (`--permission-mode plan`).

## Como funciona
1. O CLI roda com `--permission-mode acceptEdits --permission-prompts none --allowedTools … --disallowedTools …`. O que não está na lista livre é **negado na hora** e vem em `permission_denials` do resultado.
2. O servidor traduz cada negação em um **cartão em português** (título, por quê, comando) e responde com `approvals`.
3. O pastor toca **Aprovar e continuar** ou **Recusar** (`POST /api/approvals/{id}/decide`).
4. Aprovado: o servidor inicia a continuação com `approval_id`. A liberação é **só aquele comando exato, uma única vez** e **vale 30 min** (`STUDIO_APPROVAL_TTL_MIN`). Gasta a primeira vez, não vale de novo.
5. Os cartões pendentes voltam ao recarregar a página (`GET /api/approvals?status=pending`).

## Segurança do desenho
- A permissão **nasce no servidor** a partir do que o agente tentou; o cliente só manda o id do cartão (nunca o padrão). Só o **dono** vê e decide.
- Comando **composto**, com **curinga** ou **longo** demais nunca ganha botão (o agente é orientado a pedir um passo de cada vez).
- Segredos no comando são ocultados no cartão e no log.
- Máximo de 20 pedidos pendentes por usuário; pedido igual pendente não gera cartão repetido.
- O estilo do agente diz: se algo for negado, **não tente contornar**, explique e pare.

## Vigilância "ainda anda"
O limite fixo de 3 a 5 minutos acabou. A execução só é cortada se ficar **sem nenhuma atividade** por `STUDIO_SESSION_IDLE_S` (padrão 300 s) ou passar do teto de `STUDIO_SESSION_MAX_TOTAL_S` (padrão 3600 s). Trabalho lento mas ativo **não** é interrompido. Estouro de tempo continua **sem repetir** a tarefa.

## Configuração
| Variável | Padrão | Para quê |
|---|---|---|
| `STUDIO_PERMISSIONS` | `politica` | `livre` volta ao antigo (**só emergência**) |
| `STUDIO_PERMISSION_PROMPTS` | detectado | `off` se o CLI não tiver `--permission-prompts` |
| `STUDIO_APPROVAL_TTL_MIN` | 30 | validade do cartão e da aprovação |
| `STUDIO_SESSION_IDLE_S` / `STUDIO_SESSION_MAX_TOTAL_S` | 300 / 3600 | vigilância "ainda anda" |

## Observação do teste real (2026-12-01)
No servidor, com o Claude real, `git push` foi negado e virou cartão, e a leitura do `.env` foi bloqueada. O comando `date` **não** foi negado: o próprio Claude Code libera sozinho alguns comandos de leitura inofensivos. Por isso o teste usa `git commit`, que não está nessa lista.

## Limites conhecidos
- A política é **defesa em profundidade**, não isolamento. O ideal de grande empresa é rodar o agente em **contêiner descartável**, sem acesso às suas chaves (próxima evolução).
- Em cópia isolada (worktree), o comando aprovado roda na pasta **principal** do projeto, depois que a cópia foi aplicada; a conversa não é retomada (cada worktree é uma pasta nova).
- Se o servidor usar o caminho alternativo (sessão indisponível), **não há política**; a resposta diz isso.

## Conferir no servidor, com o Claude real
`python3 scripts/permissoes_smoke.py` (5 chamadas curtas). **Se algum item der ❌, não ligue `STUDIO_SESSION_MODE`.**
