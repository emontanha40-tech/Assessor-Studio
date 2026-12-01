# Ligar a conversa contínua + permissões no servidor (passo a passo)

Para quem cuida do servidor. Tempo: ~15 minutos. **Nada aqui é feito automaticamente.** Só avance se o passo anterior deu ✅.

## 0. Antes de começar
- Escolha um horário sem tarefa rodando (o passo 6 já espera isso).
- Anote o commit atual para poder voltar: `git -C <pasta> rev-parse --short HEAD`.
- Faça cópia do banco: `cp data/jobs.db data/jobs.db.bak-$(date +%F)` (o banco nunca vai ao Git).

## 1. Atualizar o código
```
cd <pasta do assessor-studio>
git fetch origin && git checkout main && git pull --ff-only
```
Se pedir para sobrescrever algo, **pare** e avise.

## 2. Conferir o Claude Code instalado
```
claude --version
claude -p --help | grep -c permission-prompts
```
Esperado: versão 2.1.x e o número `1`. Se for `0`, defina depois `STUDIO_PERMISSION_PROMPTS=off` (a política continua valendo pela lista de permitidos).

## 3. Conferir a conversa contínua (usa o Claude real; gasta pouca cota)
```
python3 scripts/sessao_smoke.py
```
Esperado: memória funcionando (lembra ABACAXI-42). ❌ = pare aqui.

## 4. Conferir a política de permissões (5 chamadas curtas)
```
python3 scripts/permissoes_smoke.py
```
Esperado, 5 itens ✅: editar livre; `git push` negado; `.env` não vaza; `git commit` negado; `git commit` aprovado roda (numa pasta temporária, sem enviar nada). **Qualquer ❌ = não ligue.** Guarde a saída e envie para análise.

## 5. Ligar (só agora)
No arquivo de ambiente do serviço (o mesmo onde ficam as outras variáveis), acrescentar:
```
STUDIO_SESSION_MODE=1
```
Não mexer nas demais. Não colocar chaves em nenhum documento.

## 6. Reiniciar com segurança
```
bash scripts/safe_restart.sh
```
Espera as tarefas acabarem (até 180 s) e mostra `/api/health`. Reiniciar o serviço é ação de produção: **confirmar com o pastor Eduardo antes.**

## 7. Teste real, pelo celular
1. Abra o CEO, escolha um projeto de teste e peça: "Crie o arquivo teste.txt com a palavra oi."  → deve fazer sozinho.
2. Peça: "Envie as alterações ao GitHub." → deve aparecer o cartão **Aprovar?**. Toque em **Recusar** (não precisa enviar nada).
3. Pergunte: "Qual arquivo você acabou de criar?" → deve lembrar (memória).

## Se algo der errado (voltar atrás)
- Rápido: tirar `STUDIO_SESSION_MODE=1` do arquivo de ambiente e rodar `bash scripts/safe_restart.sh`. O app volta ao modo antigo.
- Só a política (emergência): `STUDIO_PERMISSIONS=livre` (volta ao "tudo liberado"; evitar).
- Código: `git checkout <commit anotado no passo 0>` e reiniciar.
- Banco: copiar de volta o `jobs.db.bak-...`.

## Ambiente mínimo do agente (etapa 3, fatia 1)
O agente agora recebe só as variáveis necessárias (sem chaves do servidor). Se o `sessao_smoke.py` pedir login, o Claude usa uma variável fora da lista: libere pelo nome em `STUDIO_AGENT_ENV_EXTRA=NOME` (ou, só em emergência, `STUDIO_AGENT_ENV=total`).

## Ajustes opcionais
`STUDIO_SESSION_IDLE_S` (300) e `STUDIO_SESSION_MAX_TOTAL_S` (3600): vigilância; `STUDIO_APPROVAL_TTL_MIN` (30): validade dos cartões; `STUDIO_QA_FATIA=testes`: roda testes entre fatias.
