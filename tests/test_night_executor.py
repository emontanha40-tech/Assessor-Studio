import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import main as studio
from app import night_factory as nf


class TestExecutorNoturno(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / "meuprojeto").mkdir()
        self._q = nf.QUEUE_FILE
        nf.QUEUE_FILE = base / "q.json"
        self._ws = studio.USERS["admin"]["workspace"]
        studio.USERS["admin"]["workspace"] = base

    def tearDown(self):
        nf.QUEUE_FILE = self._q
        studio.USERS["admin"]["workspace"] = self._ws
        studio.CHAT_JOBS.pop("job-n1", None)
        self.tmp.cleanup()

    def _tick(self):
        asyncio.run(studio._night_factory_tick())

    def test_fora_da_janela_nao_executa(self):
        nf.enqueue_night_mission("meuprojeto", "T", "faça algo")
        with patch.object(nf, "in_window", return_value=False):
            self._tick()
        self.assertEqual(len(nf.items_with_status("na_fila")), 1)

    def test_ciclo_completo_na_janela(self):
        nf.enqueue_night_mission("meuprojeto", "T", "faça algo")
        with patch.object(nf, "in_window", return_value=True), \
             patch.object(studio, "_auto_detect_project", return_value="meuprojeto"), \
             patch.object(studio, "_start_async_chat_job", return_value=("job-n1", "~1 min", 60)) as start:
            studio.CHAT_JOBS["job-n1"] = {"status": "running"}
            self._tick()
            start.assert_called_once()
            self.assertEqual(nf.items_with_status("executando")[0]["job_id"], "job-n1")
            self._tick()  # job ainda vivo: não inicia outro
            start.assert_called_once()
            studio.CHAT_JOBS["job-n1"] = {"status": "done"}
            with patch("app.qa_seal.get_seal", return_value={"status": "QA_OK"}):
                self._tick()
        feito = nf.items_with_status("feito")
        self.assertEqual(len(feito), 1)
        self.assertEqual(feito[0]["qa"], "QA_OK")

    def test_projeto_inexistente_vira_erro(self):
        nf.enqueue_night_mission("nao-existe", "T", "faça algo")
        with patch.object(nf, "in_window", return_value=True), patch.object(studio, "_auto_detect_project", return_value="nao-existe"):
            self._tick()
        self.assertEqual(len(nf.items_with_status("erro")), 1)


if __name__ == "__main__":
    unittest.main()
