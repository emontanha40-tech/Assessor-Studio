import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import fatias

GRANDE = (
    "Quero melhorar o app em várias frentes.\n\n"
    "Primeiro, crie uma tela de relatório mensal com filtros por área e exportação para planilha, "
    "incluindo os totais por semana e um gráfico simples para o pastor conferir rápido.\n\n"
    "Depois, ajuste o login para limitar tentativas erradas e mostrar uma mensagem clara quando bloquear, "
    "sem mudar o que já funciona para quem entra normalmente pelo celular.\n\n"
    "Em seguida, integre o envio de avisos no WhatsApp com confirmação antes de enviar para qualquer pessoa, "
    "registrando no histórico quem recebeu e quando.\n\n"
    "Por fim, atualize a documentação com o passo a passo de uso e os cuidados de segurança, "
    "explicando em palavras simples como desfazer uma alteração.\n\n"
    "Por último, configure o aviso diário de saúde dos serviços para chegar de manhã no celular, "
    "com um resumo curto dizendo o que está no ar, o que caiu e o que precisa da minha atenção hoje, "
    "e deixando claro quando está tudo bem para eu não me preocupar à toa durante o dia."
)


class TestRefinadorFatiar(unittest.TestCase):
    def test_pedido_grande_vira_etapas_sem_gastar_ia(self):
        blocos = fatias.fatiar_offline(GRANDE)
        self.assertGreaterEqual(len(blocos), 2)
        self.assertLessEqual(len(blocos), fatias.MAX_BLOCOS)
        for i, b in enumerate(blocos, 1):
            self.assertEqual((b["index"], b["total"]), (i, len(blocos)))
            self.assertIn(f"BLOCO {i}/{len(blocos)}", b["prompt"])
            self.assertTrue(b["title"])
        # nada se perde: o texto original está todo coberto pelas etapas
        junto = " ".join(b["prompt"] for b in blocos)
        self.assertIn("relatório mensal", junto)
        self.assertIn("documentação", junto)

    def test_pedido_pequeno_ou_sem_acao_nao_e_fatiado(self):
        self.assertEqual(fatias.fatiar_offline("Crie uma tela nova."), [])
        self.assertEqual(fatias.fatiar_offline("texto " * 300), [])           # grande, mas sem ações distintas
        self.assertEqual(fatias.fatiar_offline(("Explique como funciona o login. " * 40)), [])

    def test_titulo_curto(self):
        self.assertEqual(fatias.titulo_curto("1. Criar a tela de relatório. Depois o resto"), "Criar a tela de relatório")
        self.assertLessEqual(len(fatias.titulo_curto("palavra " * 30)), 45)
        self.assertEqual(fatias.titulo_curto(""), "Etapa")


class TestPedidoVago(unittest.TestCase):
    def test_vago_vira_plano(self):
        for t in ("melhora o app", "arruma isso aí", "deixa melhor", "otimiza tudo"):
            self.assertTrue(fatias.pedido_vago(t), t)

    def test_com_algo_concreto_nao_e_vago(self):
        for t in ("melhora o login", "arruma o erro em app/main.py", "melhora a cor do botão", "otimiza o `parse`"):
            self.assertFalse(fatias.pedido_vago(t), t)

    def test_pergunta_conversa_e_pedido_longo_nao_sao_vagos(self):
        self.assertFalse(fatias.pedido_vago("como melhorar o app?"))
        self.assertTrue(fatias.pedido_vago("melhora o app", intencao="conversa"))   # o Arquiteto chama isso de conversa
        self.assertFalse(fatias.pedido_vago("melhora o app", intencao="consulta"))
        self.assertFalse(fatias.pedido_vago("oi, tudo bem"))
        self.assertFalse(fatias.pedido_vago("deixa pra lá"))
        self.assertFalse(fatias.pedido_vago("melhora " + "bastante " * 15))
        self.assertFalse(fatias.pedido_vago(""))


