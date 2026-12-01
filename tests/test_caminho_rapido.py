"""Caminho rápido do CEO: conversa direto com o Claude, sem briefing e sem rodapés (precisa da biblioteca)."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient

from app import cli_session
from app import main as studio


class TestRoteamentoDaSessao(unittest.TestCase):
    def chamar(self, env, tier="local"):
        tok = cli_session.SESSION_OWNER.set(("admin", "P"))
        try:
            with patch.dict(os.environ, env):
                return studio._run_llm_sync("Olá", Path("."), "auto", "orientar", tier=tier)
        finally:
            cli_session.SESSION_OWNER.reset(tok)

    def test_camada_barata_tambem_usa_a_sessao_e_nao_o_roteador_antigo(self):
        with patch.object(studio, "_try_session_run", return_value=("oi", "claude-sessao")), \
             patch.object(studio.provedores.motor_llm, "executar_roteado", side_effect=AssertionError("não deve usar o caminho antigo")):
            self.assertEqual(self.chamar({"STUDIO_SESSION_MODE": "1"}), ("oi", "claude-sessao"))

    def test_tiers_claude_volta_ao_roteador_antigo(self):
        res = SimpleNamespace(sucesso=True, texto="do roteador", modelo="m", provedor="p", erro_detalhe="")
        with patch.object(studio, "_try_session_run", side_effect=AssertionError("não deve usar a sessão")), \
             patch.object(studio.provedores.motor_llm, "executar_roteado", return_value=res):
            self.assertEqual(self.chamar({"STUDIO_SESSION_MODE": "1", "STUDIO_SESSION_TIERS": "claude"}), ("do roteador", "m"))


class TestSemRuido(unittest.TestCase):
    def setUp(self):
        studio.LOGIN_LIMITER = studio.security.LoginLimiter()
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=99, window=900, lock=300)
        self.c = TestClient(studio.app)
        self.c.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})

    def pedir(self, env=None):
        with patch.dict(os.environ, env or {}), patch("app.main._run_llm_sync", return_value=("Feito.", "claude-sessao")):
            self.c.post("/api/chat", json={"message": "Olá, tudo bem com você?", "project": ""})
        return studio._load_history("admin", "")

    def test_por_padrao_nao_grava_o_briefing_da_missao(self):
        h = self.pedir()
        self.assertEqual([m["who"] for m in h[-2:]], ["user", "bot"])      # pergunta e resposta, nada no meio
        self.assertNotIn("Briefing", h[-1].get("meta", ""))

    def test_modo_detalhado_traz_o_briefing_de_volta(self):
        h = self.pedir({"STUDIO_MODO_DETALHADO": "1"})
        self.assertTrue(any("Briefing" in (m.get("meta") or "") for m in h[-3:]))


class TestPedidoLeve(unittest.TestCase):
    def setUp(self):
        studio.LOGIN_LIMITER = studio.security.LoginLimiter()
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=99, window=900, lock=300)
        self.c = TestClient(studio.app)
        self.c.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})

    def prompt_enviado(self, env, tirar=()):
        vistos = []

        def llm(prompt, cwd, provider="auto", mode="executar", tier=None):
            vistos.append(prompt)
            return "Feito.", "claude-sessao"

        with patch.dict(os.environ, env):
            for k in tirar:
                os.environ.pop(k, None)
            with patch("app.main._run_llm_sync", side_effect=llm):
                self.c.post("/api/chat", json={"message": "Olá, tudo bem com você?", "project": ""})
        return vistos[0]

    def test_com_a_sessao_ligada_o_pedido_e_leve(self):
        p = self.prompt_enviado({"STUDIO_SESSION_MODE": "1"}, tirar=("STUDIO_PROMPT_LEVE",))
        self.assertNotIn("REGRAS OBRIGATÓRIAS DE ENTREGA FINAL", p)     # sem o molde fixo STATUS / FEITO / PRÓXIMO PASSO
        self.assertNotIn("100% da autonomia", p)                        # a política de permissões é quem manda
        self.assertIn("---VOZ---", p)                                   # a voz continua funcionando
        self.assertIn("---OPCOES---", p)                                # os botões brancos também
        self.assertTrue(p.rstrip().endswith("[PEDIDO DO USUÁRIO]\nOlá, tudo bem com você?"))

    def test_sem_a_sessao_o_pedido_continua_completo(self):
        p = self.prompt_enviado({}, tirar=("STUDIO_SESSION_MODE",))
        self.assertIn("REGRAS OBRIGATÓRIAS DE ENTREGA FINAL", p)

    def test_prompt_leve_0_volta_ao_pedido_completo(self):
        p = self.prompt_enviado({"STUDIO_SESSION_MODE": "1", "STUDIO_PROMPT_LEVE": "0"})
        self.assertIn("REGRAS OBRIGATÓRIAS DE ENTREGA FINAL", p)


class TestTesteAntesDeAplicar(unittest.TestCase):
    def avaliar(self, status, detalhe):
        with patch("app.qa_seal.run_real_qa", return_value=(status, detalhe)):
            return studio._avaliar_qa_da_copia(Path("/tmp"))

    def test_teste_que_falha_bloqueia_a_aplicacao(self):
        bloqueia, nota = self.avaliar("QA_ALERTA", "testes falharam: FAILED (failures=1)")
        self.assertTrue(bloqueia)
        self.assertIn("Não apliquei", nota)
        self.assertIn("intacto", nota)

    def test_teste_que_passa_nao_bloqueia_e_conta_quantos(self):
        bloqueia, nota = self.avaliar("QA_OK", "225 testes passaram")
        self.assertFalse(bloqueia)
        self.assertIn("225 testes passaram", nota)

    def test_sem_teste_nao_bloqueia_mas_avisa_sem_esconder(self):
        bloqueia, nota = self.avaliar("QA_PENDENTE_OU_ERRO", "projeto sem testes automatizados")
        self.assertFalse(bloqueia)
        self.assertIn("Não consegui testar", nota)
        self.assertIn("sem testes automatizados", nota)

    def test_erro_ao_rodar_os_testes_vira_aviso_e_nao_derruba_a_resposta(self):
        with patch("app.qa_seal.run_real_qa", side_effect=RuntimeError("boom")):
            bloqueia, nota = studio._avaliar_qa_da_copia(Path("/tmp"))
        self.assertFalse(bloqueia)
        self.assertIn("Não consegui testar", nota)

    def test_notas_sem_emoji(self):
        for st in ("QA_OK", "QA_ALERTA", "QA_PENDENTE_OU_ERRO"):
            _, nota = self.avaliar(st, "x")
            self.assertTrue(all(ord(c) < 0x2190 for c in nota), nota)


class TestSemEmojiNoServidor(unittest.TestCase):
    def setUp(self):
        studio.LOGIN_LIMITER = studio.security.LoginLimiter()
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=99, window=900, lock=300)
        self.c = TestClient(studio.app)
        self.c.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})

    def test_resposta_e_historico_saem_sem_emoji(self):
        with patch("app.main._run_llm_sync", return_value=("📌 **STATUS** feito ✅\n⚠️ confira os testes 🚀", "claude-sessao")):
            d = self.c.post("/api/chat", json={"message": "Olá, tudo bem com você?", "project": ""}).json()
        self.assertEqual(d["reply"], "**STATUS** feito\nAtenção: confira os testes")
        h = studio._load_history("admin", "")
        self.assertNotIn("\u23f1", h[-1].get("meta", ""))          # sem o cronômetro de emoji no rodapé
        self.assertTrue(h[-1]["meta"].endswith("claude-sessao"))

    def test_etapas_e_progresso_do_hub_saem_sem_emoji(self):
        import asyncio
        studio.CHAT_JOBS["j-emoji"] = {}
        try:
            asyncio.run(studio.hub.emit_step("admin", "j-emoji", "Guardião QA", "🛡️ Validado sem erros ✅", "done"))
            self.assertEqual(studio.CHAT_JOBS["j-emoji"]["step_label"], "Guardião QA: Validado sem erros")
        finally:
            studio.CHAT_JOBS.pop("j-emoji", None)


class TestConversaSemFila(unittest.TestCase):
    def req(self, msg, **kw):
        return studio.ChatReq(message=msg, project="Assessor-Studio", **kw)

    def test_conversa_pergunta_e_plano_nao_esperam_a_fila(self):
        for msg in ("Olá", "Qual o status do projeto?", "Como estão os projetos agora?", "O que mudou hoje?"):
            self.assertFalse(studio._precisa_fila(self.req(msg)), msg)

    def test_obra_espera_a_fila(self):
        for msg in ("Crie o arquivo utils.py com a função soma", "Corrija o erro de login", "Autorizado: execute o próximo passo",
                    "Implemente a fila por projeto"):
            self.assertTrue(studio._precisa_fila(self.req(msg)), msg)

    def test_aprovacao_e_modos_de_obra_sempre_esperam(self):
        self.assertTrue(studio._precisa_fila(self.req("Olá", approval_id="abc")))
        self.assertTrue(studio._precisa_fila(self.req("Olá", mode="executar")))
        self.assertTrue(studio._precisa_fila(self.req("Olá", use_worktree=True)))

    def rodar_job(self, msg):
        import asyncio
        usadas = []

        async def trava_falsa(proj, fabrica, on_queued=None, on_acquired=None):
            usadas.append(proj)
            return await fabrica()

        async def pipeline_falso(req, user_id, job_id=""):
            return {"reply": "ok", "model": "teste", "project": ""}

        studio.CHAT_JOBS["j-fila"] = {"project": "", "status": "running", "created_at": 0}
        try:
            with patch.object(studio, "_run_with_project_lock", trava_falsa), patch.object(studio, "_process_chat_pipeline", pipeline_falso):
                asyncio.run(studio._run_chat_job("j-fila", studio.ChatReq(message=msg, project=""), "admin"))
            return usadas, studio.CHAT_JOBS["j-fila"]["status"]
        finally:
            studio.CHAT_JOBS.pop("j-fila", None)

    def test_job_de_conversa_pula_a_trava_e_job_de_obra_usa(self):
        usadas, status = self.rodar_job("Olá, tudo bem?")
        self.assertEqual((usadas, status), ([], "done"))
        usadas, status = self.rodar_job("Crie o arquivo utils.py")
        self.assertEqual((usadas, status), ([""], "done"))


class TestTextoAoVivoNoHub(unittest.TestCase):
    class WsFalso:
        def __init__(self):
            self.recebidos = []

        async def send_json(self, payload):
            self.recebidos.append(payload)

    def test_emit_text_corta_marcadores_e_emojis(self):
        import asyncio
        ws = self.WsFalso()
        studio.hub._conns["admin-vivo"] = {ws}
        try:
            asyncio.run(studio.hub.emit_text("admin-vivo", "j1", "📌 Olá, tudo bem?\n---OPCOES---\n- Rodar testes"))
            asyncio.run(studio.hub.emit_text("admin-vivo", "j1", "Resposta curta ---VOZ--- fala em áudio"))
        finally:
            studio.hub._conns.pop("admin-vivo", None)
        self.assertEqual([p["type"] for p in ws.recebidos], ["partial_text", "partial_text"])
        self.assertEqual(ws.recebidos[0]["text"], "Olá, tudo bem?")
        self.assertEqual(ws.recebidos[1]["text"], "Resposta curta")
        self.assertEqual(ws.recebidos[0]["job_id"], "j1")


if __name__ == "__main__":
    unittest.main()
