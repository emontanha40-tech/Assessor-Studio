import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import approvals, permissions

MIN = 60


def cartao(cmd):
    return permissions.classificar("Bash", {"command": cmd})


class TestArmazenamento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = approvals.ApprovalStore(Path(self.tmp.name) / "a.db")

    def tearDown(self):
        self.tmp.cleanup()

    def criar(self, cmd="git push origin x", user="admin", now=1000.0, projeto="P"):
        r = self.st.create_many(user, projeto, "job1", [cartao(cmd)], "/p", now=now)
        return r[0] if r else None

    def test_cartao_publico_nao_vaza_a_permissao(self):
        a = self.criar()
        self.assertEqual(set(a), {"id", "title", "why", "detail", "project", "can_approve", "status"})
        self.assertTrue(a["can_approve"])

    def test_bloqueado_vira_cartao_sem_botao_e_nao_pode_ser_aprovado(self):
        a = self.st.create_many("admin", "P", "j", [cartao("sudo rm -rf /")], "/p")[0]
        self.assertFalse(a["can_approve"])
        self.assertEqual(a["status"], approvals.BLOQUEADA)
        with self.assertRaises(ValueError):
            self.st.decide(a["id"], "admin", True)
        self.assertEqual(self.st.list_pending("admin"), [])

    def test_pedido_igual_pendente_nao_duplica_o_cartao(self):
        a, b = self.criar(), self.criar(now=1010.0)
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(len(self.st.list_pending("admin", now=1020.0)), 1)

    def test_aprovar_libera_uma_unica_vez(self):
        a = self.criar()
        self.st.decide(a["id"], "admin", True, now=1001.0)
        self.assertEqual(self.st.consume(a["id"], "admin", now=1002.0), "Bash(git push origin x)")
        self.assertIsNone(self.st.consume(a["id"], "admin", now=1003.0))     # já usada: não vale de novo

    def test_sem_aprovar_nao_ha_liberacao(self):
        a = self.criar()
        self.assertIsNone(self.st.consume(a["id"], "admin", now=1001.0))     # ainda pendente
        self.st.decide(a["id"], "admin", False, now=1001.0)
        self.assertIsNone(self.st.consume(a["id"], "admin", now=1002.0))     # recusada

    def test_so_o_dono_decide_e_usa(self):
        a = self.criar(user="admin")
        with self.assertRaises(KeyError):
            self.st.decide(a["id"], "esposa", True, now=1001.0)
        self.st.decide(a["id"], "admin", True, now=1001.0)
        self.assertIsNone(self.st.consume(a["id"], "esposa", now=1002.0))
        self.assertEqual(self.st.list_pending("esposa", now=1002.0), [])

    def test_nao_decide_duas_vezes(self):
        a = self.criar()
        self.st.decide(a["id"], "admin", True, now=1001.0)
        with self.assertRaises(ValueError):
            self.st.decide(a["id"], "admin", False, now=1002.0)

    def test_expira_pendente_e_aprovada_sem_uso(self):
        a = self.criar(now=1000.0)
        with self.assertRaises(ValueError):
            self.st.decide(a["id"], "admin", True, now=1000.0 + approvals.TTL_S + 5)
        b = self.criar(cmd="git commit -m x", now=5000.0)
        self.st.decide(b["id"], "admin", True, now=5001.0)
        self.assertIsNone(self.st.consume(b["id"], "admin", now=5001.0 + approvals.TTL_S + 5))

    def test_limite_de_pendentes(self):
        for i in range(approvals.MAX_PENDENTES + 5):
            self.criar(cmd=f"git push origin ramo{i}")
        self.assertEqual(len(self.st.list_pending("admin", now=1001.0)), approvals.MAX_PENDENTES)

    def test_id_inexistente(self):
        with self.assertRaises(KeyError):
            self.st.decide("nao-existe", "admin", True)
        self.assertIsNone(self.st.consume("nao-existe", "admin"))


if __name__ == "__main__":
    unittest.main()
