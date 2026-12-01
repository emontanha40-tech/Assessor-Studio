"""Sem emojis na interface do CEO (puro: roda no GitHub)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import guided
from app.texto_limpo import sem_emoji


class TestSemEmoji(unittest.TestCase):
    def test_tira_emojis_e_o_espaco_que_sobra(self):
        self.assertEqual(sem_emoji("📌 **STATUS** feito ✅"), "**STATUS** feito")
        self.assertEqual(sem_emoji("• ⭐ Fila por projeto"), "• Fila por projeto")
        self.assertEqual(sem_emoji("1. 🛡️ Guardião QA"), "1. Guardião QA")
        self.assertEqual(sem_emoji("⏱️ 8.2s • claude-sessao"), "8.2s • claude-sessao")

    def test_aviso_vira_palavra_e_nao_some(self):
        self.assertEqual(sem_emoji("⚠️ Esta resposta usou o caminho alternativo"), "Atenção: Esta resposta usou o caminho alternativo")
        self.assertEqual(sem_emoji("⚠ cuidado"), "Atenção: cuidado")

    def test_texto_sem_emoji_fica_identico(self):
        t = "Olá!\n    código indentado\n- item → próximo ✓ feito ✕ cancelado\n\ttab"
        self.assertEqual(sem_emoji(t), t)
        self.assertEqual(sem_emoji(""), "")
        self.assertEqual(sem_emoji(None), "")

    def test_mantem_setas_e_marcas_simples_da_interface(self):
        self.assertEqual(sem_emoji("Abrir → Configurações ✓"), "Abrir → Configurações ✓")

    def test_varios_emojis_e_sequencias_compostas(self):
        self.assertEqual(sem_emoji("🚀🔥 Pronto 👨‍👩‍👧"), "Pronto")
        self.assertEqual(sem_emoji("1️⃣ primeiro e 2️⃣ segundo"), "1 primeiro e 2 segundo")   # número de tecla não perde o dígito

    def test_nao_deixa_espaco_no_fim_das_linhas(self):
        self.assertEqual(sem_emoji("linha 🚀\nOutra ✅\n"), "linha\nOutra\n")

    def test_opcoes_clicaveis_saem_sem_emoji(self):
        self.assertEqual(guided.clean_option("- ⭐ Rodar os testes de novo"), "Rodar os testes de novo")
        texto, ops = guided.extract_options("Feito.\n---OPCOES---\n- 🧪 Rodar os testes\n- 📌 Mostrar o que mudou\n")
        self.assertEqual(ops, ["Rodar os testes", "Mostrar o que mudou"])


if __name__ == "__main__":
    unittest.main()
