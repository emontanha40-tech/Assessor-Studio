import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import cli_session, guided


class TestExtrairOpcoes(unittest.TestCase):
    def test_bloco_vira_opcoes_e_sai_do_texto(self):
        r = "📌 **STATUS**\nPronto.\n\n➡️ **PRÓXIMO PASSO**\nAbrir o PR.\n---OPCOES---\n- Mostrar o que mudou\n- Rodar os testes de novo\n---VOZ---\nTudo pronto."
        texto, ops = guided.extract_options(r)
        self.assertEqual(ops, ["Mostrar o que mudou", "Rodar os testes de novo"])
        self.assertNotIn("OPCOES", texto)
        self.assertIn("---VOZ---", texto)       # a voz continua para o pipeline separar depois
        self.assertIn("PRÓXIMO PASSO", texto)

    def test_sem_bloco_nao_mexe_no_texto(self):
        texto, ops = guided.extract_options("Resposta simples.")
        self.assertEqual((texto, ops), ("Resposta simples.", []))

    def test_limpa_marcadores_markdown_e_numeros(self):
        _, ops = guided.extract_options("x\n---OPCOES---\n1. **Rodar** os `testes`\n• Mostrar o que mudou\n* Explicar: de novo.")
        self.assertEqual(ops, ["Rodar os testes", "Mostrar o que mudou", "Explicar: de novo"])

    def test_limites_repeticao_e_tamanho(self):
        linhas = "\n".join(f"- Opção número {i}" for i in range(9)) + "\n- opção número 1\n- " + "palavra " * 30
        _, ops = guided.extract_options("t\n---OPCOES---\n" + linhas)
        self.assertEqual(len(ops), guided.MAX_OPTIONS)
        _, longa = guided.extract_options("t\n---OPCOES---\n- " + "palavra " * 30)
        self.assertLessEqual(len(longa[0]), guided.MAX_LEN)

    def test_segredo_na_opcao_e_ocultado(self):
        _, ops = guided.extract_options("t\n---OPCOES---\n- Usar token=abc123456789 no teste")
        self.assertNotIn("abc123456789", ops[0])

    def test_marcador_sozinho_some(self):
        texto, ops = guided.extract_options("Feito.\n---OPCOES---\n")
        self.assertEqual(ops, [])
        self.assertNotIn("OPCOES", texto)


class TestOpcoesDeReserva(unittest.TestCase):
    def test_erro_oferece_tentar_de_novo(self):
        self.assertEqual(guided.default_options("construir", True, "executar")[0], "Tentar de novo")

    def test_conversa_nao_ganha_botoes(self):
        self.assertEqual(guided.default_options("conversa"), [])

    def test_plano_e_construcao_tem_opcoes_coerentes(self):
        self.assertIn("Executar este plano", guided.default_options("planejamento", False, "planejar"))
        self.assertIn("Rodar os testes de novo", guided.default_options("construir", False, "executar"))

    def test_nunca_passa_do_limite(self):
        for i in ("construir", "planejamento", "consulta", "geral", ""):
            self.assertLessEqual(len(guided.default_options(i)), guided.MAX_OPTIONS)


class TestAcompanhamentoSoPortugues(unittest.TestCase):
    def test_fala_em_ingles_nao_aparece(self):
        self.assertFalse(cli_session.parece_portugues("Let me read the file and then I'll fix the bug"))
        self.assertFalse(cli_session.parece_portugues("I need to check the tests first"))

    def test_fala_em_portugues_aparece(self):
        self.assertTrue(cli_session.parece_portugues("Vou ler o arquivo e depois corrigir"))
        self.assertTrue(cli_session.parece_portugues("Conferindo a configuração"))   # só pelos acentos
        self.assertTrue(cli_session.parece_portugues("Rodando testes"))

    def test_evento_com_fala_em_ingles_nao_gera_linha(self):
        ev = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Let me look at the code first"}]}}
        self.assertEqual(cli_session.describe_event(ev), [])
        ev["message"]["content"][0]["text"] = "Vou olhar o código primeiro"
        self.assertEqual(cli_session.describe_event(ev), ["💬 Vou olhar o código primeiro"])


if __name__ == "__main__":
    unittest.main()
