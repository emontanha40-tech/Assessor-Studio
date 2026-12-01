import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient

from app import cli_session
from app import main as studio

FAKE = str(Path(__file__).resolve().parent / "fake_claude.py")
ANTIGO = SimpleNamespace(sucesso=True, texto="resposta do caminho antigo", modelo="modelo-antigo", provedor="x", erro_detalhe="")


class TestSessaoNoStudio(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.log = base / "calls.jsonl"
        self.cwd = base / "proj"
        self.cwd.mkdir()
        self.env = patch.dict(os.environ, {"STUDIO_CLAUDE_BIN": FAKE, "FAKE_LOG": str(self.log), "FAKE_MODE": "ok", "STUDIO_AGENT_ENV_EXTRA": "FAKE_*", "STUDIO_SESSION_MODE": "1"})
        self.env.start()
        self.db = patch.object(cli_session, "DEFAULT_DB", base / "s.db")
        self.db.start()
        self.old = patch.object(studio.provedores.motor_llm, "executar_roteado", return_value=ANTIGO)
        self.old_mock = self.old.start()
        self.gap = patch.object(cli_session, "PROGRESS_MIN_GAP_S", 0.0)
        self.gap.start()
        self.idle = patch.object(cli_session, "IDLE_MIN_S", 0)
        self.idle.start()
        self.tok = cli_session.SESSION_OWNER.set(("admin", "Proj"))
        self.cb = []
        self.tok2 = cli_session.PROGRESS_CB.set(self.cb.append)

    def tearDown(self):
        cli_session.SESSION_OWNER.reset(self.tok)
        cli_session.PROGRESS_CB.reset(self.tok2)
        self.old.stop()
        self.idle.stop()
        self.gap.stop()
        self.db.stop()
        self.env.stop()
        self.tmp.cleanup()

    def rodar(self, provider="auto", tier="claude"):
        return studio._run_llm_sync("faça X", self.cwd, provider, "executar", tier=tier)

    def test_ligada_usa_a_sessao_e_mostra_progresso(self):
        texto, modelo = self.rodar()
        self.assertEqual(modelo, "claude-sessao")
        self.assertIn("Feito", texto)
        self.old_mock.assert_not_called()
        self.assertTrue(any(x.startswith("Lendo") for x in self.cb))

    def test_segunda_mensagem_continua_a_conversa(self):
        self.rodar()
        texto, _ = self.rodar()
        self.assertIn("retomada", texto)

    def test_desligada_usa_o_caminho_antigo(self):
        os.environ.pop("STUDIO_SESSION_MODE")
        texto, modelo = self.rodar()
        self.assertEqual(texto, "resposta do caminho antigo")
        self.assertFalse(self.log.exists())

    def test_camada_barata_tambem_usa_a_sessao_por_padrao(self):
        self.rodar(tier="flash")
        self.assertTrue(self.log.exists())          # o Claude foi chamado (antes caía no roteador de custo e levava minutos)

    def test_tiers_claude_e_provedor_escolhido_usam_o_caminho_antigo(self):
        with patch.dict(os.environ, {"STUDIO_SESSION_TIERS": "claude"}):
            self.assertEqual(self.rodar(tier="flash")[0], "resposta do caminho antigo")
        self.assertEqual(self.rodar(provider="gemini")[0], "resposta do caminho antigo")
        self.assertFalse(self.log.exists())

    def test_sem_dono_da_conversa_nao_usa_sessao(self):
        t = cli_session.SESSION_OWNER.set(None)
        try:
            self.assertEqual(self.rodar()[0], "resposta do caminho antigo")
        finally:
            cli_session.SESSION_OWNER.reset(t)
        self.assertFalse(self.log.exists())

    def test_falha_de_login_cai_no_antigo_e_avisa_o_motor(self):
        os.environ["FAKE_MODE"] = "auth"
        with patch.object(studio.provedores.motor_llm, "registrar_falha") as falha:
            texto, _ = self.rodar()
        self.assertTrue(texto.startswith("resposta do caminho antigo"))
        self.assertIn("sem a política de permissões", texto)     # o pastor é avisado de que este caminho não tem política
        self.assertEqual(falha.call_args.args[:2], ("claude", "auth"))

    def test_estouro_de_tempo_nao_repete_a_tarefa(self):
        os.environ["FAKE_MODE"] = "timeout"
        texto, modelo = studio._try_session_run("faça X", self.cwd, 1)
        self.assertEqual(modelo, "erro")
        self.assertIn("a tempo", texto)
        self.old_mock.assert_not_called()

    def test_circuito_aberto_pula_a_sessao(self):
        with patch.object(studio.provedores.motor_llm, "em_cooldown", return_value=True):
            texto = self.rodar()[0]
        self.assertTrue(texto.startswith("resposta do caminho antigo"))
        self.assertIn("sem a política de permissões", texto)

    def test_sucesso_avisa_o_motor(self):
        with patch.object(studio.provedores.motor_llm, "registrar_sucesso") as ok:
            self.rodar()
        ok.assert_called_once_with("claude")


class TestProgressoNaTela(unittest.TestCase):
    def test_passo_chega_na_tela_como_programador(self):
        async def main():
            loop = asyncio.get_running_loop()
            cb = studio._make_progress_cb("admin", "job1", loop)
            with patch.object(studio.hub, "emit_step", new=AsyncMock()) as emit:
                await asyncio.to_thread(cb, "Lendo app/main.py")
                await asyncio.sleep(0.05)
            emit.assert_awaited_once_with("admin", "job1", "Programador", "Lendo app/main.py", "working")
        asyncio.run(main())


class TestLimparContexto(unittest.TestCase):
    def test_botao_limpar_esquece_a_sessao(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "j.db"
            with patch.object(studio, "JOBS_DB_PATH", db):
                store = cli_session.SessionStore(db)
                key = store.make_key("admin", "", d)
                store.save(key, "sessao-1")
                c = TestClient(studio.app)
                studio.LOGIN_LIMITER = studio.security.LoginLimiter()
                c.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})
                self.assertEqual(c.post("/api/clear", json={"project": ""}).status_code, 200)
                self.assertIsNone(store.get(key))


if __name__ == "__main__":
    unittest.main()
