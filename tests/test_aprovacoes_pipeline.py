"""Do pedido negado ao cartão, da aprovação ao uso único (pipeline completo; precisa da biblioteca)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient

from app import approvals, cli_session
from app import main as studio

NEGADAS = [
    {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "git push origin main"}},
    {"tool_name": "Bash", "tool_use_id": "t2", "tool_input": {"command": "sudo rm -rf /"}},
]


class TestCartoesDePermissao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # as rotas já guardaram o objeto: troca só o banco dele (não o objeto), para rota e pipeline usarem o mesmo
        self.db = patch.object(studio.APPROVALS, "db_path", Path(self.tmp.name) / "a.db")
        self.db.start()
        studio.LOGIN_LIMITER = studio.security.LoginLimiter()
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=99, window=900, lock=300)
        self.c = TestClient(studio.app)
        self.c.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})
        self.vistos = []

    def tearDown(self):
        self.db.stop()
        self.tmp.cleanup()

    def llm_negando(self, prompt, cwd, provider="auto", mode="executar", tier=None):
        self.vistos.append({"extra": cli_session.ALLOWED_EXTRA.get(), "mode": mode})
        cli_session.DENIALS.get().extend(NEGADAS)
        return "Tentei enviar, mas não tenho permissão.", "claude-sessao"

    def llm_normal(self, prompt, cwd, provider="auto", mode="executar", tier=None):
        self.vistos.append({"extra": cli_session.ALLOWED_EXTRA.get(), "mode": mode})
        return "Feito.", "claude-sessao"

    def pedir(self, llm, **extra):
        with patch("app.main._run_llm_sync", side_effect=llm):
            return self.c.post("/api/chat", json={"message": "Execute a criação do arquivo utils.py", "project": "", **extra}).json()

    def test_negado_vira_cartoes_e_resposta_avisa(self):
        d = self.pedir(self.llm_negando)
        self.assertEqual(len(d["approvals"]), 2)
        pode, bloqueado = d["approvals"]
        self.assertTrue(pode["can_approve"])
        self.assertEqual(pode["title"], "Enviar as alterações ao GitHub")
        self.assertFalse(bloqueado["can_approve"])
        self.assertIn("Preciso da sua aprovação", d["reply"])
        self.assertNotIn("pattern", pode)                          # a permissão nunca vai para o cliente
        pend = self.c.get("/api/approvals?status=pending").json()["approvals"]
        self.assertEqual([a["id"] for a in pend], [pode["id"]])    # o bloqueado não fica pendente

    def test_sem_negacao_nao_ha_cartao(self):
        d = self.pedir(self.llm_normal)
        self.assertEqual(d["approvals"], [])
        self.assertNotIn("aprovação", d["reply"])

    def test_aprovar_inicia_a_continuacao_com_o_id(self):
        pode = self.pedir(self.llm_negando)["approvals"][0]
        captado = {}

        def falso_inicio(req, user_id, proj, texto):
            captado.update(req=req, user=user_id, texto=texto)
            return "job-x", "~1 min", 60

        with patch.object(studio, "_start_async_chat_job", side_effect=falso_inicio):
            r = self.c.post(f"/api/approvals/{pode['id']}/decide", json={"approve": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["job_id"], "job-x")
        self.assertEqual(captado["req"].approval_id, pode["id"])
        self.assertIn("uma única vez", captado["texto"])
        self.assertIn("git push origin main", captado["texto"])

    def test_liberacao_vale_uma_vez_e_so_depois_de_aprovada(self):
        pode = self.pedir(self.llm_negando)["approvals"][0]
        self.vistos.clear()
        self.pedir(self.llm_normal, approval_id=pode["id"])                    # ainda não aprovada
        self.assertIsNone(self.vistos[-1]["extra"])
        with patch.object(studio, "_start_async_chat_job", return_value=("j", "", 0)):
            self.c.post(f"/api/approvals/{pode['id']}/decide", json={"approve": True})
        self.pedir(self.llm_normal, approval_id=pode["id"])                    # aprovada: libera só o comando exato
        self.assertEqual(self.vistos[-1]["extra"], ["Bash(git push origin main)"])
        self.pedir(self.llm_normal, approval_id=pode["id"])                    # de novo: já foi gasta
        self.assertIsNone(self.vistos[-1]["extra"])

    def test_cliente_nao_consegue_inventar_liberacao(self):
        self.pedir(self.llm_normal, approval_id="inventado")
        self.assertIsNone(self.vistos[-1]["extra"])
        r = self.c.post("/api/chat", json={"message": "x", "project": "", "allowed": ["Bash(rm -rf /)"], "pattern": "Bash(*)"})
        self.assertIn(r.status_code, (200, 422))
        self.assertIsNone(cli_session.ALLOWED_EXTRA.get())

    def test_recusar_nao_libera_nada(self):
        pode = self.pedir(self.llm_negando)["approvals"][0]
        r = self.c.post(f"/api/approvals/{pode['id']}/decide", json={"approve": False})
        self.assertEqual(r.json()["status"], "recusada")
        self.assertNotIn("job_id", r.json())
        self.pedir(self.llm_normal, approval_id=pode["id"])
        self.assertIsNone(self.vistos[-1]["extra"])

    def test_erros_claros(self):
        d = self.pedir(self.llm_negando)
        pode, bloqueado = d["approvals"]
        self.assertEqual(self.c.post("/api/approvals/nao-existe/decide", json={"approve": True}).status_code, 404)
        self.assertEqual(self.c.post(f"/api/approvals/{bloqueado['id']}/decide", json={"approve": True}).status_code, 409)
        with patch.object(studio, "_start_async_chat_job", return_value=("j", "", 0)):
            self.c.post(f"/api/approvals/{pode['id']}/decide", json={"approve": True})
        self.assertEqual(self.c.post(f"/api/approvals/{pode['id']}/decide", json={"approve": False}).status_code, 409)
        self.assertEqual(self.c.get("/api/approvals?status=todas").status_code, 400)

    def test_outro_usuario_nao_ve_nem_decide(self):
        pode = self.pedir(self.llm_negando)["approvals"][0]
        esposa = TestClient(studio.app)
        esposa.post("/api/login", json={"user_id": "esposa", "pin": studio.STUDIO_ENV["PIN_ESPOSA"]})
        self.assertEqual(esposa.get("/api/approvals?status=pending").json()["approvals"], [])
        self.assertEqual(esposa.post(f"/api/approvals/{pode['id']}/decide", json={"approve": True}).status_code, 404)

    def test_exige_login(self):
        self.assertEqual(TestClient(studio.app).get("/api/approvals?status=pending").status_code, 401)

    def test_planejar_chega_ao_agente_como_modo_de_leitura(self):
        self.vistos.clear()
        with patch("app.main._run_llm_sync", side_effect=self.llm_normal):
            self.c.post("/api/chat", json={"message": "Planeje a arquitetura do novo módulo", "project": ""})
        self.assertEqual(self.vistos[-1]["mode"], "planejar")


class TestAvisoDoCaminhoAlternativo(unittest.TestCase):
    def test_sem_a_sessao_o_aviso_diz_que_nao_houve_politica(self):
        from types import SimpleNamespace
        antigo = SimpleNamespace(sucesso=True, texto="resposta antiga", modelo="m", provedor="x", erro_detalhe="")
        tok = cli_session.SESSION_OWNER.set(("admin", "P"))
        try:
            with patch.dict(os.environ, {"STUDIO_SESSION_MODE": "1", "STUDIO_CLAUDE_BIN": "/nao/existe/claude"}), \
                 patch.object(studio.provedores.motor_llm, "executar_roteado", return_value=antigo):
                texto, _ = studio._run_llm_sync("faça", Path("/tmp"), "auto", "executar", tier="claude")
                self.assertIn("sem a política de permissões", texto)
                texto2, _ = studio._run_llm_sync("faça", Path("/tmp"), "auto", "executar", tier="flash")   # camada barata também usa a sessão: com nota
                self.assertIn("sem a política de permissões", texto2)
                with patch.dict(os.environ, {"STUDIO_SESSION_TIERS": "claude"}):                           # desenho antigo: outra camada, sem nota
                    texto3, _ = studio._run_llm_sync("faça", Path("/tmp"), "auto", "executar", tier="flash")
                self.assertNotIn("política", texto3)
        finally:
            cli_session.SESSION_OWNER.reset(tok)


if __name__ == "__main__":
    unittest.main()
