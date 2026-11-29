import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import ceo_brain, qa_seal


def _mk_db(path: Path, status="done", error=None, job="j1", project="Proj"):
    with sqlite3.connect(str(path)) as c:
        c.execute("CREATE TABLE chat_jobs (job_id TEXT PRIMARY KEY, user_id TEXT, project TEXT, message TEXT, status TEXT,"
                  " step_label TEXT, result_json TEXT, error TEXT, created_at REAL, updated_at REAL)")
        c.execute("INSERT INTO chat_jobs VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (job, "u", project, "m", status, "Concluído", None, error, 1.0, 2.0))


class QaSealTests(unittest.TestCase):
    def test_done_without_seal_is_not_ok(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / "jobs.db"
            _mk_db(db)
            qa = ceo_brain.collect_observability_and_qa(jobs_db_path=db)["qa_by_project"]
            self.assertEqual(qa["Proj"], "QA_PENDENTE_OU_ERRO")

    def test_seal_states_flow_to_ceo(self):
        for seal, expected in (("QA_OK", "QA_OK"), ("QA_ALERTA", "QA_ALERTA")):
            with tempfile.TemporaryDirectory() as t:
                db = Path(t) / "jobs.db"
                _mk_db(db)
                qa_seal.record_seal("j1", "Proj", seal, "x", db)
                self.assertEqual(ceo_brain.collect_observability_and_qa(jobs_db_path=db)["qa_by_project"]["Proj"], expected)

    def test_restart_interrupted_job_revalidated(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / "jobs.db"
            _mk_db(db, status="error", error="Serviço reiniciado durante a tarefa.")
            self.assertEqual(ceo_brain.collect_observability_and_qa(jobs_db_path=db)["qa_by_project"]["Proj"], "QA_PENDENTE_OU_ERRO")
            qa_seal.record_seal("j1", "Proj", "QA_OK", "ok", db)
            self.assertEqual(ceo_brain.collect_observability_and_qa(jobs_db_path=db)["qa_by_project"]["Proj"], "QA_OK")

    def test_real_qa_pass_fail_and_missing_tests(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            p = root / "demo"
            (p / "tests").mkdir(parents=True)
            self.assertEqual(qa_seal.run_real_qa(p)[0], "QA_PENDENTE_OU_ERRO")  # sem testes
            (p / "tests" / "test_a.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n")
            self.assertEqual(qa_seal.run_real_qa(p)[0], "QA_OK")
            (p / "tests" / "test_a.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(False)\n")
            self.assertEqual(qa_seal.run_real_qa(p)[0], "QA_ALERTA")
            self.assertEqual(qa_seal.resolve_project_dir("Demo", root), p)
            self.assertEqual(qa_seal.run_real_qa(None)[0], "QA_PENDENTE_OU_ERRO")

    def test_guard_adds_em_validacao(self):
        out = ceo_brain.qa_guard_reply("Tudo pronto no Pixcard.", {"pixcard": "QA_ALERTA"})
        self.assertIn("Em validação", out)
        self.assertEqual(ceo_brain.qa_guard_reply("Tudo pronto.", {"x": "QA_OK"}), "Tudo pronto.")


if __name__ == "__main__":
    unittest.main()