class TestSeletorPorFatia(unittest.TestCase):
    def setUp(self):
        self.chamadas = []

        def classify(p):
            return SimpleNamespace(tier="flash" if "simples" in p else "claude", complexity=2 if "simples" in p else 5)

        def escolher(tier, comp, risco="baixo", intent=None):
            self.chamadas.append((tier, comp, risco, intent))
            return SimpleNamespace(tier=tier, estimativa=comp * 4, motivo="ok", decisao="selecionado")

        self.c, self.e = classify, escolher

    def test_cada_fatia_recebe_o_ajudante_da_sua_complexidade(self):
        a = fatias.camada_da_fatia("tarefa simples", "neon", "baixo", "construir", classify=self.c, escolher=self.e)
        b = fatias.camada_da_fatia("arquitetura pesada", "neon", "baixo", "construir", classify=self.c, escolher=self.e)
        self.assertEqual((a["tier"], b["tier"]), ("flash", "claude"))
        self.assertLess(a["estimativa"], b["estimativa"])

    def test_construcao_nunca_roda_no_local(self):
        c = lambda p: SimpleNamespace(tier="local", complexity=1)
        e = lambda t, comp, risco="baixo", intent=None: SimpleNamespace(tier="local", estimativa=0, motivo="", decisao="selecionado")
        r = fatias.camada_da_fatia("x", "local", "baixo", "construir", classify=c, escolher=e)
        self.assertEqual(r["tier"], "neon")

    def test_orcamento_esgotado_para_a_fila(self):
        e = lambda t, comp, risco="baixo", intent=None: SimpleNamespace(tier="claude", estimativa=99, motivo="orçamento do dia esgotado", decisao="bloqueado")
        r = fatias.camada_da_fatia("x", "neon", "baixo", "construir", classify=self.c, escolher=e)
        self.assertTrue(r["bloqueado"])

    def test_rotulos_em_portugues(self):
        self.assertEqual(fatias.rotulo_ajudante("flash"), "rápido")
        self.assertEqual(fatias.rotulo_ajudante("claude"), "forte")
        self.assertEqual(fatias.rotulo_ajudante(None), "padrão")


class TestQAEntreFatias(unittest.TestCase):
    def test_passa(self):
        r = fatias.qa_da_fatia("/x", lambda d: {"ok": True, "checked": 3, "errors": []})
        self.assertEqual((r["ok"], r["verificados"], r["erros"]), (True, 3, []))

    def test_reprova_com_erro_de_sintaxe(self):
        r = fatias.qa_da_fatia("/x", lambda d: {"ok": False, "checked": 2, "errors": ["a.py: invalid syntax"]})
        self.assertFalse(r["ok"])
        self.assertIn("a.py", r["erros"][0])

    def test_testes_reprovados_barram_mas_projeto_sem_teste_nao(self):
        ok = lambda d: {"ok": True, "checked": 1, "errors": []}
        self.assertFalse(fatias.qa_da_fatia("/x", ok, lambda d: ("QA_ALERTA", "1 falhou"))["ok"])
        self.assertTrue(fatias.qa_da_fatia("/x", ok, lambda d: ("QA_PENDENTE_OU_ERRO", "sem testes"))["ok"])
        self.assertTrue(fatias.qa_da_fatia("/x", ok, lambda d: ("QA_OK", "5 testes"))["ok"])

    def test_falha_da_ferramenta_de_qa_nao_derruba_a_fila(self):
        def quebra(d):
            raise RuntimeError("git indisponível")
        self.assertTrue(fatias.qa_da_fatia("/x", quebra)["ok"])

    def test_testes_nao_rodam_se_a_sintaxe_ja_falhou(self):
        chamado = []
        fatias.qa_da_fatia("/x", lambda d: {"ok": False, "errors": ["e"]}, lambda d: chamado.append(1) or ("QA_OK", ""))
        self.assertEqual(chamado, [])


if __name__ == "__main__":
    unittest.main()
