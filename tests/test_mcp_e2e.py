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


class TestMcpComToken(unittest.TestCase):
    def setUp(self):
        studio.LOGIN_LIMITER = studio.security.LoginLimiter()
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=20, window=900, lock=300)
        self.c = TestClient(studio.app)
        self.c.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})

    def tearDown(self):
        # não deixa tokens de teste ativos no banco real
        from app import mcp_auth
        store = mcp_auth.TokenStore(studio.JOBS_DB_PATH)
        for dono in ("admin", "esposa"):
            for t in store.list(dono):
                if t["name"] in ("teste", "x"):
                    store.revoke(t["id"], dono)

    def novo_token(self, scope="read"):
        r = self.c.post("/api/mcp/tokens", json={"name": "teste", "scope": scope, "days": 7})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def cliente_externo(self):
        return TestClient(studio.app)  # sem cookie

    def hdr(self, token):
        return {"Authorization": f"Bearer {token}"}

    def test_token_funciona_sem_cookie(self):
        tok = self.novo_token()["token"]
        ext = self.cliente_externo()
        r = ext.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=self.hdr(tok))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ext.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code, 401)

    def test_token_invalido_ou_revogado_e_401(self):
        ext = self.cliente_externo()
        r = ext.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=self.hdr("mcp_falso"))
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.headers.get("www-authenticate"), "Bearer")
        criado = self.novo_token()
        self.assertEqual(self.c.delete(f"/api/mcp/tokens/{criado['id']}").status_code, 200)
        r = ext.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=self.hdr(criado["token"]))
        self.assertEqual(r.status_code, 401)

    def test_token_read_so_ve_e_chama_ferramentas_de_leitura(self):
        tok = self.novo_token("read")["token"]
        ext = self.cliente_externo()
        nomes = {t["name"] for t in ext.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=self.hdr(tok)).json()["result"]["tools"]}
        self.assertTrue(EXTRAS <= nomes)
        r = ext.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "ferramenta_de_escrita", "arguments": {}}}, headers=self.hdr(tok))
        self.assertEqual(r.json()["error"]["code"], -32001)
        r = ext.post("/api/mcp/call", json={"tool": "ferramenta_de_escrita", "params": {}}, headers=self.hdr(tok))
        self.assertEqual(r.status_code, 403)
        r = ext.post("/api/mcp/call", json={"tool": "service_recent_logs", "params": {"servico": "x"}}, headers=self.hdr(tok))
        self.assertEqual(r.status_code, 200)

    def test_lote_com_ferramenta_negada_nao_executa_a_negada(self):
        tok = self.novo_token("read")["token"]
        r = self.cliente_externo().post("/api/mcp/rpc", headers=self.hdr(tok), json=[
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "outra", "arguments": {}}},
        ])
        por_id = {x["id"]: x for x in r.json()}
        self.assertIn("result", por_id[1])
        self.assertEqual(por_id[2]["error"]["code"], -32001)

    def test_token_nao_cria_nem_lista_tokens(self):
        tok = self.novo_token("full")["token"]
        ext = self.cliente_externo()
        self.assertEqual(ext.post("/api/mcp/tokens", json={"name": "x"}, headers=self.hdr(tok)).status_code, 401)
        self.assertEqual(ext.get("/api/mcp/tokens", headers=self.hdr(tok)).status_code, 401)

    def test_so_admin_cria_token_full(self):
        esposa = TestClient(studio.app)
        esposa.post("/api/login", json={"user_id": "esposa", "pin": studio.STUDIO_ENV["PIN_ESPOSA"]})
        self.assertEqual(esposa.post("/api/mcp/tokens", json={"name": "x", "scope": "full"}).status_code, 403)
        self.assertEqual(esposa.post("/api/mcp/tokens", json={"name": "x", "scope": "read"}).status_code, 200)
        self.assertEqual(self.c.post("/api/mcp/tokens", json={"name": "x", "scope": "root"}).status_code, 400)

    def test_listagem_nao_vaza_o_token(self):
        criado = self.novo_token()
        corpo = self.c.get("/api/mcp/tokens").text
        self.assertNotIn(criado["token"], corpo)
        self.assertIn(criado["id"], corpo)

    def test_limite_de_chamadas_por_minuto(self):
        tok = self.novo_token()["token"]
        ext = self.cliente_externo()
        from app import routes_mcp  # noqa: F401  (garante o módulo carregado)
        codigos = [ext.post("/api/mcp/rpc", json={"jsonrpc": "2.0", "id": i, "method": "ping"}, headers=self.hdr(tok)).status_code for i in range(70)]
        self.assertIn(429, codigos)
        self.assertEqual(codigos[0], 200)


if __name__ == "__main__":
    unittest.main()
