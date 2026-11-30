"""Garante que nenhum `except Exception` engole o erro sem deixar rastro no log."""
import re
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
EXCECOES = {"logging_setup.py"}  # o próprio sistema de log não pode se registrar


class TestSemErrosSilenciosos(unittest.TestCase):
    def test_todo_except_exception_registra_ou_relanca(self):
        problemas = []
        for fp in sorted(APP.glob("*.py")):
            if fp.name in EXCECOES:
                continue
            linhas = fp.read_text(encoding="utf-8").split("\n")
            for i, ln in enumerate(linhas):
                if re.match(r"^\s*except Exception\b.*:\s*$", ln):
                    corpo = "\n".join(linhas[i + 1:i + 8])
                    primeiro_bloco = re.split(r"\n\s*(?:except|finally|else)\b", corpo)[0]
                    if "_log." not in primeiro_bloco and "raise" not in primeiro_bloco:
                        problemas.append(f"{fp.name}:{i + 1}")
        self.assertEqual(problemas, [], "except Exception sem log nem raise: " + ", ".join(problemas))


if __name__ == "__main__":
    unittest.main()
