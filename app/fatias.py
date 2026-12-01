"""Ligações do Programador Sênior: refinador (fatiar), seletor por fatia e QA entre fatias.

NÃO reimplementa a lógica: chama o Arquiteto, o Seletor e o Guardião da biblioteca
Assessor-Programacao (recebidos como parâmetro, o que também facilita os testes). O que existe aqui:

1. Refinador:
   - `fatiar_offline`: pedido GRANDE sem numeração e sem chave da OpenAI vira até 4 etapas (sem gastar IA);
   - `pedido_vago`: pedido curto e sem nada concreto vira PLANO com opções, em vez de sair mexendo em código.
2. Seletor por fatia: `camada_da_fatia` escolhe o ajudante mais barato que dá conta de CADA etapa.
3. QA entre fatias: `qa_da_fatia` confere a etapa antes de seguir para a próxima.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from app.logging_setup import get_logger

_log = get_logger(__name__)

MIN_CHARS_FATIAR = 900
MAX_BLOCOS = 4

_ACAO = (
    "criar", "crie", "construir", "construa", "monte", "montar", "implement", "adicion", "corrij", "corrig",
    "integr", "refator", "migr", "gere", "gerar", "ajust", "configur", "instal", "remov", "atualiz", "troque", "mude",
)
_CONSTRUCAO = {"construir", "construir_complexo", "alteracao_simples", "configuracao", "bug"}
_ROTULOS = {"local": "IA local (grátis)", "flash": "rápido", "neon": "equilibrado", "claude": "forte"}


def rotulo_ajudante(tier: str | None) -> str:
    """Nome do ajudante em português simples (aparece no acompanhamento)."""
    return _ROTULOS.get((tier or "").lower(), "padrão")


# ---------------------------------------------------------------- refinador

def titulo_curto(texto: str, limite: int = 45) -> str:
    t = re.sub(r"\s+", " ", re.sub(r"^[\s\-•*\d.)#]+", "", texto or "")).strip()
    t = re.split(r"(?<=[.!?:;])\s", t, maxsplit=1)[0].strip(" .:;")
    return (t[: limite - 1].rstrip() + "…") if len(t) > limite else (t or "Etapa")


def fatiar_offline(texto: str, max_blocos: int = MAX_BLOCOS, minimo: int = MIN_CHARS_FATIAR) -> list[dict[str, Any]]:
    """Pedido grande, sem numeração: agrupa parágrafos em até `max_blocos` etapas (sem gastar IA).

    Só fatia se houver pelo menos 2 parágrafos com ação de construir/alterar; caso contrário devolve [].
    """
    raw = (texto or "").strip()
    if len(raw) < minimo:
        return []
    paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    if len(paras) < 2:
        paras = [p.strip() for p in re.split(r"(?<=[.!?])\s+", raw) if len(p.strip()) > 20]
    com_acao = [p for p in paras if any(v in p.lower() for v in _ACAO)]
    if len(paras) < 2 or len(com_acao) < 2:
        return []
    alvo = max(len(raw) // max_blocos, 250)
    grupos: list[str] = []
    atual = ""
    for p in paras:
        if atual and len(atual) + len(p) > alvo and len(grupos) < max_blocos - 1:
            grupos.append(atual)
            atual = p
        else:
            atual = f"{atual}\n\n{p}".strip()
    if atual:
        grupos.append(atual)
    if len(grupos) < 2:
        return []
    total = len(grupos)
    blocos = []
    for i, g in enumerate(grupos):
        titulo = titulo_curto(g)
        blocos.append({
            "index": i + 1, "total": total, "title": titulo,
            "prompt": (
                f"[EXECUÇÃO EM FILA — BLOCO {i + 1}/{total}: {titulo}]\n"
                f"Foque EXCLUSIVAMENTE nesta etapa abaixo, preservando tudo que já funciona:\n{g}"
            ),
        })
    return blocos


_VAGAS = re.compile(
    r"\b(melhor\w*|arrum\w*|ajeit\w*|otimiz\w*|revis[ae]\w*|mex[ae]\b|d[aá]\s+uma\s+olhada|"
    r"deix[ae]\s+(?:o\s+|a\s+|isso\s+|tudo\s+)?(?:melhor|bonit\w*|mais|legal|redond\w*|r[aá]pid\w*))",
    re.IGNORECASE,
)
_ANCORAS = re.compile(
    r"(\.\w{1,4}\b|/|`|\"|'|\b(tela|botão|botao|login|api|teste|erro|rota|arquivo|banco|menu|página|pagina|"
    r"cabeçalho|cabecalho|chat|relatório|relatorio|função|funcao|classe|módulo|modulo|serviço|servico|"
    r"cor|ícone|icone|fonte|texto|campo|formulário|formulario|pix|senha|pin|token)\b)",
    re.IGNORECASE,
)


def pedido_vago(texto: str, intencao: str = "", complexidade: int = 0) -> bool:
    """Pedido curto, com verbo genérico ('melhora', 'arruma') e SEM nada concreto: melhor planejar do que mexer."""
    t = (texto or "").strip()
    if not t or t.endswith("?") or len(t.split()) > 14:
        return False
    # O Arquiteto classifica pedidos vagos ("melhora o app") como "conversa": por isso "conversa" NÃO é excluída.
    if (intencao or "").lower() in ("consulta", "planejamento", "retomada", "imagem"):
        return False
    if not _VAGAS.search(t):
        return False
    return not _ANCORAS.search(t)


DIRETIVA_VAGO = (
    "\n[PEDIDO POUCO CLARO — NÃO ALTERE NADA AINDA]\n"
    "O pedido não diz exatamente o quê. Em vez de adivinhar: (1) diga em 1 frase como você entendeu; "
    "(2) proponha de 2 a 3 interpretações concretas, a mais segura marcada como recomendada; (3) pergunte qual seguir. "
    "As opções clicáveis no final devem ser essas interpretações.\n"
)


# ------------------------------------------------------ seletor por fatia

def camada_da_fatia(prompt: str, camada_pedido: str, risco: str, intencao: str, *,
                    classify: Callable[[str], Any], escolher: Callable[..., Any]) -> dict[str, Any]:
    """Escolhe o ajudante de UMA fatia usando o Arquiteto (complexidade) e o Seletor (custo, orçamento, saúde)."""
    rota = classify(prompt)
    tier = getattr(rota, "tier", None) or camada_pedido
    complexidade = max(2 if intencao in _CONSTRUCAO else 1, int(getattr(rota, "complexity", 2) or 2))
    if intencao in _CONSTRUCAO and tier in (None, "local"):
        tier = "neon"           # construção nunca roda no modelo local grátis
    sel = escolher(tier, complexidade, risco=risco, intent=intencao)
    camada = getattr(sel, "tier", None) or camada_pedido
    if intencao in _CONSTRUCAO and camada == "local":
        camada = "neon"
    return {
        "tier": camada,
        "estimativa": int(getattr(sel, "estimativa", 0) or 0),
        "motivo": str(getattr(sel, "motivo", "") or ""),
        "decisao": str(getattr(sel, "decisao", "") or ""),
        "complexidade": complexidade,
        "bloqueado": getattr(sel, "decisao", "") == "bloqueado",
    }


# ----------------------------------------------------------- QA entre fatias

def qa_da_fatia(cwd: Any, validar: Callable[[Any], dict], rodar_testes: Callable[[Any], tuple[str, str]] | None = None) -> dict[str, Any]:
    """Confere a etapa antes de seguir: sintaxe dos arquivos alterados e, se pedido, os testes do projeto.

    Só reprova quando há erro de verdade: projeto sem testes ou erro da própria ferramenta de QA não barram a fila.
    """
    erros: list[str] = []
    verificados = 0
    try:
        res = validar(cwd) or {}
        verificados = int(res.get("checked", 0) or 0)
        if not res.get("ok", True):
            erros += [str(e) for e in (res.get("errors") or [])]
    except Exception:
        _log.warning("QA da fatia: a conferência de sintaxe falhou; seguindo sem ela.", exc_info=True)
    testes = ""
    if not erros and rodar_testes is not None:
        try:
            status, detalhe = rodar_testes(cwd)
            testes = status
            if status == "QA_ALERTA":
                erros.append(f"testes falharam: {detalhe}")
        except Exception:
            _log.warning("QA da fatia: não foi possível rodar os testes; seguindo.", exc_info=True)
    return {"ok": not erros, "verificados": verificados, "erros": erros[:3], "testes": testes}
