# Acesso ao MCP por token

Clientes externos (como o Claude) não fazem login por PIN. Para eles existe o **token de acesso**.

## Criar um token
1. Entre no Assessor-Studio (login normal com PIN).
2. Envie `POST /api/mcp/tokens` com `{"name": "Claude no celular", "scope": "read", "days": 90}`.
3. A resposta traz o campo `token` (começa com `mcp_`). **Ele só aparece uma vez.** Guarde em local seguro.

| Escopo | O que pode | Quem cria |
|---|---|---|
| `read` | Só ferramentas de leitura: `docker_containers_status`, `service_recent_logs`, `projects_health_check`, `git_status`, `systemd_status`, `memoria_buscar`, `finops_relatorio` | Qualquer usuário |
| `full` | Todas, inclusive `memoria_anotar` (que grava na memória do Mentalista) | Só o administrador |

Validade: de 1 a 365 dias (padrão 90).

## Usar
Envie o cabeçalho `Authorization: Bearer mcp_...` para `POST /api/mcp/rpc` (JSON-RPC 2.0) ou `POST /api/mcp/call`.

Conferir se está tudo certo:
```
python3 scripts/mcp_smoke.py https://seu-servidor:8787 --token mcp_xxxxx
```

## Ver e revogar
- `GET /api/mcp/tokens` lista seus tokens (nunca mostra o segredo).
- `DELETE /api/mcp/tokens/{id}` revoga na hora.
- Um token **não** cria, lista nem revoga tokens: isso exige o login com PIN.

## Segurança
- No banco fica só o hash do token. Se perder o token, revogue e crie outro.
- Limite de 60 chamadas por minuto por token (`STUDIO_MCP_RATE`).
- Cada uso aparece no log (`data/logs/studio.log`) com o id do token, nunca o segredo.
- Ferramentas extras de leitura podem ser liberadas ao escopo `read` com `STUDIO_MCP_READ_TOOLS=nome1,nome2`.

## IP do cliente e bloqueio de login
O limite de tentativas de login usa o IP real. O cabeçalho `X-Forwarded-For` só é aceito se a conexão vier de um proxy de confiança (padrão: a própria máquina, `127.0.0.1` e `::1`). Se o app ficar atrás de outro proxy (ex.: Tailscale Serve em outra interface), liste-o em `STUDIO_TRUSTED_PROXIES` (IPs ou faixas separados por vírgula).
