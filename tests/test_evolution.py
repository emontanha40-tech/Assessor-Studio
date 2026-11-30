import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import evolution

DAY = 86400
T0 = 1_800_000_000.0


def _db(path: Path, jobs=(), seals=()):
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE chat_jobs (job_id TEXT PRIMARY KEY, user_id TEXT, project TEXT, message TEXT, status TEXT, step_label TEXT, result_json TEXT, error TEXT, created_at REAL, updated_at REAL)")
        c.execute("CREATE TABLE qa_seals (job_id TEXT PRIMARY KEY, project TEXT, status TEXT, detail TEXT, created_at REAL)")
        for i, (status, error, ts) in enumerate(jobs):
            c.execute("INSERT INTO chat_jobs VALUES (?,?,?,?,?,?,?,?,?,?)", (f"j{i}", "admin", "P", "m", status, "", None, error, ts, ts))
        for i, (proj, st, ts) in enumerate(seals):
            c.execute("INSERT INTO qa_seals VALUES (?,?,?,?,?)", (f"s{i}", proj, st, "", ts))


def _agents(d: Path):
    reg = [
        {"id": "assessor-senior", "name": "Assessor Sênior", "skills": [], "level_score": 80, "level": "Pleno"},
        {"id": "publicador", "name": "Publicador", "skills": [], "level_score": 80, "level": "Pleno"},
        {"id": "seletor-ia", "name": "AI Selector", "skills": [], "level_score": 80, "level": "Pleno"},
        {"id": "guardiao-qa", "name": "Guardião QA", "skills": [], "level_score": 90, "level": "Sênior"},
        {"id": "mentalista", "name": "Mentalista", "skills": [], "level_score": 90, "level": "Sênior"},
    ]
    (d / "registry.json").write_text(json.dumps(reg), encoding="utf-8")


class TestEvolucaoReal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        _agents(self.d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sem_fatos_nao_gera_proposta(self):
        db = self.d / "j.db"
        _db(db, jobs=[("done", None, T0 - DAY)] * 3)
        res = evolution.run_retrospective(db, self.d, now=T0)
        self.assertEqual(res["created"], [])

    def test_proposta_nasce_de_fato_com_evidencia(self):
        db = self.d / "j.db"
        _db(db, seals=[("Agiliza", "QA_ALERTA", T0 - DAY)])
        res = evolution.run_retrospective(db, self.d, now=T0)
        self.assertEqual(len(res["created"]), 1)
        p = res["created"][0]
        self.assertEqual((p["from_id"], p["target_id"]), ("guardiao-qa", "assessor-senior"))
        self.assertIn("Agiliza", p["evidence"][0])

    def test_nao_repete_proposta(self):
        db = self.d / "j.db"
        _db(db, seals=[("Agiliza", "QA_ALERTA", T0 - DAY)])
        evolution.run_retrospective(db, self.d, now=T0)
        again = evolution.run_retrospective(db, self.d, now=T0 + 10)
        self.assertEqual(again["created"], [])
        self.assertEqual(len(evolution.load_log(self.d)), 1)

    def test_interrupcoes_geram_proposta_para_publicador(self):
        db = self.d / "j.db"
        _db(db, jobs=[("error", "Serviço reiniciado durante a tarefa.", T0 - DAY)] * 3)
        res = evolution.run_retrospective(db, self.d, now=T0)
        self.assertTrue(any(p["target_id"] == "publicador" for p in res["created"]))

    def _aprovar(self, db):
        res = evolution.run_retrospective(db, self.d, now=T0)
        return evolution.approve(res["created"][0]["id"], db, self.d, now=T0)

    def test_aprovar_poe_em_prova_sem_subir_nota(self):
        db = self.d / "j.db"
        _db(db, jobs=[("error", "falha X", T0 - DAY)] * 2 + [("done", None, T0 - DAY)] * 2, seals=[("P", "QA_ALERTA", T0 - DAY)])
        r = self._aprovar(db)
        self.assertEqual(r["proposal"]["status"], evolution.STATUS_TRIAL)
        self.assertEqual(r["agent"]["level_score"], 80)  # ainda não subiu
        self.assertTrue(r["agent"]["skills"])

    def test_prova_positiva_sobe_nota(self):
        db = self.d / "j.db"
        _db(db, seals=[("P", "QA_ALERTA", T0 - DAY)] * 1)
        r = self._aprovar(db)
        # depois da aprovação: 6 selos, todos OK
        with sqlite3.connect(db) as c:
            for i in range(6):
                c.execute("INSERT INTO qa_seals VALUES (?,?,?,?,?)", (f"n{i}", "P", "QA_OK", "", T0 + 100 + i))
        ch = evolution.evaluate_trials(db, self.d, now=T0 + DAY)
        self.assertEqual(ch[0]["status"], evolution.STATUS_PROVEN)
        ag = next(a for a in evolution.load_registry(self.d) if a["id"] == "assessor-senior")
        self.assertEqual(ag["level_score"], 82)

    def test_prova_negativa_retira_habilidade(self):
        db = self.d / "j.db"
        _db(db, seals=[("P", "QA_ALERTA", T0 - DAY)] + [("P", "QA_OK", T0 - DAY)] * 9)
        r = self._aprovar(db)
        skill = r["proposal"]["new_skill"]
        with sqlite3.connect(db) as c:
            for i in range(6):
                c.execute("INSERT INTO qa_seals VALUES (?,?,?,?,?)", (f"n{i}", "P", "QA_ALERTA", "", T0 + 100 + i))
        ch = evolution.evaluate_trials(db, self.d, now=T0 + DAY)
        self.assertEqual(ch[0]["status"], evolution.STATUS_REVERTED)
        ag = next(a for a in evolution.load_registry(self.d) if a["id"] == "assessor-senior")
        self.assertNotIn(skill, ag["skills"])
        self.assertEqual(ag["level_score"], 80)

    def test_poucos_dados_continua_em_prova(self):
        db = self.d / "j.db"
        _db(db, seals=[("P", "QA_ALERTA", T0 - DAY)])
        self._aprovar(db)
        self.assertEqual(evolution.evaluate_trials(db, self.d, now=T0 + DAY), [])

    def test_licoes_chegam_aos_outros_agentes(self):
        db = self.d / "j.db"
        _db(db, seals=[("P", "QA_ALERTA", T0 - DAY)])
        self.assertEqual(evolution.lessons_digest(self.d), "")
        self._aprovar(db)
        dig = evolution.lessons_digest(self.d)
        self.assertIn("em teste", dig)
        self.assertIn("Guardião QA", dig)

    def test_aprovar_duas_vezes_nao_duplica(self):
        db = self.d / "j.db"
        _db(db, seals=[("P", "QA_ALERTA", T0 - DAY)])
        r = self._aprovar(db)
        again = evolution.approve(r["proposal"]["id"], db, self.d, now=T0 + 5)
        self.assertTrue(again["already"])

    def test_proposta_inexistente(self):
        with self.assertRaises(KeyError):
            evolution.approve("nao-existe", self.d / "j.db", self.d)


if __name__ == "__main__":
    unittest.main()
