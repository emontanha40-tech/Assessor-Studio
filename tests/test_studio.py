import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.main import STUDIO_ENV, app


class TestAssessorStudio(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_auth_and_isolated_projects(self):
        self.assertEqual(self.client.get("/api/projects").status_code, 401)
        r = self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        self.assertEqual(r.status_code, 200)
        p = self.client.get("/api/projects")
        self.assertEqual(p.status_code, 200)
        self.assertIn("Projetos-Esposa", p.json()["workspace"])
        t = self.client.get("/api/telemetry")
        self.assertEqual(t.status_code, 200)
        self.assertIn("oauth", t.json())
        self.assertIn("antigravity", t.json()["oauth"])

    def test_chat_auto_routing_plan_and_build(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        captured = {}

        def fake_llm(prompt, cwd, provider="auto", mode="executar"):
            captured["prompt"] = prompt
            captured["provider"] = provider
            captured["mode"] = mode
            return "📌 **DIAGNÓSTICO**\n• Análise concluída\n---VOZ---\nTudo certo.", "claude-oauth"

        # 1. Pergunta / Planejamento -> Arquiteto roteia automaticamente para planejar
        with patch("app.main._run_llm_sync", side_effect=fake_llm):
            r = self.client.post(
                "/api/chat",
                json={"message": "Planeje a arquitetura do novo módulo", "project": ""},
            )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["mode"], "planejar")
        self.assertIn("MODO PLANEJAMENTO AUTOMÁTICO", captured["prompt"])

        # 2. Execução direta -> Arquiteto roteia automaticamente para executar
        with patch("app.main._run_llm_sync", side_effect=fake_llm):
            r2 = self.client.post(
                "/api/chat",
                json={"message": "Execute a criação do arquivo utils.py", "project": ""},
            )
        self.assertEqual(r2.status_code, 200)
        data2 = r2.json()
        self.assertEqual(data2["mode"], "executar")
        self.assertIn("MODO CONSTRUIR DIRETO", captured["prompt"])

    def test_decisoes_executivas_e_screenshot(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        # 1. Registrar decisão de longo prazo
        r = self.client.post(
            "/api/decisao",
            json={"project": "MeuProjeto", "title": "Arquitetura Hexagonal", "summary": "Separar portas e adaptadores"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])

        # 2. Listar decisões
        r2 = self.client.get("/api/decisoes?project=MeuProjeto")
        self.assertEqual(r2.status_code, 200)
        decs = r2.json()["decisoes"]
        self.assertTrue(any(d["titulo"] == "Arquitetura Hexagonal" for d in decs))

        # 3. Teste validação de URL de screenshot
        r_err = self.client.get("/api/screenshot?url=ftp://invalido")
        self.assertEqual(r_err.status_code, 400)


if __name__ == "__main__":
    unittest.main()
