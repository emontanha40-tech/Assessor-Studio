import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import security


class TestSessao(unittest.TestCase):
    def test_token_valido(self):
        t = security.sign_session("segredo", "admin", now=1000)
        self.assertEqual(security.verify_session("segredo", t, {"admin"}, now=1500), "admin")

    def test_token_expirado(self):
        t = security.sign_session("segredo", "admin", now=1000)
        depois = 1000 + security.SESSION_MAX_AGE + 5
        self.assertIsNone(security.verify_session("segredo", t, {"admin"}, now=depois))

    def test_token_adulterado_ou_formato_antigo(self):
        t = security.sign_session("segredo", "admin", now=1000)
        self.assertIsNone(security.verify_session("outro", t, {"admin"}, now=1100))
        self.assertIsNone(security.verify_session("segredo", t.replace("admin", "esposa", 1), {"admin", "esposa"}, now=1100))
        self.assertIsNone(security.verify_session("segredo", "admin.abcdef", {"admin"}, now=1100))
        self.assertIsNone(security.verify_session("segredo", None, {"admin"}))

    def test_token_do_futuro_recusado(self):
        t = security.sign_session("segredo", "admin", now=5000)
        self.assertIsNone(security.verify_session("segredo", t, {"admin"}, now=1000))


class TestPin(unittest.TestCase):
    def test_pin_fraco(self):
        for p in ("2026", "2027", "1234", "123456", "111111", "12"):
            self.assertTrue(security.is_weak_pin(p), p)
        self.assertFalse(security.is_weak_pin("493817"))

    def test_pin_gerado_e_forte(self):
        for _ in range(50):
            p = security.generate_pin()
            self.assertEqual(len(p), 6)
            self.assertTrue(p.isdigit())


class TestLimiter(unittest.TestCase):
    def test_bloqueia_apos_cinco_erros(self):
        lim = security.LoginLimiter(max_failures=5, window=300, lock=300)
        for i in range(4):
            self.assertFalse(lim.register_failure("k", now=100 + i))
        self.assertEqual(lim.retry_after("k", now=104), 0)
        self.assertTrue(lim.register_failure("k", now=105))
        self.assertGreater(lim.retry_after("k", now=106), 0)
        self.assertEqual(lim.retry_after("k", now=105 + 301), 0)

    def test_sucesso_zera_contagem(self):
        lim = security.LoginLimiter(max_failures=3, window=300, lock=300)
        lim.register_failure("k", now=1)
        lim.register_failure("k", now=2)
        lim.register_success("k")
        self.assertFalse(lim.register_failure("k", now=3))

    def test_usuarios_independentes(self):
        lim = security.LoginLimiter(max_failures=2, window=300, lock=300)
        lim.register_failure("a", now=1)
        self.assertTrue(lim.register_failure("a", now=2))
        self.assertEqual(lim.retry_after("b", now=3), 0)


if __name__ == "__main__":
    unittest.main()
