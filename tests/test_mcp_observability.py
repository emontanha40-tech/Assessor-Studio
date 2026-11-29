import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
for _venv_base in (_ROOT, Path("/home/ubuntu/workspaces/Projetos/Assessor-Studio")):
    for _sp in sorted((_venv_base / ".venv" / "lib").glob("python*/site-packages")):
        if str(_sp) not in sys.path:
            sys.path.insert(1, str(_sp))

from fastapi.testclient import TestClient

from app import mcp_observability
from app.main import STUDIO_ENV, app


class TestMCPObservability(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_list_tools_includes_observability_extras(self):
        tools = mcp_observability.listar_ferramentas()
        names = {t["nome"] for t in tools}
        self.assertEqual(len(tools), 8)
        self.assertIn("docker_containers_status", names)
        self.assertIn("service_recent_logs", names)
        self.assertIn("projects_health_check", names)

    def test_secret_redaction(self):
        sample = "Authorization: Bearer abcdef123456789 token=mysecret123 sk-1234567890abcdef"
        redacted = mcp_observability._redact_secrets(sample)
        self.assertNotIn("abcdef123456789", redacted)
        self.assertNotIn("mysecret123", redacted)
        self.assertNotIn("sk-1234567890abcdef", redacted)
        self.assertIn("[REDACTED]", redacted)

    def test_docker_containers_status_filters_pastoreio(self):
        fake_stdout = "\n".join(
            [
                json.dumps({"Names": "pixcard-web-1", "Image": "pixcard:latest", "State": "running", "Status": "Up 2h", "Ports": "3101/tcp"}),
                json.dumps({"Names": "pastoreio-app-1", "Image": "pastoreio:prod", "State": "running", "Status": "Up 5d", "Ports": "80/tcp"}),
            ]
        )
        fake_proc = MagicMock(returncode=0, stdout=fake_stdout, stderr="")
        with patch("app.mcp_observability.subprocess.run", return_value=fake_proc):
            res = mcp_observability.executar_ferramenta("docker_containers_status", {})
        self.assertTrue(res["ok"])
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["containers"][0]["nome"], "pixcard-web-1")

    def test_service_recent_logs_allowlist_and_redaction(self):
        blocked = mcp_observability.executar_ferramenta("service_recent_logs", {"servico": "sshd.service"})
        self.assertFalse(blocked["ok"])

        fake_proc = MagicMock(returncode=0, stdout="2026-11-29 INFO api_key=SUPERSECRET999\n", stderr="")
        with patch("app.mcp_observability.subprocess.run", return_value=fake_proc):
            ok_res = mcp_observability.executar_ferramenta(
                "service_recent_logs", {"servico": "assessor-studio.service", "linhas": 5}
            )
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["total_linhas"], 1)
        self.assertNotIn("SUPERSECRET999", ok_res["logs"][0])
        self.assertIn("[REDACTED]", ok_res["logs"][0])

    def test_projects_health_check_via_rpc_and_rest(self):
        self.client.post("/api/login", json={"user_id": "esposa", "pin": STUDIO_ENV["PIN_ESPOSA"]})
        fake_health = {
            "ok": True,
            "total": 1,
            "online": 1,
            "projetos": [{"projeto": "Assessor-Studio", "online": True, "http_status": 200}],
        }
        with patch("app.observability.check_all_projects_health", return_value=fake_health):
            rest = self.client.post(
                "/api/mcp/call",
                json={"tool": "projects_health_check", "params": {"projeto": "Assessor-Studio"}},
            )
            self.assertEqual(rest.status_code, 200)
            self.assertTrue(rest.json()["ok"])
            self.assertEqual(rest.json()["online"], 1)

            rpc = self.client.post(
                "/api/mcp/rpc",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "projects_health_check", "arguments": {"projeto": "Assessor-Studio"}},
                },
            )
            self.assertEqual(rpc.status_code, 200)
            body = rpc.json()
            self.assertEqual(body["jsonrpc"], "2.0")
            self.assertFalse(body["result"]["isError"])

    def test_rpc_tools_list_contains_all_eight_tools(self):
        resp = mcp_observability.handle_rpc({"jsonrpc": "2.0", "id": 7, "method": "tools/list"})
        self.assertIsNotNone(resp)
        tool_names = {t["name"] for t in resp["result"]["tools"]}
        self.assertEqual(len(tool_names), 8)
        self.assertTrue({"docker_containers_status", "service_recent_logs", "projects_health_check"}.issubset(tool_names))


if __name__ == "__main__":
    unittest.main()
