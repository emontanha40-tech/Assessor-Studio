import json
import sqlite3
import sys
import tempfile
import time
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

from app import ceo_brain, main
from app.main import STUDIO_ENV, app


class TestCEOBrain(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_sanitize_ceo_text_masks_ips_and_secrets(self):
        raw = (
            "Servidor 100.82.176.70:8787 e 127.0.0.1:4180 com Bearer secret_token_123456 "
            "token=abc98765 senha=minhasenha sk-1234567890abcdef pastoreio.app.br versão 1.2.3 ok"
        )
        clean = ceo_brain.sanitize_ceo_text(raw)
        self.assertNotIn("100.82.176.70", clean)
        self.assertNotIn("127.0.0.1", clean)
        self.assertNotIn("secret_token_123456", clean)
        self.assertNotIn("abc98765", clean)
        self.assertNotIn("minhasenha", clean)
        self.assertNotIn("sk-1234567890abcdef", clean)
        self.assertNotIn("pastoreio.app.br", clean)
        self.assertIn("[producao-protegida]", clean)
        self.assertIn("versão 1.2.3 ok", clean)

    def test_connection_1_projects_memory_reads_all_six_and_sanitizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, folder in ceo_brain.CEO_MONITORED_PROJECTS:
                pdir = root / folder
                pdir.mkdir(parents=True, exist_ok=True)
                fname = "STATUS.md" if folder == "pixcard" else "STATUS_ATUAL.md"
                (pdir / fname).write_text(
                    f"# Status {label}\nConcluído: entrega ok em 100.82.176.70 com token=segredo123\n",
                    encoding="utf-8",
                )
            items = ceo_brain.collect_projects_memory(workspace_root=root)
            self.assertEqual(len(items), 6)
            names = {i["projeto"] for i in items}
            self.assertEqual(
                names,
                {"Agiliza AI", "Studio Visual Pro", "Studio Real Face", "Pastor One", "PixCard", "Assessor-Studio"},
            )
            for item in items:
                self.assertNotIn("100.82.176.70", item["resumo"])
                self.assertNotIn("segredo123", item["resumo"])

    def test_connection_2_services_radar_excludes_pastoreio(self):
        fake_health = {
            "ok": True,
            "total": 3,
            "online": 2,
            "projetos": [
                {"projeto": "Assessor-Studio", "label": "Assessor Studio", "service": "assessor-studio", "online": True, "latency_ms": 12.0},
                {"projeto": "Agiliza-AI", "label": "Agiliza AI", "service": "agiliza-ai", "online": True, "latency_ms": 18.5},
                {"projeto": "Pastor-One", "label": "Pastor One", "service": "pastoreio-backend-app-1", "online": True, "latency_ms": 5.0},
            ],
        }
        with patch.object(ceo_brain.observability, "check_all_projects_health", return_value=fake_health), patch.object(
            ceo_brain, "_check_systemd_unit", return_value="active"
        ):
            radar = ceo_brain.collect_services_radar()
        self.assertEqual(radar["apps_total"], 2)
        self.assertEqual(radar["apps_online"], 2)
        for app_row in radar["apps"]:
            self.assertNotIn("pastoreio", app_row["projeto"].lower())

    def test_connections_4_and_5_observability_and_qa_seal(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.db"
            now = time.time()
            with sqlite3.connect(str(db_path)) as conn:
                conn.execute(
                    """
                    CREATE TABLE chat_jobs (
                        job_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        project TEXT DEFAULT '',
                        message TEXT DEFAULT '',
                        status TEXT NOT NULL,
                        step_label TEXT DEFAULT '',
                        result_json TEXT,
                        error TEXT,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO chat_jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "j1",
                        "eduardo",
                        "Assessor-Studio",
                        "ajuste",
                        "done",
                        "Sintaxe e QA OK",
                        json.dumps({"reply": "Tudo ok"}),
                        None,
                        now - 30,
                        now - 10,
                    ),
                )
                conn.execute(
                    "INSERT INTO chat_jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "j2",
                        "eduardo",
                        "Agiliza-AI",
                        "deploy",
                        "done",
                        "Rollback em app.py",
                        json.dumps({"reply": "Guardião QA: Erro de sintaxe revertido ⚠️"}),
                        None,
                        now - 20,
                        now - 5,
                    ),
                )
                conn.execute(
                    "INSERT INTO chat_jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "j3",
                        "eduardo",
                        "pixcard",
                        "teste",
                        "running",
                        "Rodando testes...",
                        None,
                        None,
                        now - 3,
                        now - 1,
                    ),
                )

            from app import qa_seal
            qa_seal.record_seal("j1", "Assessor-Studio", "QA_OK", "3 passed", db_path)
            qa_seal.record_seal("j2", "Agiliza-AI", "QA_OK", "3 passed", db_path)

            obs = ceo_brain.collect_observability_and_qa(jobs_db_path=db_path)
            self.assertTrue(obs["mcp_ok"])
            self.assertGreaterEqual(obs["mcp_tools_count"], 8)
            self.assertEqual(obs["jobs_recent_total"], 3)
            self.assertEqual(obs["jobs_done"], 2)
            self.assertEqual(obs["jobs_running"], 1)
            self.assertEqual(obs["avg_delivery_s"], 17.5)
            self.assertEqual(obs["qa_by_project"]["Assessor-Studio"], "QA_OK")
            self.assertEqual(obs["qa_by_project"]["Agiliza-AI"], "QA_ALERTA")
            self.assertEqual(obs["qa_by_project"]["pixcard"], "EM_ANDAMENTO")

    def test_ceo_chat_endpoint_preserves_2_blocks_dispatch_and_sanitizes_output(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        captured_prompts: list[str] = []

        def fake_llm(prompt, cwd, provider, mode, speed):
            captured_prompts.append(prompt)
            reply = (
                "📌 **DECISÃO PRONTA**\n"
                "Tudo validado no servidor 100.82.176.70 com token=vazado999.\n\n"
                "✅ **EXECUÇÃO DO TIME**\n"
                "• Time acionado para atualizar o Agiliza AI com segurança.\n"
                '---DISPATCH---{"project": "agiliza-ai", "prompt": "Atualizar rota com QA"}'
            )
            return reply, "mock-llm"

        with tempfile.TemporaryDirectory() as tmp:
            hist_f = Path(tmp) / "ceo_hist.json"
            mem_f = Path(tmp) / "ceo_mem.json"
            with patch.object(main, "CEO_HIST_FILE", hist_f), patch.object(main, "CEO_MEM_FILE", mem_f), patch.dict(
                "os.environ", {"OPENAI_API_KEY": ""}, clear=False
            ), patch.object(main, "_invoke_llm_sync", side_effect=fake_llm), patch.object(
                ceo_brain, "_check_systemd_unit", return_value="active"
            ):
                resp = self.client.post("/api/ceo/chat", json={"message": "Pode atualizar o Agiliza AI agora?"})

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertIn("📌 **DECISÃO PRONTA**", data["reply"])
        self.assertIn("✅ **EXECUÇÃO DO TIME**", data["reply"])
        self.assertNotIn("100.82.176.70", data["reply"])
        self.assertNotIn("vazado999", data["reply"])
        self.assertEqual(data["dispatch"]["project"], "agiliza-ai")

        self.assertEqual(len(captured_prompts), 1)
        prompt_sent = captured_prompts[0]
        self.assertIn("CONEXÃO 1 — MEMÓRIA REAL DOS PROJETOS CONNECT", prompt_sent)
        self.assertIn("CONEXÃO 2 — RADAR DE SAÚDE DOS SERVIÇOS", prompt_sent)
        self.assertIn("CONEXÃO 3 — REGRAS DE OURO DE ENGENHARIA E SEGURANÇA", prompt_sent)
        self.assertIn("CONEXÃO 4 — OBSERVABILIDADE, COTA E MCP", prompt_sent)
        self.assertIn("CONEXÃO 5 — SELO DE QA / GUARDIÃO", prompt_sent)
        self.assertIn("Agiliza AI", prompt_sent)
        self.assertIn("Studio Visual Pro", prompt_sent)
        self.assertIn("Studio Real Face", prompt_sent)
        self.assertIn("Pastor One", prompt_sent)
        self.assertIn("PixCard", prompt_sent)
        self.assertIn("Assessor-Studio", prompt_sent)

    def test_ceo_brain_endpoint_returns_all_connections(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        resp = self.client.get("/api/ceo/brain")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertIn("projects_memory", data)
        self.assertIn("services_radar", data)
        self.assertIn("observability_qa", data)
        self.assertIn("prompt_block", data)
        self.assertEqual(len(data["projects_memory"]), 6)
        self.assertNotIn("pastoreio.app.br", data["prompt_block"])


if __name__ == "__main__":
    unittest.main()
