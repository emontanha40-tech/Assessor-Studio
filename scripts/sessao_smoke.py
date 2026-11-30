#!/usr/bin/env python3
"""Confere NO SERVIDOR, com o Claude de verdade, a conversa contínua (memória, estilo e progresso).

Uso:  python3 scripts/sessao_smoke.py
Faz 2 chamadas curtas numa pasta temporária (gasta muito pouca cota):
  1) pede para lembrar uma palavra;  2) pergunta qual era a palavra (prova que a memória funciona).
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, os.getenv("ASSESSOR_ROOT", str(ROOT.parent / "Assessor-Programacao")))

from app import cli_session  # noqa: E402


def main() -> int:
    passos: list[str] = []
    with tempfile.TemporaryDirectory() as d:
        store = cli_session.SessionStore(Path(d) / "s.db")
        cwd = Path(d)
        r1 = cli_session.run("Memorize a palavra-código ABACAXI-42. Responda só: anotado.", cwd, "teste", "smoke", 120, passos.append, store)
        print(("✅" if r1.ok else "❌"), "chamada 1:", (r1.text or r1.error_detail)[:100], f"| sessão={r1.session_id[:8]}…")
        r2 = cli_session.run("Qual era a palavra-código? Responda só a palavra.", cwd, "teste", "smoke", 120, passos.append, store)
        print(("✅" if r2.ok else "❌"), "chamada 2:", (r2.text or r2.error_detail)[:100], f"| retomada={r2.resumed}")
        memoria = r2.ok and "ABACAXI" in r2.text.upper()
        print(("✅" if memoria else "❌"), "memória da conversa funcionou")
        print(("✅" if r2.resumed else "❌"), "a sessão foi retomada (--resume)")
        print("ℹ️  passos mostrados ao usuário:", passos or "(nenhum: respostas sem ferramentas)")
        print("ℹ️  custo informado pelo CLI:", r1.cost_usd, "+", r2.cost_usd)
        return 0 if (r1.ok and r2.ok and memoria and r2.resumed) else 1


if __name__ == "__main__":
    sys.exit(main())
