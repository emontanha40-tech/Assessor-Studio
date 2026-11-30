"""Fila Automática de Blocos (Plan-and-Execute Queue) para o Assessor Studio.

Detecta mega-prompts multi-etapas (ex.: áudios longos ou prompts estruturados
com 1., 2., 3.) e divide automaticamente em blocos focados de execução segura,
evitando timeouts de 150-300s e desperdício de cota.
"""
from __future__ import annotations

from app.logging_setup import get_logger
_log = get_logger(__name__)

import json
import os
import re
from typing import Any


def split_into_blocks(texto: str, max_blocks: int = 6) -> list[dict[str, Any]]:
    """Retorna lista de blocos se o prompt for longo e multi-etapa; desdobra sub-itens a)/b)/c) se um bloco for grande."""
    raw = (texto or "").strip()
    if len(raw) < 650:
        return []

    # Detecta seções numeradas no início de linha ou após espaço: "1. Título", "2. Título", "3. Título"
    pattern = re.compile(r"(?:^|\n|\s{2,})([1-6])[\.\)]\s+([^\n]{6,90})")
    matches = list(pattern.finditer(raw))
    ordered: list[re.Match[str]] = []
    expected = 1
    for m in matches:
        num = int(m.group(1))
        if num == expected:
            ordered.append(m)
            expected += 1
            if len(ordered) >= max_blocks:
                break

    if len(ordered) < 2:
        return []

    preamble = raw[: ordered[0].start()].strip()
    raw_chunks: list[tuple[str, str]] = []
    sub_pat = re.compile(r"(?:^|\n|\s{2,})([a-d])\)\s+([^\n]{6,80})")
    for i, m in enumerate(ordered):
        start = m.start()
        end = ordered[i + 1].start() if i + 1 < len(ordered) else len(raw)
        chunk = raw[start:end].strip()
        title = re.sub(r"[:\-\*]+$", "", m.group(2).strip())[:54]
        # Se um único bloco for muito grande (>650 chars) e tiver sub-itens a), b), c), desdobra para nunca estourar 300s
        subs = list(sub_pat.finditer(chunk)) if len(chunk) > 650 else []
        if len(subs) >= 2 and len(raw_chunks) + len(subs) <= max_blocks:
            sub_pre = chunk[: subs[0].start()].strip()
            for si, sm in enumerate(subs):
                s_end = subs[si + 1].start() if si + 1 < len(subs) else len(chunk)
                s_title = f"{title[:26]} · {re.sub(r'[:\\-\\*]+$', '', sm.group(2).strip())[:24]}"
                raw_chunks.append((s_title, f"{sub_pre}\n{chunk[sm.start():s_end].strip()}".strip()))
        else:
            raw_chunks.append((title, chunk))

    blocks: list[dict[str, Any]] = []
    total = len(raw_chunks)
    for idx, (title, chunk) in enumerate(raw_chunks):
        block_prompt = (
            f"{preamble}\n\n[EXECUÇÃO EM FILA — BLOCO {idx + 1}/{total}: {title}]\n"
            f"Foque EXCLUSIVAMENTE nesta etapa abaixo com máxima qualidade, preservando tudo que já funciona:\n{chunk}"
        ).strip()
        blocks.append({
            "index": idx + 1,
            "total": total,
            "title": title,
            "prompt": block_prompt,
        })
    return blocks


def split_freeform_with_architect(texto: str, max_blocks: int = 4) -> list[dict[str, Any]]:
    """Para áudios longos ou ideias abertas (sem numeração), usa o Arquiteto rápido (gpt-4o-mini) para fatiar em blocos."""
    raw = (texto or "").strip()
    if len(raw) < 450:
        return []
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return []
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key, timeout=15)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0.2,
            max_tokens=700,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Você é o Arquiteto de Software da Connect. Receba um áudio/texto livre do usuário "
                        "e decida se ele contém 2 a 4 entregas técnicas distintas. "
                        "Se for apenas 1 tarefa simples, retorne {\"blocks\": []}. "
                        "Se forem múltiplas entregas, retorne {\"blocks\": [{\"title\": \"Título curto (<=45 chars)\", \"prompt\": \"Instrução técnica clara e refinada para o engenheiro\"}]}"
                    ),
                },
                {"role": "user", "content": raw[:4000]},
            ],
        )
        data = json.loads((resp.choices[0].message.content or "{}").strip())
        items = data.get("blocks") if isinstance(data, dict) else []
        if not isinstance(items, list) or len(items) < 2:
            return []
        items = items[:max_blocks]
        total = len(items)
        out: list[dict[str, Any]] = []
        for i, it in enumerate(items):
            title = str(it.get("title") or f"Etapa {i + 1}").strip()[:54]
            b_prompt = str(it.get("prompt") or "").strip()
            if not b_prompt:
                continue
            out.append({
                "index": i + 1,
                "total": total,
                "title": title,
                "prompt": f"[EXECUÇÃO EM FILA — BLOCO {i + 1}/{total}: {title}]\n{b_prompt}",
            })
        return out if len(out) >= 2 else []
    except Exception as _exc:
        _log.warning("Falha tratada em split_freeform_with_architect: %r", _exc)
        _log.debug("Detalhe da falha em split_freeform_with_architect", exc_info=True)
        return []
