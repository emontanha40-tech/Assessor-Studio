import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi.testclient import TestClient

from app import main as studio


class TestLoginSeguranca(unittest.TestCase):
    def setUp(self):
        studio.LOGIN_LIMITER = studio.security.LoginLimiter(max_failures=3, window=300, lock=300)
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=99, window=300, lock=300)
        self.client = TestClient(studio.app)

    def test_bloqueia_depois_de_3_pins_errados(self):
        for _ in range(3):
            r = self.client.post("/api/login", json={"user_id": "admin", "pin": "pin-errado"})
            self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})
        self.assertEqual(r.status_code, 429)
        self.assertIn("Retry-After", r.headers)

    def test_trocar_o_cabecalho_de_ip_nao_contorna_o_bloqueio(self):
        for i in range(3):
            self.client.post("/api/login", json={"user_id": "admin", "pin": "errado"}, headers={"X-Forwarded-For": f"9.9.9.{i}"})
        r = self.client.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]}, headers={"X-Forwarded-For": "8.8.8.8"})
        self.assertEqual(r.status_code, 429)

    def test_limite_por_usuario_vale_para_qualquer_ip(self):
        studio.LOGIN_USER_LIMITER = studio.security.LoginLimiter(max_failures=3, window=300, lock=300)
        studio.LOGIN_LIMITER = studio.security.LoginLimiter(max_failures=99, window=300, lock=300)
        for _ in range(3):
            self.client.post("/api/login", json={"user_id": "admin", "pin": "errado"})
        r = self.client.post("/api/login", json={"user_id": "admin", "pin": studio.STUDIO_ENV["PIN_ADMIN"]})
        self.assertEqual(r.status_code, 429)

    def test_login_correto_funciona_e_cookie_tem_validade(self):
        r = self.client.post("/api/login", json={"user_id": "esposa", "pin": studio.STUDIO_ENV["PIN_ESPOSA"]})
        self.assertEqual(r.status_code, 200)
        cookie = self.client.cookies.get("studio_session")
        self.assertEqual(len(cookie.split(".")), 3)
        self.assertEqual(self.client.get("/api/me").status_code, 200)

    def test_cookie_antigo_sem_data_e_recusado(self):
        self.client.cookies.set("studio_session", "admin.0123456789abcdef")
        self.assertEqual(self.client.get("/api/me").status_code, 401)


if __name__ == "__main__":
    unittest.main()
