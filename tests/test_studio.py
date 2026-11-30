import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
for _venv_base in (_ROOT, Path("/home/ubuntu/workspaces/Projetos/Assessor-Studio")):
    for _sp in sorted((_venv_base / ".venv" / "lib").glob("python*/site-packages")):
        if str(_sp) not in sys.path:
            sys.path.insert(1, str(_sp))

from fastapi.testclient import TestClient

from app.main import STUDIO_ENV, app


class TestAssessorStudio(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_mcp_endpoints(self):
        self.assertEqual(self.client.get("/api/mcp/tools").status_code, 401)
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        t = self.client.get("/api/mcp/tools")
        self.assertEqual(t.status_code, 200)
        self.assertGreaterEqual(len(t.json()["tools"]), 5)
        r = self.client.post("/api/mcp/call", json={"tool": "systemd_status", "params": {"servico": "sshd.service"}})
        self.assertFalse(r.json()["ok"])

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
            self.assertIn(rj.json()["status"], ("running", "done", "cancelled"))

        # 4. Modo work (P-A-V-H) sem quebrar modos existentes
        with patch("app.main._run_llm_sync", side_effect=fake_llm):
            r4 = self.client.post(
                "/api/chat",
                json={"message": "Ajuste o layout principal", "project": "", "mode": "work"},
            )
        self.assertEqual(r4.status_code, 200)
        self.assertEqual(r4.json()["mode"], "work")
        self.assertIn("MODO WORK", captured["prompt"])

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

    def test_context_compact_and_clear_automation(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        from app.main import _append_history, _compact_history, _evaluate_context_hygiene, _history_file

        test_proj = "test_context_proj"
        # 1. Limpa histórico de teste anterior
        _history_file("esposa", test_proj).unlink(missing_ok=True)

        # 2. Testa avaliação em histórico vazio / inicial -> "none"
        act, reason = _evaluate_context_hygiene("esposa", test_proj, "olá", "Como posso ajudar?", "orientar")
        self.assertEqual(act, "none")

        # 3. Adiciona mensagens simulando tarefa contínua (10 mensagens)
        for i in range(5):
            _append_history("esposa", test_proj, "user", f"Instrução {i} para refatorar o componente")
            _append_history("esposa", test_proj, "bot", f"Resposta {i} com detalhes técnicos e validação")

        # 4. Avalia densidade acumulada -> deve decidir "compact"
        act, reason = _evaluate_context_hygiene("esposa", test_proj, "vamos para o próximo passo", "Trabalhando...", "executar")
        self.assertEqual(act, "compact")

        # 5. Executa compactação
        comp = _compact_history("esposa", test_proj)
        self.assertTrue(comp["compacted"])
        self.assertGreater(comp["saved"], 0)
        self.assertEqual(comp["remaining"], 3)  # [system_compacted, user, bot]

        # 6. Testa endpoint /api/compact
        r_comp = self.client.post("/api/compact", json={"project": test_proj})
        self.assertEqual(r_comp.status_code, 200)
        self.assertTrue(r_comp.json()["ok"])

        # 7. Testa endpoint /api/context/status
        r_st = self.client.get(f"/api/context/status?project={test_proj}")
        self.assertEqual(r_st.status_code, 200)
        self.assertIn("message_count", r_st.json())

        # 8. Testa detecção autônoma de fim de etapa -> deve decidir "clear"
        act_clear, reason_clear = _evaluate_context_hygiene(
            "esposa", test_proj, "concluímos essa etapa", "Tudo testado e auditado com sucesso. Etapa concluída.", "executar"
        )
        self.assertEqual(act_clear, "clear")

        # Limpeza pós-teste
        _history_file("esposa", test_proj).unlink(missing_ok=True)

    def test_chat_worktree_aprovado_e_bloqueado(self):
        import shutil
        from app.main import USERS, _history_file
        from assessor import provedores

        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        ws_esposa = USERS["esposa"]["workspace"]
        proj_name = "_tmp_wt_studio_test"
        proj_dir = ws_esposa / proj_name
        shutil.rmtree(proj_dir, ignore_errors=True)
        proj_dir.mkdir(parents=True, exist_ok=True)
        (proj_dir / "app.py").write_text("X = 1\n", encoding="utf-8")

        try:
            # 1. Cenário Aprovado: edita no worktree, revisor Multi-IA aprova e aplica no projeto
            def fake_llm_ok(prompt, cwd, provider="auto", mode="executar"):
                (cwd / "novo_wt.py").write_text("VALOR = 7\n", encoding="utf-8")
                return "📌 **STATUS**\nCriado com sucesso.\n---VOZ---\nPronto.", "claude-sonnet-5-5-medium"

            fake_rev_ok = provedores.ResultadoLLM(True, "APROVADO: código limpo.", "gpt", "gpt-4o")
            with patch("app.main._run_llm_sync", side_effect=fake_llm_ok), \
                 patch("assessor.provedores.detectar_cli_oauth", return_value=(True, True, "ok")), \
                 patch("assessor.provedores.chamar_cli_oauth", return_value=fake_rev_ok):
                r = self.client.post(
                    "/api/chat",
                    json={"message": "Crie o arquivo novo_wt.py", "project": proj_name, "mode": "executar", "use_worktree": True},
                )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertIsNotNone(data.get("worktree"))
            self.assertTrue(data["worktree"]["usado"])
            self.assertTrue(data["worktree"]["aprovado"])
            self.assertEqual(data["worktree"]["aplicados"], 1)
            self.assertEqual((proj_dir / "novo_wt.py").read_text(), "VALOR = 7\n")

            # 2. Cenário Bloqueado: revisor bloqueia e projeto real permanece intacto
            def fake_llm_bad(prompt, cwd, provider="auto", mode="executar"):
                (cwd / "perigoso.py").write_text("KEY = 'sk-abcdef123456789012345678'\n", encoding="utf-8")
                return "📌 **STATUS**\nAlterado.\n---VOZ---\nFeito.", "claude-sonnet-5-5-medium"

            with patch("app.main._run_llm_sync", side_effect=fake_llm_bad):
                r2 = self.client.post(
                    "/api/chat",
                    json={"message": "Adicione perigoso.py", "project": proj_name, "mode": "executar", "use_worktree": True},
                )
            self.assertEqual(r2.status_code, 200)
            d2 = r2.json()
            self.assertTrue(d2["worktree"]["usado"])
            self.assertFalse(d2["worktree"]["aprovado"])
            self.assertEqual(d2["worktree"]["aplicados"], 0)
            self.assertFalse((proj_dir / "perigoso.py").exists())
        finally:
            shutil.rmtree(proj_dir, ignore_errors=True)
            _history_file("esposa", proj_name).unlink(missing_ok=True)

    def test_incomplete_waiting_reply_auto_recovery(self):
        from app.main import _is_incomplete_waiting_reply

        stale_reply = (
            "Aguardando o smoke do Ollama.\n"
            "Encerro a espera ociosa; o sistema me notifica.\n"
            "Aguardo a notificação.\n"
            "Já há um timer ativo; aguardo."
        )
        good_reply = (
            "📌 **STATUS**\nSmoke test do Ollama concluído.\n"
            "✅ **ETAPAS / ENTREGUE**\n• **Cache semântico:** validado.\n"
            "➡️ **PRÓXIMO PASSO**\nRealizar o commit das alterações.\n"
            "---VOZ---\nTeste concluído, pronto para o commit."
        )
        self.assertTrue(_is_incomplete_waiting_reply(stale_reply))
        self.assertFalse(_is_incomplete_waiting_reply(good_reply))

        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        calls = {"n": 0}

        def fake_llm_recover(prompt, cwd, provider="auto", mode="executar"):
            calls["n"] += 1
            if calls["n"] == 1:
                return stale_reply, "claude-sonnet-5-5-medium"
            self.assertIn("RECUPERAÇÃO AUTOMÁTICA", prompt)
            return good_reply, "claude-sonnet-5-5-medium"

        with patch("app.main._run_llm_sync", side_effect=fake_llm_recover):
            r = self.client.post(
                "/api/chat",
                json={"message": "Execute o smoke test do Ollama", "project": "", "mode": "executar"},
            )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(calls["n"], 2)
        self.assertIn("PRÓXIMO PASSO", r.json()["reply"])
        self.assertNotIn("Já há um timer ativo", r.json()["reply"])

    def test_agents_registry_endpoint(self):
        self.assertEqual(self.client.get("/api/agents/registry").status_code, 401)
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        r = self.client.get("/api/agents/registry")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertGreaterEqual(data["count"], 6)
        names = [a["name"] for a in data["agents"]]
        self.assertIn("Assessor Sênior", names)
        self.assertIn("Guardião QA", names)
        self.assertIn("Mentalista", names)

    def test_agents_evolution_retrospective_and_promote(self):
        from pathlib import Path

        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        agents_dir = Path(__file__).resolve().parent.parent / "agents"
        reg_path = agents_dir / "registry.json"
        evo_path = agents_dir / "evolution_log.json"
        orig_reg = reg_path.read_text(encoding="utf-8")
        orig_evo = evo_path.read_text(encoding="utf-8") if evo_path.exists() else None
        try:
            r_retro = self.client.post("/api/agents/retrospective")
            self.assertEqual(r_retro.status_code, 200)
            self.assertTrue(r_retro.json()["ok"])  # só gera propostas se houver fatos reais

            import json as _json

            log = _json.loads(evo_path.read_text(encoding="utf-8")) if evo_path.exists() else []
            alvo = next(a for a in _json.loads(reg_path.read_text(encoding="utf-8")) if a.get("id") == "assessor-senior")
            nota_antes = alvo.get("level_score")
            log.append({
                "id": "evo-teste-1", "created_at": "01/01 00:00 UTC", "from_id": "guardiao-qa", "from_name": "Guardião QA",
                "target_id": "assessor-senior", "target_name": "Assessor Sênior", "new_skill": "Habilidade de Teste",
                "insight": "x", "score_delta": 2, "rule": "teste", "metric": "erros", "evidence": ["fato de teste"], "status": "pendente",
            })
            evo_path.write_text(_json.dumps(log, ensure_ascii=False), encoding="utf-8")

            r_evo = self.client.post("/api/agents/evolve", json={"proposal_id": "evo-teste-1"})
            self.assertEqual(r_evo.status_code, 200)
            d_evo = r_evo.json()
            self.assertTrue(d_evo["ok"])
            self.assertEqual(d_evo["proposal"]["status"], "em_prova")
            self.assertIn("Habilidade de Teste", d_evo["agent"]["skills"])
            self.assertEqual(d_evo["agent"]["level_score"], nota_antes)  # nota só sobe após comprovar
            self.assertEqual(self.client.post("/api/agents/evolve", json={"proposal_id": "nao-existe"}).status_code, 404)
        finally:
            reg_path.write_text(orig_reg, encoding="utf-8")
            if orig_evo is None:
                evo_path.unlink(missing_ok=True)
            else:
                evo_path.write_text(orig_evo, encoding="utf-8")

    def test_agents_hr_chat_and_create(self):
        from pathlib import Path

        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        reg_path = Path(__file__).resolve().parent.parent / "agents" / "registry.json"
        orig_reg = reg_path.read_text(encoding="utf-8")
        try:
            fake_hr_reply = (
                "📌 **ANÁLISE DO RH**\nVale contratar um Diretor Cinematográfico Web.\n"
                "```agent_blueprint\n"
                '{"id":"diretor-cinema-web","name":"Diretor Cinema Web","role":"UX Cinematográfico & Animações",'
                '"area":"Direção Geral","level":"Sênior","level_score":89,'
                '"avatar_bg":"linear-gradient(135deg,#0ea5e9,#1e1b4b)","avatar_initials":"DC",'
                '"summary":"Cria ambientes web interativos cinematográficos com animações fluidas.",'
                '"skills":["Animações Web","Direção Visual","Cores & Ícones"],'
                '"tools_models":["Three.js","GSAP","Imagen 3"],"projects":["Todos os Projetos"]}\n'
                "```"
            )
            with patch("app.main.OPENAI_API_KEY", ""), patch("app.main._run_llm_sync", return_value=(fake_hr_reply, "claude-sonnet-5-5-medium")):
                r_hr = self.client.post(
                    "/api/agents/hr/chat",
                    json={"message": "Quero um agente para criar sites cinematográficos com animações", "history": []},
                )
            self.assertEqual(r_hr.status_code, 200)
            d_hr = r_hr.json()
            self.assertTrue(d_hr["ok"])
            self.assertIsNotNone(d_hr["blueprint"])
            self.assertEqual(d_hr["blueprint"]["id"], "diretor-cinema-web")

            r_create = self.client.post("/api/agents/create", json=d_hr["blueprint"])
            self.assertEqual(r_create.status_code, 200)
            self.assertTrue(r_create.json()["ok"])
            self.assertEqual(r_create.json()["agent"]["name"], "Diretor Cinema Web")
        finally:
            reg_path.write_text(orig_reg, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
