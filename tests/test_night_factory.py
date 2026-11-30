import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import night_factory as nf


class TestNightFactory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig = nf.QUEUE_FILE
        nf.QUEUE_FILE = Path(self.tmp.name) / "q.json"

    def tearDown(self):
        nf.QUEUE_FILE = self._orig
        self.tmp.cleanup()

    def test_janela_atravessa_meia_noite(self):
        self.assertTrue(nf.in_window(23, 22, 6))
        self.assertTrue(nf.in_window(3, 22, 6))
        self.assertFalse(nf.in_window(12, 22, 6))
        self.assertTrue(nf.in_window(10, 9, 17))
        self.assertFalse(nf.in_window(17, 9, 17))

    def test_claim_um_por_vez_em_ordem(self):
        nf.enqueue_night_mission("p", "A", "faça A")
        nf.enqueue_night_mission("p", "B", "faça B")
        a = nf.claim_next()
        self.assertEqual(a["title"], "A")
        self.assertEqual(a["attempts"], 1)
        b = nf.claim_next()
        self.assertEqual(b["title"], "B")
        self.assertIsNone(nf.claim_next())

    def test_reinicio_devolve_para_fila_ate_2_tentativas(self):
        nf.enqueue_night_mission("p", "A", "faça A")
        it = nf.claim_next()
        nf.update_item(it["id"], job_id="j1")
        self.assertEqual(nf.recover_interrupted(lambda j: False), 1)
        self.assertEqual(nf.items_with_status("na_fila")[0]["title"], "A")
        nf.claim_next()  # 2ª tentativa
        nf.recover_interrupted(lambda j: False)
        self.assertEqual(nf.items_with_status("erro")[0]["title"], "A")

    def test_job_vivo_nao_e_reiniciado(self):
        nf.enqueue_night_mission("p", "A", "faça A")
        it = nf.claim_next()
        nf.update_item(it["id"], job_id="j1")
        self.assertEqual(nf.recover_interrupted(lambda j: True), 0)
        self.assertEqual(len(nf.items_with_status("executando")), 1)

    def test_desligada_por_padrao(self):
        import os
        os.environ.pop("STUDIO_NIGHT_FACTORY", None)
        self.assertFalse(nf.enabled())


if __name__ == "__main__":
    unittest.main()
