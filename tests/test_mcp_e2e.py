"""Teste de ponta a ponta do MCP: faz o que um cliente MCP externo faria (login + JSON-RPC)."""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient

from app import main as studio

EXTRAS = {"docker_containers_status", "service_recent_logs", "projects_health_check"}


def rpc(client, method, params=None, rid=1):
    body = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        body["params"] = params
    return client.post("/api/mcp/rpc", json=body)


class TestMcpPontaAPonta(unittest.TestCase):
    def setUp(self):
        studio.LOGIN_LIMITER = studio.security.LoginLimiter()
        self.c = TestClient(studio.app)

    def login(self):
        r = self.c.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})
        self.assertEqual(r.status_code, 200)

    def test_exige_login(self):
        self.assertEqual(rpc(self.c, "ping").status_code, 401)
        self.assertEqual(self.c.get("/api/mcp/tools").status_code, 401)

    def test_initialize_e_ping(self):
        self.login()
        d = rpc(self.c, "initialize", {"protocolVersion": "2024-11-05"}).json()
        self.assertEqual(d["result"]["serverInfo"]["name"], "connect-mcp-hub")
        self.assertIn("tools", d["result"]["capabilities"])
        self.assertEqual(rpc(self.c, "ping").json()["result"], {})

    def test_lista_de_ferramentas_inclui_observabilidade(self):
        self.login()
        tools = rpc(self.c, "tools/list").json()["result"]["tools"]
        nomes = {t["name"] for t in tools}
        self.assertTrue(EXTRAS <= nomes, nomes)
        for t in tools:
            self.assertIn("inputSchema", t)
        self.assertTrue(EXTRAS <= {t["nome"] for t in self.c.get("/api/mcp/tools").json()["tools"]})

    def test_chamada_de_ferramenta_bloqueia_servico_fora_da_lista(self):
        self.login()
        d = rpc(self.c, "tools/call", {"name": "service_recent_logs", "arguments": {"servico": "sshd.service"}}).json()
        self.assertTrue(d["result"]["isError"])
        self.assertIn("não permitido", d["result"]["content"][0]["text"])

    def test_ferramenta_desconhecida_e_metodo_desconhecido(self):
        self.login()
        self.assertEqual(rpc(self.c, "tools/call", {"name": "nao_existe"}).json()["error"]["code"], -32602)
        self.assertEqual(rpc(self.c, "metodo/x").json()["error"]["code"], -32601)

    def test_notificacao_devolve_202_e_json_invalido_da_erro_de_parse(self):
        self.login()
        r = self.c.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(r.status_code, 202)
        r = self.c.post("/api/mcp/rpc", content=b"{isto nao e json", headers={"content-type": "application/json"})
        self.assertEqual(r.json()["error"]["code"], -32700)

    def test_lote_de_requisicoes(self):
        self.login()
        r = self.c.post("/api/mcp/rpc", json=[
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ])
        self.assertEqual([x["id"] for x in r.json()], [1, 2])

    def test_chamada_registra_no_log(self):
        self.login()
        with self.assertLogs("studio.routes_mcp", level="INFO") as cap:
            self.c.post("/api/mcp/call", json={"tool": "service_recent_logs", "params": {"servico": "x"}})
        self.assertTrue(any("MCP call tool=service_recent_logs" in m for m in cap.output))


if __name__ == "__main__":
    unittest.main()
