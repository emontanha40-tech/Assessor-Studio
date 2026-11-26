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

        # 3. Modo assíncrono (job_id + /api/chat/job/{id}) para nunca derrubar conexão
        with patch("app.main._run_llm_sync", side_effect=fake_llm):
            r3 = self.client.post(
                "/api/chat",
                json={"message": "Verifique o status geral", "project": "", "async_mode": True},
            )
            self.assertEqual(r3.status_code, 200)
            d3 = r3.json()
            self.assertTrue(d3["async"])
            self.assertTrue(d3["job_id"])
            rj = self.client.get(f"/api/chat/job/{d3['job_id']}")
            self.assertEqual(rj.status_code, 200)
            self.assertIn(rj.json()["status"], ("running", "done"))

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

    def test_project_app_config_and_restart(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        # Testar detecção de app para PixCard e Pulpito
        r_pix = self.client.get("/api/project-agents?project=pixcard")
        self.assertEqual(r_pix.status_code, 200)
        d_pix = r_pix.json()
        self.assertIn("10000", d_pix["app_url"])
        self.assertEqual(d_pix["app_label"], "PixCard Web & Painel")

        r_pulp = self.client.get("/api/project-agents?project=Pulpito-IASD")
        self.assertEqual(r_pulp.status_code, 200)
        d_pulp = r_pulp.json()
        self.assertIn("/pulpito", d_pulp["app_url"])

        # Testar endpoint de reinício seguro
        r_rst = self.client.post("/api/app/restart", json={"project": "Pulpito-IASD"})
        self.assertEqual(r_rst.status_code, 200)
        self.assertTrue(r_rst.json()["ok"])

    def test_git_repos_list(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        r = self.client.get("/api/git/repos")
        self.assertEqual(r.status_code, 200)
        self.assertIn("repos", r.json())
        self.assertIsInstance(r.json()["repos"], list)

    def test_git_push_and_visibility(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        # 1. Push sem projeto válido retorna 400
        r_push = self.client.post("/api/git/push", json={"project": "projeto-inexistente"})
        self.assertEqual(r_push.status_code, 400)

        # 2. Visibility endpoint com mock da resposta GitHub
        import io
        import json

        class FakeHTTPResponse(io.BytesIO):
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass

        fake_resp = FakeHTTPResponse(json.dumps({"private": True, "name": "Assessor-Studio"}).encode("utf-8"))
        with patch("urllib.request.urlopen", return_value=fake_resp):
            r_vis = self.client.post("/api/git/visibility", json={"project": "Assessor-Studio", "private": True})
            self.assertEqual(r_vis.status_code, 200)
            self.assertTrue(r_vis.json()["ok"])
            self.assertTrue(r_vis.json()["private"])


if __name__ == "__main__":
    unittest.main()
