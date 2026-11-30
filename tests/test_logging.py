import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import logging_setup


class TestLogging(unittest.TestCase):
    def test_segredos_sao_ocultados(self):
        txt = "falhou token=abc123456789 e Bearer ABCDEFGH12345678 e sk-abcdefghijklmnop e pin: 493817"
        out = logging_setup.redact(txt)
        for segredo in ("abc123456789", "ABCDEFGH12345678", "sk-abcdefghijklmnop", "493817"):
            self.assertNotIn(segredo, out)
        self.assertIn("[OCULTO]", out)

    def test_logger_filho_de_studio(self):
        lg = logging_setup.get_logger("app.exemplo")
        self.assertEqual(lg.name, "studio.exemplo")

    def test_log_vai_para_arquivo_sem_segredo(self):
        with tempfile.TemporaryDirectory() as d:
            from logging.handlers import RotatingFileHandler

            fh = RotatingFileHandler(Path(d) / "t.log", encoding="utf-8")
            fh.setFormatter(logging_setup._RedactingFormatter("%(levelname)s %(message)s"))
            lg = logging.getLogger("studio.teste_arquivo")
            lg.setLevel(logging.INFO)
            lg.addHandler(fh)
            lg.warning("senha password=segredo123")
            fh.flush()
            conteudo = (Path(d) / "t.log").read_text(encoding="utf-8")
            lg.removeHandler(fh)
            fh.close()
            self.assertIn("WARNING", conteudo)
            self.assertNotIn("segredo123", conteudo)


if __name__ == "__main__":
    unittest.main()
