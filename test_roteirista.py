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


TOPICS = ["a Lua sumisse", "a gente boceja", "pesa uma nuvem", "o celular sabe onde você está",
          "a IA escolhe a próxima palavra", "o foguete volta inteiro", "o oceano é salgado"]


def question(n, **extra):
    hook = f"Pergunta número {n} vai te surpreender agora."
    fala = hook + " " + ("Explicação curta com comparação do dia a dia e uma virada no fim. " * 6)[:400] + " E você, sabia disso?"
    item = {"pilar": ["Ciência", "Tecnologia e IA"][n % 2], "serie": "Como funciona", "pergunta": f"O que explica quando {TOPICS[n]}?",
            "titulo_short": f"O fenômeno {n} explicado", "gancho": hook, "fala": fala, "imagem": "Céu noturno visto de perto.",
            "afirmacoes": [{"texto": "Fato principal.", "fonte": "NASA, página de ciência"}]}
    item.update(extra)
    if "cenas" not in extra:
        words = item["fala"].split()
        cut = [0, len(words)//4, len(words)//2, 3*len(words)//4, len(words)]
        tipos = ["pergunta", "contador", "planeta", "comentario"]
        item["cenas"] = [{"fala": " ".join(words[cut[i]:cut[i+1]]), "destaque": f"Cena {i}", "visual": {"tipo": tipos[i]}}
                         for i in range(4)]
    return item


CURIOSO = {"titulo": "Explicações da semana", "objetivo": "Três pilares em perguntas curtas", "descricao": "Sete perguntas.",
           "perguntas": [question(n) for n in range(6)] + [question(6, pilar="Notícias globais")], "recomendacoes_usadas": []}


class Queue:
    """Respostas em ordem: dicionários viram JSON; textos vão como estão (busca na web)."""
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers.pop(0)
        text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        return FakeStream.__new__(FakeStream).__init__(None, [], **{}) or self.wrap(text)

    def wrap(self, text):
        stream = FakeStream.__new__(FakeStream)
        stream.message = types.SimpleNamespace(stop_reason="end_turn", content=[types.SimpleNamespace(type="text", text=text)])
        return stream


class CuriosidadesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = patch.object(server, "DATA", Path(tmp.name))
        override.start()
        self.addCleanup(override.stop)
        server.setup()

    def run_plan(self, answers, previous=(), news=False):
        queue = Queue(answers)
        module = types.ModuleType("anthropic")
        for name in ("AuthenticationError", "APIConnectionError", "APIStatusError"):
            setattr(module, name, type(name, (Exception,), {}))
        module.Anthropic = lambda **kw: types.SimpleNamespace(beta=types.SimpleNamespace(messages=queue))
        env = {"ANTHROPIC_API_KEY": "x", "CORTE_NOTICIAS": "1" if news else "0"}
        with patch.dict(sys.modules, {"anthropic": module}), patch.dict(roteirista_ia.os.environ, env):
            brief = episode.brief(dict(episode.CURIOSIDADES), list(previous), "2030-05-04")
            return roteirista_ia.plan(brief), queue

    def test_brief_rotates_topics_and_news_starts_off(self):
        first = episode.brief(dict(episode.CURIOSIDADES), [], "2030-05-04")
        self.assertEqual([t["pilar"] for t in first["mix"]], ["Ciência", "Tecnologia e IA"])
        self.assertIn("Mito ou verdade", first["mix"][0]["series"])
        with patch.dict(roteirista_ia.os.environ, {"CORTE_NOTICIAS": "1"}):
            self.assertEqual(len(episode.brief(dict(episode.CURIOSIDADES), [], "2030-05-04")["mix"]), 3)
        second = episode.brief(dict(episode.CURIOSIDADES), [{"theme": "x", "mix_topics": first["mix_topics"]}], "2030-05-11")
        self.assertFalse(set(first["mix_topics"]) & set(second["mix_topics"]))

    def test_plan_with_news_check_and_shorts(self):
        check = {"itens": [{"indice": n, "status": "confirmado", "nota": "ok", "links": ["https://nasa.gov"]} for n in range(7)]}
        result, queue = self.run_plan(["1. Notícia real da semana (NASA, 2030-05-01)", CURIOSO, check], news=True)
        self.assertEqual(len(queue.calls), 3)
        self.assertIn("web_search", json.dumps(queue.calls[0]["tools"]))
        self.assertIn("Notícia real da semana", queue.calls[1]["messages"][0]["content"])
        self.assertEqual(result["cuts"], list(range(7)))  # toda pergunta vira Short
        self.assertEqual(len(result["blocks"]), 7)
        self.assertEqual(result["blocks"][0]["type"], "narrado")
        self.assertEqual(result["blocks"][0]["claims"][0]["source"], "NASA, página de ciência")
        self.assertEqual(result["blocks"][1]["pillar"], "Tecnologia e IA")
        self.assertEqual(result["blocks"][1]["series"], "Como funciona")
        self.assertEqual(len(result["mix_topics"]), 3)
        self.assertEqual(result["contexto"]["checagem"]["itens"][0]["status"], "confirmado")
        self.assertNotIn("qualidade", result["contexto"])

    def test_quality_review_asks_for_one_fix(self):
        bad = {**CURIOSO, "perguntas": [question(0, gancho="Você sabia que isto tem muitas palavras demais para um gancho bom?")] + CURIOSO["perguntas"][1:]}
        check = {"itens": []}
        result, queue = self.run_plan(["", bad, CURIOSO, check], news=True)
        self.assertEqual(len(queue.calls), 4)
        fix = queue.calls[2]["messages"][-1]["content"]
        self.assertIn("gancho", fix)
        self.assertEqual(result["blocks"][0]["hook"], CURIOSO["perguntas"][0]["gancho"])
        self.assertIn("Sem notícias", result["contexto"]["aviso"])
        self.assertEqual(result["contexto"]["checagem"]["itens"][0]["status"], "duvidoso")

    def test_wrong_fact_is_rewritten_and_checked_again(self):
        wrong = {"itens": [{"indice": 2, "status": "errado", "nota": "O número certo é outro.", "links": []}]}
        fixed = {**CURIOSO, "titulo": "Semana corrigida"}
        ok = {"itens": [{"indice": n, "status": "confirmado", "nota": "ok", "links": []} for n in range(7)]}
        result, queue = self.run_plan([CURIOSO, wrong, fixed, ok])
        self.assertNotIn("tools", queue.calls[0])
        self.assertIn("O número certo é outro.", queue.calls[2]["messages"][-1]["content"])
        self.assertEqual(result["title"], "Semana corrigida")
        self.assertTrue(result["contexto"]["checagem"]["corrigida"])

    def test_repeated_question_is_flagged(self):
        previous = [{"theme": "x", "mix_topics": [], "blocks": [{"type": "narrado", "game": CURIOSO["perguntas"][1]["pergunta"]}]}]
        brief = episode.brief(dict(episode.CURIOSIDADES), previous, "2030-05-04")
        self.assertTrue(any("já foi usada" in p for p in roteirista_ia.review(CURIOSO, brief)))

    def test_review_never_accepts_a_speech_the_assembly_refuses(self):
        brief = episode.brief(dict(episode.CURIOSIDADES), [], "2030-05-04")
        for size, flagged in ((520, False), (521, True), (540, True)):
            item = CURIOSO["perguntas"][0]
            text = (item["fala"] + " Mais um detalhe." * 20)[:size].rstrip()
            text += "a" * (size - len(text))
            long = {**CURIOSO, "perguntas": [{**item, "fala": text}] + CURIOSO["perguntas"][1:]}
            self.assertEqual(any("caracteres" in p for p in roteirista_ia.review(long, brief)), flagged, size)
            if flagged:
                with self.assertRaises(ValueError):
                    roteirista_ia.from_curiosidades(brief, long)
            else:
                self.assertEqual(len(roteirista_ia.from_curiosidades(brief, long)["cuts"]), 7)

    def test_external_pauta_is_imported_with_one_short_per_question(self):
        import importar_pauta, weekly
        pid, count = importar_pauta.importar(Path(__file__).with_name("pautas") / "pauta-2026-12-19.json", "2026-12-19")
        self.assertEqual(count, 6)
        weekly.work(pid, "roteirista")
        detail = weekly.detail(pid)
        self.assertEqual(detail["phase"], "rendering")
        self.assertEqual(detail["spec"]["cuts"], list(range(6)))
        self.assertEqual(detail["spec"]["contexto"]["checagem"]["itens"][5]["status"], "confirmado")
        with self.assertRaises(SystemExit):
            importar_pauta.importar(Path(__file__).with_name("pautas") / "pauta-2026-12-19.json", "2026-12-19")
        self.assertEqual(len(detail["spec"]["blocks"][0]["scenes"]), 6)
        again, _ = importar_pauta.importar(Path(__file__).with_name("pautas") / "pauta-2026-12-19.json", "2026-12-19", replace=True)
        self.assertEqual(again, pid)
        self.assertEqual(weekly.detail(pid)["version"], 2)
        self.assertEqual(weekly.detail(pid)["phase"], "writing")

    def test_every_animation_draws_at_any_moment(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow só existe no ambiente de mídia")
        import cenas
        for kind in cenas.VISUAIS:
            for t in (0, .3, .7, 1):
                img = Image.new("RGB", (400, 400))
                cenas.DRAW[kind](img, ImageDraw.Draw(img), (0, 0, 380), {}, t, t*5, "#ffd166", "#fffaf0")
        self.assertEqual(set(cenas.DRAW), set(cenas.VISUAIS))

    def test_scene_timing_follows_the_reference_guide(self):
        import cenas
        scene = {"speech": "De carro, a viagem até a Lua levaria mais de cinco meses.", "destaque": "Mais de 5 meses",
                 "visual": {"tipo": "viagem"}}
        tl = cenas.timeline(scene, 1.0, 4.0, 1.0, 5.2, False, False)
        self.assertEqual(tl["words"][tl["key"]][0], "meses.")   # sem gatilho, vem do destaque
        tl = cenas.timeline({**scene, "gatilho": "viagem"}, 1.0, 4.0, 1.0, 5.2, False, False)
        self.assertEqual(tl["words"][tl["key"]][0], "viagem")
        self.assertEqual(tl["enter"], tl["words"][tl["key"]][1])
        # mergulho no preto: escurece no fim, preto na troca, clareia no começo da cena seguinte
        self.assertEqual(cenas.dip(3.0, tl), (1., False))
        self.assertEqual(cenas.dip(5.19, tl)[0], 0.)
        self.assertLess(cenas.dip(5.1, tl)[0], 1.)
        self.assertEqual(cenas.dip(1.01, tl)[0], 0.)
        self.assertLess(cenas.dip(1.2, tl)[0], 1.)
        first = cenas.timeline(scene, 0, 4.0, 0, 4.2, True, False)
        self.assertEqual(cenas.dip(.05, first), (1., False))
        bars = {"speech": "As missões Apolo fizeram o caminho em pouco mais de três dias.", "destaque": "Apolo",
                "visual": {"tipo": "comparacao", "itens": [{"rotulo": "Carro", "valor": 160}, {"rotulo": "Missões Apolo", "valor": 3}]}}
        items = cenas.timeline(bars, 0, 4, 0, 4.2, False, True)["items"]
        self.assertGreaterEqual(items[1]-items[0], .349)        # nunca duas entradas juntas

    def test_scene_frames_render_with_caption_and_dip(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow só existe no ambiente de mídia")
        import cenas
        scene = cenas.normalize([{"speech": "A Lua fica a trezentos e oitenta e quatro mil quilômetros.",
                                  "destaque": "384.400 km", "gatilho": "trezentos", "visual": {"tipo": "contador", "valor": 384400}}])[0]
        tl = cenas.timeline(scene, 0, 3, 0, 3.2, False, False)
        block = {"pillar": "Ciência", "game": "Lua"}
        for now in (0, .02, .5, 1.5, 3.0, 3.19):
            img = cenas.frame((360, 640), block, scene, now, tl, now/3.2, ("#16323a", "#f2d59a"))
            self.assertEqual(img.size, (360, 640))

    def test_without_key_the_package_waits_instead_of_using_a_template(self):
        brief = episode.brief(dict(episode.CURIOSIDADES), [], "2030-05-04")
        with patch.object(roteirista_ia, "client", side_effect=roteirista_ia.Unavailable("sem chave")):
            with self.assertRaises(RuntimeError):
                roteirista_ia.plan(brief)


if __name__ == "__main__":
    unittest.main()
