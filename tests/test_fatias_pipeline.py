"""Pipeline completo: pedido vago vira plano; pedido grande vira etapas com ajudante e QA entre elas."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient

from app import main as studio

NUMERADO = (
    "Crie e implemente estas entregas no sistema, uma de cada vez, preservando o que já funciona:\n"
    "1. Criar a tela de relatório mensal com filtros por área e exportação para planilha, com totais por semana.\n"
    "2. Ajustar o login para limitar tentativas erradas e mostrar uma mensagem clara quando bloquear o acesso.\n"
    "3. Integrar o envio de avisos no WhatsApp com confirmação antes de enviar e registro de quem recebeu.\n"
    "Detalhes: " + ("mantenha o estilo atual e não mude as rotas existentes. " * 6)
)


class TestPipelineFatias(unittest.TestCase):
    def setUp(self):
        studio.LOGIN_LIMITER = studio.security.LoginLimiter()
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=99, window=900, lock=300)
        self.c = TestClient(studio.app)
        self.c.post("/api/login", json={"user_id": "esposa", "pin": studio.STUDIO_ENV["PIN_ESPOSA"]})
        self.vistos = []
        # Os testes não podem gastar o orçamento diário de verdade (sem isso, depois de muitas rodadas o Seletor para a fila)
        for alvo, kw in (("app.main.seletor.registrar", {}), ("app.main.seletor.restante", {"return_value": 10**9})):
            falso = patch(alvo, **kw)
            falso.start()
            self.addCleanup(falso.stop)

        def fake_llm(prompt, cwd, provider="auto", mode="executar", tier=None):
            self.vistos.append({"prompt": prompt, "mode": mode, "tier": tier})
            return "📌 **STATUS**\nFeito.\n---OPCOES---\n- Mostrar o que mudou\n---VOZ---\nPronto.", "claude-oauth"

        self.fake = fake_llm

    def test_pedido_vago_vira_plano_e_oferece_opcoes(self):
        with patch("app.main._run_llm_sync", side_effect=self.fake):
            d = self.c.post("/api/chat", json={"message": "melhora o app", "project": ""}).json()
        self.assertEqual(d["mode"], "planejar")
        self.assertIn("PEDIDO POUCO CLARO", self.vistos[0]["prompt"])
        self.assertEqual(d["options"], ["Mostrar o que mudou"])
        self.assertNotIn("OPCOES", d["reply"])
        self.assertNotIn("---VOZ---", d["reply"])      # a voz continua sendo separada

    def test_pedido_concreto_nao_vira_plano(self):
        with patch("app.main._run_llm_sync", side_effect=self.fake):
            d = self.c.post("/api/chat", json={"message": "Execute a criação do arquivo utils.py", "project": ""}).json()
        self.assertEqual(d["mode"], "executar")
        self.assertNotIn("PEDIDO POUCO CLARO", self.vistos[0]["prompt"])

    def test_pedido_numerado_roda_em_etapas_com_ajudante_e_conferencia(self):
        with patch("app.main._run_llm_sync", side_effect=self.fake):
            d = self.c.post("/api/chat", json={"message": NUMERADO, "project": ""}).json()
        self.assertEqual(len(self.vistos), 3)                          # uma chamada por etapa
        self.assertTrue(all(v["tier"] for v in self.vistos))           # cada etapa teve ajudante escolhido
        for n in ("1/3", "2/3", "3/3"):
            self.assertIn(f"Bloco {n}", d["reply"])
        self.assertIn("ajudante", d["reply"])
        self.assertIn("conferido", d["reply"])

    def test_conferencia_que_reprova_para_a_fila(self):
        reprova = {"ok": False, "verificados": 1, "erros": ["a.py: invalid syntax"], "testes": ""}
        with patch("app.main._run_llm_sync", side_effect=self.fake), patch.object(studio.fatias, "qa_da_fatia", return_value=reprova):
            d = self.c.post("/api/chat", json={"message": NUMERADO, "project": ""}).json()
        self.assertEqual(len(self.vistos), 1)                          # parou na primeira etapa
        self.assertIn("a conferência reprovou", d["reply"])
        self.assertIn("invalid syntax", d["reply"])

    def test_orcamento_esgotado_para_antes_de_gastar(self):
        parado = {"tier": "claude", "estimativa": 99, "motivo": "orçamento do dia esgotado", "decisao": "bloqueado", "complexidade": 5, "bloqueado": True}
        with patch("app.main._run_llm_sync", side_effect=self.fake), patch.object(studio.fatias, "camada_da_fatia", return_value=parado):
            d = self.c.post("/api/chat", json={"message": NUMERADO, "project": ""}).json()
        self.assertEqual(self.vistos, [])
        self.assertIn("orçamento do dia esgotado", d["reply"])


if __name__ == "__main__":
    unittest.main()
