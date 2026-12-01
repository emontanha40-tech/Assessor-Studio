"""Texto sem emojis: a interface do CEO usa ícones, nunca emojis do teclado.

`sem_emoji` roda em tudo que o servidor manda para a tela (respostas, etapas, progresso). Mantém "✓", "✕", "→" e o resto
do texto como está; só mexe quando houver emoji. O código usa números (e não os próprios emojis) para ficar legível.
"""

from __future__ import annotations

import re

# Faixas de caracteres tratadas como emoji (início, fim)
_FAIXAS = (
    (0x1F000, 0x1FAFF),   # emojis e figuras (rostos, objetos, bandeiras...)
    (0x2600, 0x26FF),     # símbolos diversos
    (0x2702, 0x2712),     # dingbats (tesoura, avião...)
    (0x2714, 0x2714),
    (0x2716, 0x27B0),     # dingbats (X, estrelas, setas grossas, "certo" verde, "errado" vermelho...)
    (0x2B00, 0x2BFF),     # quadrados e setas grandes, estrela
    (0x231A, 0x23FF),     # relógios e controles
    (0x2194, 0x21AA),     # setas decorativas (as simples, como "→", ficam)
    (0x25AA, 0x25FE),
    (0x2934, 0x2935),
    (0x3030, 0x3030),
    (0x303D, 0x303D),
    (0xFE0F, 0xFE0F),     # seletor de emoji
    (0x200D, 0x200D),     # junção (famílias, profissões)
    (0x20E3, 0x20E3),     # "keycap"
)
_CLASSE = "".join(f"{chr(a)}-{chr(b)}" for a, b in _FAIXAS)
_RX = re.compile(f"[{_CLASSE}]+[ \t]?")
_AVISO = re.compile(f"{chr(0x26A0)}{chr(0xFE0F)}?[ \t]*")                        # triângulo de aviso
_TECLA = re.compile(f"([0-9#*]){chr(0xFE0F)}?{chr(0x20E3)}")                      # número de tecla vira só o número


def sem_emoji(texto: str | None) -> str:
    """Tira os emojis. O aviso vira "Atenção:" (para não perder o sentido). Sem emoji, devolve o texto igual."""
    t = texto or ""
    if not _RX.search(t):
        return t
    t = _AVISO.sub("Atenção: ", t)
    t = _TECLA.sub(r"\1", t)
    t = _RX.sub("", t)
    return re.sub(r"[ \t]+$", "", t, flags=re.MULTILINE)
