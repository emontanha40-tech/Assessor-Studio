#!/usr/bin/env python3
"""Teste rápido da conexão MCP de um servidor Assessor-Studio no ar.

Uso:  python3 scripts/mcp_smoke.py https://seu-servidor:8787 admin 123456
(O PIN pode vir também da variável STUDIO_PIN.) Só faz leitura: initialize, tools/list e
uma chamada de saúde. Sai com código 1 se algo falhar.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from http.cookiejar import CookieJar


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    base, user = sys.argv[1].rstrip("/"), sys.argv[2]
    pin = sys.argv[3] if len(sys.argv) > 3 else os.getenv("STUDIO_PIN", "")
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def post(path: str, body) -> dict:
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with op.open(req, timeout=20) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}

    falhas = 0

    def check(nome: str, ok: bool, detalhe: str = "") -> None:
        nonlocal falhas
        print(("✅ " if ok else "❌ ") + nome + (f" — {detalhe}" if detalhe else ""))
        falhas += 0 if ok else 1

    try:
        post("/api/login", {"user_id": user, "pin": pin})
        check("login", True)
    except urllib.error.HTTPError as e:
        check("login", False, f"HTTP {e.code}")
        return 1
    try:
        init = post("/api/mcp/rpc", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        check("initialize", "serverInfo" in init.get("result", {}), init.get("result", {}).get("serverInfo", {}).get("name", ""))
        tools = post("/api/mcp/rpc", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        nomes = {t["name"] for t in tools}
        check("tools/list", len(nomes) >= 8, f"{len(nomes)} ferramentas")
        check("ferramentas de observabilidade", {"docker_containers_status", "service_recent_logs", "projects_health_check"} <= nomes)
        res = post("/api/mcp/rpc", {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "projects_health_check", "arguments": {}}})
        check("tools/call projects_health_check", not res["result"]["isError"])
    except Exception as e:  # noqa: BLE001 - script de diagnóstico
        check("conexão MCP", False, str(e)[:120])
    print("\nTudo certo." if not falhas else f"\n{falhas} verificação(ões) falharam.")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
