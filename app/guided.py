"""Botões guiados: opções clicáveis de próximos passos que acompanham cada resposta.

O agente termina a resposta com um bloco:

    ---OPCOES---
    - Rodar os testes de novo
    - Mostrar o que mudou

`extract_options` tira esse bloco do texto (a tela não deve mostrá-lo) e devolve as opções já
limpas. Se o agente não mandar nenhuma, `default_options` oferece opções coerentes com o tipo
de pedido. Módulo sem dependências (fácil de testar).
"""

from __future__ import annotations

import re

from app.logging_setup import redact
from app.texto_limpo import sem_emoji

MAX_OPTIONS = 4
MAX_LEN = 70
MARK = "---OPCOES---"

# Instrução enviada ao agente (entra no pedido do pipeline e no estilo da sessão contínua)
DIRETIVA = (
    "OPÇÕES CLICÁVEIS (obrigatório): no FINAL da resposta, antes de ---VOZ--- se houver, escreva uma linha "
    f"`{MARK}` e logo abaixo de 2 a 4 linhas começando com `- `. Cada linha é uma ação curta (até 7 palavras, "
    "verbo no imperativo, português simples) que o pastor pode tocar para seguir. As opções devem ser coerentes "
    "com o que acabou de acontecer, diferentes entre si e nunca repetir o PRÓXIMO PASSO. "
    "Ação com efeito fora do projeto (enviar ao GitHub, publicar, apagar) só pode aparecer como pergunta, "
    "por exemplo 'Enviar ao GitHub?'."
)

_BLOCK = re.compile(rf"(?:^|\n)[ \t]*{re.escape(MARK)}[ \t]*\n?((?:[ \t]*(?:[-•*]|\d+[.)])[ \t]+[^\n]*\n?)+)", re.IGNORECASE)
_MD = re.compile(r"[*_`#>]+")


def clean_option(raw: str) -> str:
    """Limpa uma linha de opção: sem marcadores, sem markdown, sem segredos e com tamanho limitado."""
    t = re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", raw or "").strip()   # só o marcador (não come "3 passos")
    t = _MD.sub("", t).strip(" :.;")
    t = sem_emoji(redact(re.sub(r"\s+", " ", t))).strip()
    if len(t) > MAX_LEN:
        t = t[: MAX_LEN - 1].rstrip() + "…"
    return t


def extract_options(reply: str) -> tuple[str, list[str]]:
    """Devolve (texto sem o bloco de opções, opções limpas e sem repetição)."""
    text = reply or ""
    opts: list[str] = []
    for m in list(_BLOCK.finditer(text)):
        for line in m.group(1).splitlines():
            o = clean_option(line)
            if len(o) >= 3 and o.lower() not in {x.lower() for x in opts}:
                opts.append(o)
    text = _BLOCK.sub("\n", text)
    # sobra de marcador sem lista (agente escreveu só a linha)
    text = re.sub(rf"\n?[ \t]*{re.escape(MARK)}[ \t]*", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, opts[:MAX_OPTIONS]


_BUILD = {"construir", "construir_complexo", "alteracao_simples", "configuracao", "bug", "auditoria"}


def default_options(intent: str = "", errored: bool = False, mode: str = "") -> list[str]:
    """Opções de reserva, coerentes com o tipo de pedido, quando o agente não sugeriu nenhuma."""
    i = (intent or "").strip().lower()
    m = (mode or "").strip().lower()
    if errored:
        return ["Tentar de novo", "Explicar o que deu errado"]
    if i in ("conversa", "retomada", "imagem"):
        return []
    if m in ("planejar", "plan") or i == "planejamento":
        return ["Executar este plano", "Ajustar o plano", "Explicar de forma mais simples"]
    if i in _BUILD or m in ("executar", "work", "construir"):
        return ["Mostrar o que mudou", "Rodar os testes de novo", "Explicar de forma mais simples"]
    if i == "consulta" or m == "orientar":
        return ["Explicar com um exemplo", "Aprofundar este assunto"]
    return []
