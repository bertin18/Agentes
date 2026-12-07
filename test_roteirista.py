import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import contexto
import episode
import roteirista_ia
import server


def spec(fmt="ritmos"):
    profile = dict(episode.CHANNEL)
    if fmt == "narrado":
        profile.update(format="narrado", catalog=[])
    return {"profile": profile, "previous": [], "week": "2030-05-04"}


RITMOS = {"titulo": "O tambor da floresta", "objetivo": "Alternar som forte e fraco",
          "jogos": ["Passo do elefante", "Pé de formiga", "Roda da floresta"],
          "abertura": "Oi! Hoje a floresta vai tocar com a gente.", "encerramento": "A floresta dormiu. Até a próxima!",
          "recomendacoes_usadas": ["Gancho nos primeiros 5 segundos, porque a retenção cai aos 25%."]}


class FakeStream:
    def __init__(self, answer, calls, **kwargs):
        calls.append(kwargs)
        self.message = types.SimpleNamespace(stop_reason="end_turn",
                                             content=[types.SimpleNamespace(type="text", text=json.dumps(answer))])

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get_final_message(self):
        return self.message


class RoteiristaTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = patch.object(server, "DATA", Path(tmp.name))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        with server.database() as db:
            db.execute("INSERT INTO settings VALUES('paperclip_company','c1')")

    def remote(self, path, method="GET", data=None, token=None):
        if path.endswith("/issues"):
            return [{"id": "m1", "identifier": "COR-7", "title": "Relatório semanal de métricas", "status": "done"},
                    {"id": "n1", "identifier": "COR-8", "title": "Pesquisa semanal de nichos rentáveis", "status": "in_progress"}]
        if path == "/issues/m1/comments":
            return [{"body": "ok"}, {"body": "Retenção cai aos 25%. Recomendo gancho nos primeiros 5 segundos. " * 5}]
        raise AssertionError(path)

    def fake_sdk(self, answer):
        calls = []
        module = types.ModuleType("anthropic")
        for name in ("AuthenticationError", "APIConnectionError", "APIStatusError"):
            setattr(module, name, type(name, (Exception,), {}))
        beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=lambda **kw: FakeStream(answer, calls, **kw)))
        module.Anthropic = lambda **kw: types.SimpleNamespace(beta=beta)
        return module, calls

    def test_sync_keeps_only_finished_reports(self):
        with patch.object(contexto.paperclip_bridge, "api", side_effect=self.remote):
            self.assertEqual(contexto.sync(), 1)
            self.assertEqual(contexto.sync(), 0)
        self.assertEqual(contexto.sources(contexto.latest()), ["Relatório de métricas COR-7"])
        self.assertIn("gancho", (server.DATA / "contexto" / "contexto.md").read_text(encoding="utf8"))

    def test_claude_plan_uses_context_and_records_it(self):
        module, calls = self.fake_sdk(RITMOS)
        with patch.dict(sys.modules, {"anthropic": module}), patch.dict(roteirista_ia.os.environ, {"ANTHROPIC_API_KEY": "x"}), \
             patch.object(contexto.paperclip_bridge, "api", side_effect=self.remote):
            result = roteirista_ia.plan(spec())
        self.assertEqual(calls[0]["model"], "claude-opus-5-5")
        self.assertIn("COR-7", calls[0]["messages"][0]["content"])
        self.assertEqual(result["title"], "O tambor da floresta")
        self.assertEqual(len(result["blocks"]), 13)
        self.assertTrue(result["blocks"][0]["speech"].startswith("Oi! Hoje a floresta"))
        self.assertEqual(result["blocks"][-1]["closing"], "A floresta dormiu. Até a próxima!")
        self.assertEqual(result["contexto"]["fontes"], ["Relatório de métricas COR-7"])
        self.assertEqual(len(result["contexto"]["aplicadas"]), 1)

    def test_narrated_plan(self):
        answer = {"titulo": "Por que a lua muda?", "objetivo": "Explicar as fases da lua", "referencia": "Observação do céu",
                  "blocos": [{"titulo": f"Parte {i}", "fala": "Texto da parte."} for i in range(6)], "cortes": [1, 4],
                  "recomendacoes_usadas": []}
        module, _ = self.fake_sdk(answer)
        with patch.dict(sys.modules, {"anthropic": module}), patch.dict(roteirista_ia.os.environ, {"ANTHROPIC_API_KEY": "x"}):
            result = roteirista_ia.plan(spec("narrado"))
        self.assertEqual(result["title"], "Por que a lua muda?")
        self.assertEqual(result["cuts"], [1, 4])
        self.assertEqual(len(result["blocks"]), 6)

    def test_falls_back_to_template_with_warning(self):
        with patch.object(roteirista_ia, "client", side_effect=roteirista_ia.Unavailable("sem chave")):
            result = roteirista_ia.plan(spec())
        self.assertEqual(result["contexto"]["modelo"], "molde local")
        self.assertIn("sem chave", result["contexto"]["aviso"])
        self.assertEqual(len(result["blocks"]), 13)

    def test_invalid_answer_falls_back(self):
        module, _ = self.fake_sdk({**RITMOS, "jogos": ["Só um"]})
        with patch.dict(sys.modules, {"anthropic": module}), patch.dict(roteirista_ia.os.environ, {"ANTHROPIC_API_KEY": "x"}):
            result = roteirista_ia.plan(spec())
        self.assertEqual(result["contexto"]["modelo"], "molde local")


if __name__ == "__main__":
    unittest.main()
