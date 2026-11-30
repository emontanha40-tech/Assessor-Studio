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


class TestIpDoCliente(unittest.TestCase):
    NETS = security._parse_trusted("127.0.0.1,::1,100.64.0.0/10")

    def test_sem_proxy_usa_o_ip_de_quem_conectou(self):
        self.assertEqual(security.client_ip("203.0.113.9", "1.2.3.4", self.NETS), "203.0.113.9")

    def test_cabecalho_forjado_por_cliente_externo_e_ignorado(self):
        # cliente de fora tenta se passar por outro IP: vale o IP real da conexão
        self.assertEqual(security.client_ip("198.51.100.7", "10.0.0.1, 8.8.8.8", self.NETS), "198.51.100.7")

    def test_proxy_confiavel_informa_o_ip_real(self):
        self.assertEqual(security.client_ip("127.0.0.1", "198.51.100.7", self.NETS), "198.51.100.7")

    def test_cliente_nao_consegue_forjar_a_ponta_esquerda(self):
        # o cliente colocou "9.9.9.9" na frente; o proxy acrescentou o IP real no fim
        self.assertEqual(security.client_ip("127.0.0.1", "9.9.9.9, 198.51.100.7", self.NETS), "198.51.100.7")

    def test_varios_proxies_confiaveis_em_cadeia(self):
        self.assertEqual(security.client_ip("127.0.0.1", "198.51.100.7, 100.100.1.1", self.NETS), "198.51.100.7")

    def test_cabecalho_malformado_cai_no_ip_da_conexao(self):
        self.assertEqual(security.client_ip("127.0.0.1", "lixo, 198.51.100.7, nao-e-ip", self.NETS), "127.0.0.1")

    def test_protocolo_so_vale_de_proxy_confiavel(self):
        self.assertEqual(security.forwarded_proto("198.51.100.7", "https", "http", self.NETS), "http")
        self.assertEqual(security.forwarded_proto("127.0.0.1", "https", "http", self.NETS), "https")


class TestJanelaDeslizante(unittest.TestCase):
    def test_limita_e_libera_depois_da_janela(self):
        lim = security.SlidingWindowLimiter(limit=3, window=60)
        self.assertTrue(all(lim.allow("k", now=100 + i) for i in range(3)))
        self.assertFalse(lim.allow("k", now=110))
        self.assertTrue(lim.allow("outro", now=110))
        self.assertTrue(lim.allow("k", now=161))


if __name__ == "__main__":
    unittest.main()
