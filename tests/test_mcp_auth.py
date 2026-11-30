import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import mcp_auth

DAY = 86400


class TestTokens(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "t.db"
        self.store = mcp_auth.TokenStore(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_valido_identifica_dono_e_escopo(self):
        t = self.store.create("admin", "Claude", "read", 30, now=1000)
        self.assertTrue(t["token"].startswith("mcp_"))
        who = self.store.verify(t["token"], now=1500)
        self.assertEqual((who["user_id"], who["scope"]), ("admin", "read"))

    def test_no_banco_so_fica_o_hash(self):
        t = self.store.create("admin", "Claude", "read", 30)
        with sqlite3.connect(self.db) as c:
            dump = " ".join(str(v) for row in c.execute("SELECT * FROM mcp_tokens") for v in row)
        self.assertNotIn(t["token"], dump)

    def test_expirado_revogado_e_invalido(self):
        t = self.store.create("admin", "A", "read", 1, now=1000)
        self.assertIsNone(self.store.verify(t["token"], now=1000 + DAY + 1))
        t2 = self.store.create("admin", "B", "read", 30, now=1000)
        self.assertTrue(self.store.revoke(t2["id"], "admin"))
        self.assertIsNone(self.store.verify(t2["token"], now=1100))
        self.assertFalse(self.store.revoke(t2["id"], "admin"))  # já revogado

    def test_token_falso_ou_malformado(self):
        for ruim in (None, "", "abc", "mcp_" + "x" * 300, "mcp_naoexiste"):
            self.assertIsNone(self.store.verify(ruim))

    def test_so_o_dono_revoga(self):
        t = self.store.create("admin", "A", "read", 30)
        self.assertFalse(self.store.revoke(t["id"], "esposa"))
        self.assertTrue(self.store.revoke(t["id"], "admin"))

    def test_listagem_nao_mostra_segredo_e_filtra_por_dono(self):
        self.store.create("admin", "A", "read")
        self.store.create("esposa", "B", "read")
        itens = self.store.list("admin")
        self.assertEqual(len(itens), 1)
        self.assertNotIn("token", itens[0])
        self.assertNotIn("token_hash", itens[0])

    def test_validade_e_escopo_limitados(self):
        t = self.store.create("admin", "A", "read", 99999, now=0)
        self.assertEqual(t["expires_at"], mcp_auth.MAX_DAYS * DAY)
        with self.assertRaises(ValueError):
            self.store.create("admin", "A", "root")

    def test_escopos_de_ferramentas(self):
        self.assertTrue(mcp_auth.tool_allowed("read", "service_recent_logs"))
        self.assertFalse(mcp_auth.tool_allowed("read", "qualquer_outra"))
        for leitura in ("git_status", "systemd_status", "memoria_buscar", "finops_relatorio"):
            self.assertTrue(mcp_auth.tool_allowed("read", leitura), leitura)
        self.assertFalse(mcp_auth.tool_allowed("read", "memoria_anotar"))  # grava: só escopo full
        self.assertTrue(mcp_auth.tool_allowed("full", "memoria_anotar"))
        self.assertTrue(mcp_auth.tool_allowed("full", "qualquer_outra"))
        self.assertFalse(mcp_auth.tool_allowed("nada", "service_recent_logs"))


if __name__ == "__main__":
    unittest.main()
