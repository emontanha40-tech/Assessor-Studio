"""Política de permissões dos agentes (etapa 2): em vez de `--dangerously-skip-permissions`.

Três níveis, para o Claude Code rodando em modo não interativo:

1. **Livre** (sozinho): ler o projeto, editar arquivos dentro da pasta do projeto, rodar testes, conferir
   sintaxe e comandos de leitura do Git.
2. **Pede aprovação** (cartão "Aprovar?"): qualquer outra coisa que o agente tente — enviar ao GitHub,
   salvar commit, reiniciar serviço, instalar pacotes, acessar a internet... O CLI NEGA na hora
   (`--permission-prompts none`) e informa o que foi negado em `permission_denials`; a tela mostra o cartão;
   se o pastor aprovar, só aquele comando EXATO é liberado, UMA vez.
3. **Sempre bloqueado** (sem botão de aprovar): apagar à força, sudo, empurrar à força, mexer em senhas/chaves.

`STUDIO_PERMISSIONS=livre` volta ao comportamento antigo (tudo liberado) — só para emergência.
Módulo puro, sem dependências do app (fácil de testar).
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlparse

from app.logging_setup import redact

POLITICA = "politica"
LIVRE = "livre"

# ---------------------------------------------------------------- o que é livre

FERRAMENTAS_LEITURA = ["Read", "Glob", "Grep", "LS", "TodoWrite", "Task"]

# Comandos seguros: viram `Bash(cmd)` e `Bash(cmd *)` (com e sem argumentos).
BASH_SEGUROS = [
    "git status", "git diff", "git log", "git show", "git rev-parse", "git ls-files", "git branch --show-current", "git add",
    "python3 -m unittest", "python -m unittest", "python3 -m py_compile", "python -m py_compile",
    "python3 -m pytest", "python -m pytest", "pytest",
    "node --check", "npm test", "npm run check", "npm run build", "npx tsc --noEmit", "tsc --noEmit",
    "ls", "pwd", "wc", "head", "tail", "cat", "grep", "rg", "mkdir",
]

# Só leitura (modo planejar/orientar: o agente não altera nada)
BASH_LEITURA = [c for c in BASH_SEGUROS if c.split()[0] in ("git", "ls", "pwd", "wc", "head", "tail", "cat", "grep", "rg")
                and c != "git add"]

# ------------------------------------------------------------ o que é bloqueado

# Regras para o CLI (disallowedTools): têm prioridade sobre qualquer liberação.
BLOQUEADOS_CLI = [
    "Bash(sudo *)", "Bash(rm -rf *)", "Bash(rm -fr *)", "Bash(rm -r -f *)",
    "Bash(git push --force *)", "Bash(git push -f *)", "Bash(git push * --force*)", "Bash(git push * -f*)",
    "Bash(git reset --hard*)", "Bash(git clean*)", "Bash(mkfs*)", "Bash(dd if=*)", "Bash(chmod -R 777*)",
    "Bash(curl * | sh*)", "Bash(curl * | bash*)", "Bash(wget * | sh*)", "Bash(wget * | bash*)",
    "Bash(*.env*)", "Bash(*id_rsa*)", "Bash(*id_ed25519*)", "Bash(*.pem*)", "Bash(*credentials*)", "Bash(*pastoreio*)",
    "Read(**/.env*)", "Edit(**/.env*)", "Write(**/.env*)", "Read(**/*.pem)", "Read(**/id_rsa*)", "Read(**/id_ed25519*)",
]

# Espelho em Python (para decidir se um pedido negado pode ou não ganhar botão "Aprovar")
_BLOQUEIOS = [
    (r"\bsudo\b", "usar privilégios de administrador"),
    (r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r", "apagar pastas inteiras à força"),
    (r"git\s+push\b.*(--force|\s-f\b)", "enviar ao GitHub à força"),
    (r"git\s+reset\s+--hard", "descartar alterações sem volta"),
    (r"git\s+clean\b", "apagar arquivos que ainda não foram salvos"),
    (r"\bmkfs\b|\bdd\s+if=", "mexer direto no disco"),
    (r"chmod\s+-R\s+777", "abrir as permissões de tudo"),
    (r"(curl|wget)[^|]*\|\s*(sh|bash|zsh)", "rodar um script baixado da internet"),
    (r"(\.env\b|id_rsa|id_ed25519|\.pem\b|credentials)", "mexer em senhas ou chaves"),
    (r"pastoreio", "mexer em um serviço protegido"),
]
_COMPOSTO = re.compile(r"(&&|\|\||;|\||`|\$\(|>|<|\n)")
_CURINGA = re.compile(r"[*?\[\]()]")
MAX_COMANDO = 300


# ------------------------------------------------- ambiente mínimo do agente (etapa 3, fatia 1)

# Só estas variáveis chegam ao agente. As chaves e senhas do servidor (FAL_KEY, GEMINI_API_KEY, tokens, PINs…) NÃO.
ENV_PERMITIDAS = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "LC_*", "TERM", "TZ", "TMPDIR", "PWD",
    "XDG_*", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN",          # login do Claude (assinatura)
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
    "VIRTUAL_ENV", "PYTHONPATH", "NODE_PATH",
)


def _casa(nome: str, padroes: tuple[str, ...] | list[str]) -> bool:
    for pad in padroes:
        if pad.endswith("*"):
            if nome.startswith(pad[:-1]):
                return True
        elif nome == pad:
            return True
    return False


def ambiente_do_agente(base: dict[str, str] | None = None, path_extra: list[str] | None = None) -> dict[str, str]:
    """Variáveis de ambiente entregues ao agente.

    `STUDIO_AGENT_ENV=minimo` (padrão): só a lista acima + o que estiver em `STUDIO_AGENT_ENV_EXTRA`
    (nomes separados por vírgula; aceita `PREFIXO*`). `STUDIO_AGENT_ENV=total` volta ao comportamento
    antigo (tudo, menos `ANTHROPIC_API_KEY`) — só para emergência.
    """
    base = dict(os.environ if base is None else base)
    base.pop("ANTHROPIC_API_KEY", None)   # o agente usa o login da assinatura
    if os.getenv("STUDIO_AGENT_ENV", "minimo").strip().lower() in ("total", "full", "tudo"):
        env = base
    else:
        extras = [e.strip() for e in os.getenv("STUDIO_AGENT_ENV_EXTRA", "").split(",") if e.strip()]
        permitidas = list(ENV_PERMITIDAS) + extras
        env = {k: v for k, v in base.items() if _casa(k, permitidas)}
    # `python3` do agente deve ser o do projeto (com as bibliotecas dele), e não o do sistema: sem isso os testes
    # falham com "No module named fastapi" e a mudança chega sem ter sido testada.
    dirs = [d for d in (path_extra or []) if d and os.path.isdir(d)]
    if dirs:
        env["PATH"] = os.pathsep.join(dirs + [p for p in env.get("PATH", "").split(os.pathsep) if p and p not in dirs])
    return env


def modo() -> str:
    """`politica` (padrão) ou `livre` (emergência: volta ao comportamento antigo)."""
    return LIVRE if os.getenv("STUDIO_PERMISSIONS", POLITICA).strip().lower() in ("livre", "free", "off") else POLITICA


def _bash(cmds: list[str]) -> list[str]:
    out: list[str] = []
    for c in cmds:
        out += [f"Bash({c})", f"Bash({c} *)"]
    return out


def flags_cli(agente_modo: str = "executar", extras: list[str] | None = None, prompts_none: bool = True) -> list[str]:
    """Argumentos de permissão para o `claude -p`. Cada regra vai como um argumento separado."""
    if modo() == LIVRE:
        return ["--dangerously-skip-permissions"]
    leitura_apenas = (agente_modo or "").lower() in ("planejar", "plan", "orientar")
    permitidos = list(FERRAMENTAS_LEITURA) + _bash(BASH_LEITURA if leitura_apenas else BASH_SEGUROS)
    permitidos += [e for e in (extras or []) if e]
    flags = ["--permission-mode", "plan" if leitura_apenas else "acceptEdits"]
    if prompts_none:
        flags += ["--permission-prompts", "none"]
    return flags + ["--allowedTools", *permitidos, "--disallowedTools", *BLOQUEADOS_CLI]


# ------------------------------------------------------- tradução dos pedidos negados

def bloqueio(comando: str) -> str | None:
    """Motivo pelo qual o comando é sempre bloqueado, ou None."""
    for rx, motivo in _BLOQUEIOS:
        if re.search(rx, comando or "", re.IGNORECASE):
            return motivo
    return None


_TITULOS = [
    (r"^git\s+push\b", "Enviar as alterações ao GitHub", "O agente quer publicar o trabalho no GitHub."),
    (r"^git\s+commit\b", "Salvar um ponto no histórico (commit)", "O agente quer registrar as alterações no Git."),
    (r"^git\s+(merge|rebase|pull|fetch|checkout|switch|stash|cherry-pick|reset|branch)\b", "Mudar de ramo ou juntar ramos no Git", "O agente quer mexer nos ramos do projeto."),
    (r"^(sudo\s+)?systemctl\b", "Mexer em um serviço do servidor", "O agente quer iniciar, parar ou reiniciar um serviço."),
    (r"^docker\b", "Mexer em contêineres (Docker)", "O agente quer iniciar, parar ou alterar contêineres."),
    (r"^(pip3?|npm|yarn|pnpm|apt|apt-get|brew)\s+(install|add|i|remove|uninstall|update|upgrade)\b", "Instalar ou remover pacotes", "O agente quer mudar as bibliotecas instaladas."),
    (r"^(curl|wget|http|ping|ssh|scp|rsync|nc)\b", "Acessar a internet ou outra máquina", "O agente quer se comunicar com fora do servidor."),
    (r"^rm\b", "Apagar arquivos", "O agente quer apagar arquivos."),
    (r"^(mv|cp)\b", "Mover ou copiar arquivos", "O agente quer mover ou copiar arquivos."),
    (r"^(chmod|chown)\b", "Mudar permissões de arquivos", "O agente quer mudar quem pode usar os arquivos."),
    (r"^(kill|pkill|killall)\b", "Encerrar um processo", "O agente quer parar um programa em execução."),
    (r"^(python3?|node|bash|sh)\b", "Rodar um programa ou script", "O agente quer executar um programa."),
]


def _dominio(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def classificar(ferramenta: str, entrada: dict[str, Any] | None, cwd: str = "") -> dict[str, Any]:
    """Transforma um pedido negado em um cartão: título, porquê, detalhe e se pode ser aprovado."""
    entrada = entrada or {}
    nome = (ferramenta or "").strip()
    base = {"tool": nome, "title": "Usar uma ferramenta não prevista", "why": "O agente tentou algo que a política não libera.",
            "detail": "", "can_approve": False, "pattern": ""}

    if nome == "Bash":
        cmd = str(entrada.get("command") or "").strip()
        detalhe = redact(cmd)[:MAX_COMANDO]
        base.update(detail=detalhe, title="Rodar um comando", why="O agente quer rodar um comando que não está na lista livre.")
        motivo = bloqueio(cmd)
        if motivo:
            base.update(title=f"Bloqueado: {motivo}", why="Isto é sempre bloqueado por segurança; não há botão de aprovar.")
            return base
        for rx, titulo, porque in _TITULOS:
            if re.search(rx, cmd, re.IGNORECASE):
                base.update(title=titulo, why=porque)
                break
        if not cmd:
            base.update(title="Comando vazio")
            return base
        if _COMPOSTO.search(cmd):
            base.update(why="Comando com vários passos juntos (ou redirecionamento). Peça ao agente um passo de cada vez.")
            return base
        if _CURINGA.search(cmd) or len(cmd) > MAX_COMANDO:
            base.update(why="Comando com curinga ou longo demais para aprovar com segurança. Peça um comando mais específico.")
            return base
        base.update(can_approve=True, pattern=f"Bash({cmd})")
        return base

    if nome == "WebFetch":
        host = _dominio(str(entrada.get("url") or ""))
        base.update(title=f"Abrir uma página da internet{(': ' + host) if host else ''}", why="O agente quer ler uma página da internet.",
                    detail=redact(str(entrada.get("url") or ""))[:MAX_COMANDO])
        if host:
            base.update(can_approve=True, pattern=f"WebFetch(domain:{host})")
        return base

    if nome == "WebSearch":
        base.update(title="Pesquisar na internet", why="O agente quer pesquisar na internet.",
                    detail=redact(str(entrada.get("query") or ""))[:MAX_COMANDO], can_approve=True, pattern="WebSearch")
        return base

    if nome in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        caminho = str(entrada.get("file_path") or entrada.get("notebook_path") or "")
        base.update(title="Editar um arquivo fora da pasta do projeto", detail=redact(caminho)[:MAX_COMANDO],
                    why="Edições dentro do projeto são livres; esta é fora dele ou em arquivo protegido, então não há botão de aprovar.")
        return base

    base.update(detail=redact(str(entrada)[:MAX_COMANDO]))
    return base


def prompt_de_continuacao(decisao: dict[str, Any]) -> str:
    """Mensagem enviada ao agente quando o pastor aprova: libera SÓ aquele comando, uma vez."""
    return (
        f"O pastor aprovou, uma única vez: {decisao.get('title', 'a ação pedida')}.\n"
        f"Execute exatamente isto e mais nada: {decisao.get('detail', '')}\n"
        "Depois relate o resultado real em português e continue a tarefa anterior de onde parou."
    )
