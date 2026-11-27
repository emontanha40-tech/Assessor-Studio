"""Fila Automática de Blocos (Plan-and-Execute Queue) para o Assessor Studio.

Detecta mega-prompts multi-etapas (ex.: áudios longos ou prompts estruturados
com 1., 2., 3.) e divide automaticamente em blocos focados de execução segura,
evitando timeouts de 150-300s e desperdício de cota.
"""
from __future__ import annotations

import re
from typing import Any


def split_into_blocks(texto: str, max_blocks: int = 4) -> list[dict[str, Any]]:
    """Retorna lista de blocos se o prompt for longo e multi-etapa; caso contrário []."""
    raw = (texto or "").strip()
    if len(raw) < 650:
        return []

    # Detecta seções numeradas no início de linha ou após espaço: "1. Título", "2. Título", "3. Título"
    pattern = re.compile(r"(?:^|\n|\s{2,})([1-6])[\.\)]\s+([^\n]{6,90})")
    matches = list(pattern.finditer(raw))
    # Precisa começar em 1 e ter sequência crescente (pelo menos 2 blocos)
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
    blocks: list[dict[str, Any]] = []
    total = len(ordered)
    for i, m in enumerate(ordered):
        start = m.start()
        end = ordered[i + 1].start() if i + 1 < total else len(raw)
        chunk = raw[start:end].strip()
        title = re.sub(r"[:\-\*]+$", "", m.group(2).strip())[:54]
        block_prompt = (
            f"{preamble}\n\n[EXECUÇÃO EM FILA — BLOCO {i + 1}/{total}: {title}]\n"
            f"Foque EXCLUSIVAMENTE nesta etapa abaixo com máxima qualidade:\n{chunk}"
        ).strip()
        blocks.append({
            "index": i + 1,
            "total": total,
            "title": title,
            "prompt": block_prompt,
        })
    return blocks
