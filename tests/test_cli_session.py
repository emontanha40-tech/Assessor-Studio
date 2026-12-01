import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import cli_session

FAKE = str(Path(__file__).resolve().parent / "fake_claude.py")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.log = base / "calls.jsonl"
        self.store = cli_session.SessionStore(base / "s.db")
        self.cwd = base / "proj"
        self.cwd.mkdir()
        env = {"STUDIO_CLAUDE_BIN": FAKE, "FAKE_LOG": str(self.log), "FAKE_MODE": "ok", "STUDIO_AGENT_ENV_EXTRA": "FAKE_*"}
        self.env = patch.dict(os.environ, env)
        self.env.start()
        self.gap = patch.object(cli_session, "PROGRESS_MIN_GAP_S", 0.0)
        self.gap.start()

    def tearDown(self):
        self.gap.stop()
        self.env.stop()
        self.tmp.cleanup()

    def calls(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def run_it(self, prompt="faça X", project="Proj", timeout=20, progress=None, user="admin"):
        return cli_session.run(prompt, self.cwd, user, project, timeout, progress, self.store)


class TestConversaContinua(Base):
    def test_primeira_chamada_envia_estilo_e_prompt_pela_entrada(self):
        r = self.run_it("faça X")
        self.assertTrue(r.ok, r.error_detail)
        c = self.calls()[0]
        self.assertEqual(c["prompt"], "faça X")  # vai pela entrada padrão, não pelos argumentos
        self.assertNotIn("faça X", c["args"])
        self.assertIsNone(c["resume"])
        i = c["args"].index("--append-system-prompt")
        self.assertIn("português do Brasil", c["args"][i + 1])
        self.assertIn("ANTES de ações com efeito fora", c["args"][i + 1])
        self.assertIn("stream-json", c["args"])

    def test_segunda_mensagem_retoma_a_sessao(self):
        a = self.run_it("primeira")
        b = self.run_it("segunda")
        self.assertTrue(b.resumed)
        self.assertEqual(self.calls()[1]["resume"], a.session_id)
        self.assertIn("retomada", b.text)

    def test_projeto_ou_pasta_diferente_nao_compartilha_sessao(self):
        self.run_it("a", project="A")
        self.run_it("b", project="B")
        self.assertIsNone(self.calls()[1]["resume"])
        outra = Path(self.tmp.name) / "outra"
        outra.mkdir()
        cli_session.run("c", outra, "admin", "A", 20, None, self.store)
        self.assertIsNone(self.calls()[2]["resume"])

    def test_usuarios_diferentes_nao_compartilham(self):
        self.run_it("a", user="admin")
        self.run_it("b", user="esposa")
        self.assertIsNone(self.calls()[1]["resume"])

    def test_retomada_falha_recomeca_com_sessao_nova(self):
        self.run_it("a")
        os.environ["FAKE_MODE"] = "resume_fail"
        r = self.run_it("b")
        self.assertTrue(r.ok)
        cs = self.calls()
        self.assertIsNotNone(cs[1]["resume"])  # tentou retomar
        self.assertIsNone(cs[2]["resume"])  # recomeçou do zero
        self.assertEqual(len(cs), 3)

    def test_limpar_contexto_esquece_a_sessao(self):
        self.run_it("a", project="Proj")
        self.assertEqual(self.store.forget_project("admin", "Proj"), 1)
        self.run_it("b", project="Proj")
        self.assertIsNone(self.calls()[1]["resume"])


class TestProgressoEErros(Base):
    def test_progresso_em_portugues_e_sem_segredo(self):
        vistos = []
        self.run_it(progress=vistos.append)
        self.assertIn("Lendo app/main.py", vistos)
        self.assertIn("Editando app/main.py", vistos)
        self.assertTrue(any(v.startswith("Vou ler o arquivo") for v in vistos))
        bash = next(v for v in vistos if v.startswith("Rodando"))
        self.assertEqual(bash, "Rodando os testes")            # frase em português, nunca o comando cru
        self.assertFalse(any("abc123456789" in v for v in vistos))

    def test_limite_de_frequencia_do_progresso(self):
        vistos = []
        with patch.object(cli_session, "PROGRESS_MIN_GAP_S", 60.0):
            self.run_it(progress=vistos.append)
        self.assertEqual(len(vistos), 1)

    def test_falha_de_progresso_nao_derruba_a_tarefa(self):
        def ruim(_):
            raise RuntimeError("tela fechada")
        self.assertTrue(self.run_it(progress=ruim).ok)

    def test_sem_login(self):
        os.environ["FAKE_MODE"] = "auth"
        r = self.run_it()
        self.assertFalse(r.ok)
        self.assertEqual(r.error_type, "auth")

    def test_estouro_de_tempo_nao_refaz(self):
        os.environ["FAKE_MODE"] = "timeout"
        with patch.object(cli_session, "IDLE_MIN_S", 0):
            r = self.run_it(timeout=1)
        self.assertEqual(r.error_type, "timeout")
        self.assertEqual(len(self.calls()), 1)

    def test_cli_ausente(self):
        os.environ["STUDIO_CLAUDE_BIN"] = "/nao/existe/claude"
        self.assertEqual(self.run_it().error_type, "not_installed")

    def test_custo_e_duracao_registrados(self):
        r = self.run_it()
        self.assertEqual(r.cost_usd, 0.0123)
        self.assertGreaterEqual(r.duration_s, 0)


class TestArmazenamento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.st = cli_session.SessionStore(Path(self.tmp.name) / "s.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_expira_pelo_tempo(self):
        k = self.st.make_key("admin", "P", "/x")
        self.st.save(k, "abc", now=1000)
        self.assertEqual(self.st.get(k, now=1000 + 3600), "abc")
        self.assertIsNone(self.st.get(k, now=1000 + cli_session.SESSION_TTL_H * 3600 + 5))

    def test_expira_por_numero_de_turnos(self):
        k = self.st.make_key("admin", "P", "/x")
        with patch.object(cli_session, "SESSION_MAX_TURNS", 3):
            for i in range(3):
                self.st.save(k, "abc", now=1000 + i)
            self.assertIsNone(self.st.get(k, now=1010))

    def test_chave_nao_expoe_o_caminho(self):
        self.assertNotIn("/home/", self.st.make_key("admin", "P", "/home/ubuntu/segredo"))


class TestTraducaoDeComandos(unittest.TestCase):
    def test_comandos_viram_frases_em_portugues(self):
        t = cli_session.traduzir_comando
        casos = {
            "python3 -m unittest discover -s tests": "Rodando os testes",
            "npm test": "Rodando os testes",
            "python3 -m py_compile app/main.py": "Conferindo a sintaxe",
            "git status --short": "Conferindo as mudanças",
            "git -C /x/y diff": "Conferindo as mudanças",
            "git add -A": "Preparando as mudanças",
            "git commit -m x": "Salvando um ponto no histórico",
            "git push origin main": "Enviando ao GitHub",
            "cd /home/ubuntu/workspaces/Projetos/P && ls -la": "Lendo o projeto",
            "mkdir novo": "Criando uma pasta",
            "rm arquivo": "Apagando arquivos",
            "curl -s https://x.com": "Acessando a internet",
            "sudo systemctl restart app": "Mexendo em um serviço",
            "pip install requests": "Instalando pacotes",
            "python3 script.py": "Rodando um programa",
            "comando-desconhecido --x": "Rodando um comando",
            "": "Rodando um comando",
        }
        for cmd, esperado in casos.items():
            self.assertEqual(t(cmd), esperado, cmd)

    def test_nunca_mostra_caminho_nem_segredo(self):
        for cmd in ("cat /home/ubuntu/.ssh/id_rsa", "curl -H 'Authorization: Bearer sk-abc123456789' https://x"):
            frase = cli_session.traduzir_comando(cmd)
            self.assertNotIn("/home", frase)
            self.assertNotIn("abc123456789", frase)


class TestTextoAoVivo(Base):
    def rodar_com_texto(self, extra_env=None):
        vistos = []
        tok = cli_session.TEXT_CB.set(vistos.append)
        try:
            with patch.object(cli_session, "TEXT_MIN_GAP_S", 0.0), patch.dict(os.environ, extra_env or {}):
                cli_session._CAPS.clear()
                r = self.run_it()
        finally:
            cli_session.TEXT_CB.reset(tok)
        return r, vistos

    def test_texto_chega_aos_poucos_e_o_resultado_final_continua_o_mesmo(self):
        r, vistos = self.rodar_com_texto()
        self.assertTrue(r.ok)
        self.assertEqual(vistos[0], "Olá, ")
        self.assertEqual(vistos[-1], "Olá, tudo bem! ---VOZ--- oi")       # acumulado, na ordem
        self.assertEqual(sorted(vistos, key=len), vistos)                  # só cresce
        self.assertIn("--include-partial-messages", self.calls()[0]["args"])
        self.assertIn("Feito.", r.text)                                    # o texto final vem do resultado, não do fluxo parcial

    def test_sem_callback_nao_pede_o_texto_parcial(self):
        self.run_it()
        self.assertNotIn("--include-partial-messages", self.calls()[0]["args"])

    def test_desligado_por_variavel_ou_cli_antigo(self):
        r, vistos = self.rodar_com_texto({"STUDIO_STREAM_TEXTO": "0"})
        self.assertEqual(vistos, [])
        self.assertNotIn("--include-partial-messages", self.calls()[0]["args"])
        r2, vistos2 = self.rodar_com_texto({"FAKE_HELP_PARCIAL": "0"})      # CLI que não conhece o recurso
        self.assertTrue(r2.ok)
        self.assertEqual(vistos2, [])

    def test_texto_ao_vivo_nunca_mostra_segredo(self):
        vistos = []
        tok = cli_session.TEXT_CB.set(vistos.append)
        try:
            with patch.object(cli_session, "TEXT_MIN_GAP_S", 0.0):
                cli_session._CAPS.clear()
                self.run_it()
        finally:
            cli_session.TEXT_CB.reset(tok)
        self.assertTrue(all("abc123456789" not in v for v in vistos))


class TestDescricoes(unittest.TestCase):
    def ev(self, name, inp):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}

    def test_traducoes(self):
        d = cli_session.describe_event
        self.assertEqual(d(self.ev("Write", {"file_path": "a.py"})), ["Criando a.py"])
        self.assertEqual(d(self.ev("Grep", {})), ["Procurando no projeto"])
        self.assertEqual(d(self.ev("WebSearch", {})), ["Pesquisando na internet"])
        self.assertEqual(d(self.ev("Task", {})), ["Chamando um ajudante"])
        self.assertEqual(d(self.ev("Bash", {"command": "   "})), ["Rodando um comando"])
        self.assertEqual(d(self.ev("Bash", {"command": "cd /home/u/p && wc -l app/main.py"})), ["Lendo o projeto"])
        self.assertEqual(d(self.ev("Coisa", {})), ["Usando uma ferramenta"])
        self.assertEqual(d(self.ev("mcp__x__y", {})), ["Consultando uma ferramenta externa"])
        self.assertEqual(d({"type": "user"}), [])

    def test_caminho_longo_e_encurtado(self):
        out = cli_session.describe_event(self.ev("Read", {"file_path": "/a/" * 40 + "x.py"}))[0]
        self.assertLess(len(out), 60)
        self.assertTrue(out.endswith("x.py"))

    def test_com_a_sessao_ligada_todo_pedido_automatico_vai_ao_claude(self):
        self.assertTrue(cli_session.wants("auto", "claude"))
        self.assertTrue(cli_session.wants("claude", None))
        self.assertTrue(cli_session.wants("auto", "flash"))      # antes caía no roteador de custo (local, Gemini…) e levava minutos
        self.assertTrue(cli_session.wants("auto", "local"))
        self.assertFalse(cli_session.wants("gemini", "claude"))   # quem escolhe outro motor de propósito continua com ele
        with patch.dict(os.environ, {"STUDIO_SESSION_TIERS": "claude"}):
            self.assertTrue(cli_session.wants("auto", "claude"))
            self.assertFalse(cli_session.wants("auto", "flash"))  # volta ao desenho antigo
        os.environ.pop("STUDIO_SESSION_MODE", None)
        self.assertFalse(cli_session.enabled())


if __name__ == "__main__":
    unittest.main()
