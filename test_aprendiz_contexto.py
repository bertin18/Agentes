import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import aprendiz_contexto
import contexto
import server


def ficha(vid, views, gancho="pergunta", formato="lista", padroes=("Abrir com uma pergunta direta.",)):
    return {
        "video_id": vid, "url": "https://example.com/" + vid, "nicho": "games",
        "metricas": {"views": views, "likes": 1, "comentarios": 1, "compartilhamentos": 1},
        "medidas": {"duracao_s": 40.0, "cortes_total": 10, "cortes_por_minuto": 15.0, "duracao_media_plano_s": 4.0,
                    "primeiro_corte_s": 1.5, "palavras_por_minuto": 160.0, "tem_fala": True},
        "analise": {"tema": "x", "publico_alvo": "y",
                    "gancho": {"fala": "", "texto_na_tela": "", "visual": "", "tipo": gancho, "por_que_prende": "Prende " + vid},
                    "estrutura": {"formato": formato, "etapas": [], "tem_payoff_no_final": True, "loop": False},
                    "texto_na_tela": {"presente": True, "uso": "frases_chave", "observacao": ""},
                    "audio": {"tipo": "fala_direta", "musica_ou_som": "", "tom_da_fala": ""},
                    "enquadramento": "", "emocao_principal": "", "cta": "", "por_que_funciona": [],
                    "padroes_reutilizaveis": list(padroes), "confianca": "alta", "limitacoes": ""},
    }


class AprendizContextoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "aprendiz.sqlite"
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE fichas (video_id TEXT PRIMARY KEY, ficha TEXT, modelo TEXT, revisao TEXT)")
        rows = [("a", ficha("a", 100, padroes=["Padrão do menos visto."]), "claude-haiku-5-5", None),
                ("b", ficha("b", 900, gancho="curiosidade_aberta", formato="reacao", padroes=["Padrão do mais visto."]), "claude-haiku-5-5", "ok"),
                ("c", ficha("c", 5000, padroes=["Padrão de ficha errada."]), "claude-haiku-5-5", "erro"),
                ("d", ficha("d", 9000, padroes=["Padrão simulado."]), "simulado", None)]
        con.executemany("INSERT INTO fichas VALUES(?,?,?,?)", [(v, json.dumps(f), m, r) for v, f, m, r in rows])
        con.execute("INSERT INTO fichas VALUES('e','{quebrado','claude-haiku-5-5',NULL)")
        con.commit()
        con.close()
        self.env = patch.dict(os.environ, {"CORTE_APRENDIZ_DB": str(self.db)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_skips_wrong_simulated_and_broken_and_orders_by_views(self):
        self.assertEqual([f["video_id"] for f in aprendiz_contexto.fichas()], ["b", "a"])

    def test_summary_talks_about_structure(self):
        item = aprendiz_contexto.latest()
        self.assertEqual(item["label"], "2 vídeos")
        body = item["body"]
        self.assertIn("curiosidade aberta (1/2)", body)
        self.assertIn("reação (1/2)", body)
        self.assertIn("40,0 s", body)
        self.assertLess(body.index("Padrão do mais visto."), body.index("Padrão do menos visto."))
        self.assertNotIn("ficha errada", body)
        self.assertNotIn("simulado", body)
        self.assertIn("Não copie", body)

    def test_missing_database_means_no_context(self):
        with patch.dict(os.environ, {"CORTE_APRENDIZ_DB": str(Path(self.tmp.name) / "nada.sqlite")}):
            self.assertIsNone(aprendiz_contexto.latest())

    def test_contexto_includes_aprendiz_for_the_writer(self):
        with tempfile.TemporaryDirectory() as data, patch.object(server, "DATA", Path(data)):
            server.setup()
            ctx = contexto.latest()
        self.assertEqual(contexto.sources(ctx), ["Padrões de vídeos virais (aprendiz) 2 vídeos"])
        self.assertIn("Padrões de vídeos virais (aprendiz)", contexto.prompt_text(ctx))


class NichosTest(unittest.TestCase):
    def test_new_niche_comes_first_and_old_niche_keeps_accumulating(self):
        games = [dict(ficha(f"g{i}", 1000 + i, padroes=[f"Padrão de games {i}."]), nicho="games") for i in range(30)]
        ciencia = [dict(ficha(f"c{i}", 10 + i, padroes=[f"Padrão de ciência {i}."]), nicho="ciencia e tecnologia") for i in range(5)]
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "a.sqlite"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE fichas (video_id TEXT PRIMARY KEY, ficha TEXT, modelo TEXT, revisao TEXT)")
            con.executemany("INSERT INTO fichas VALUES(?,?,?,NULL)", [(f["video_id"], json.dumps(f), "claude-haiku-5-5") for f in games + ciencia])
            con.commit(); con.close()
            with patch.dict(os.environ, {"CORTE_APRENDIZ_DB": str(db)}):
                items = aprendiz_contexto.fichas()
                body = aprendiz_contexto.latest()["body"]
        nichos = [f["nicho"] for f in items]
        self.assertEqual(nichos.count("games"), aprendiz_contexto.POR_NICHO)
        self.assertEqual(nichos.count("ciencia e tecnologia"), 5)
        self.assertLess(body.index("Padrão de ciência 4."), body.index("Padrão de games 29."))
        self.assertIn("Nicho do canal: ciencia e tecnologia", body)

    def test_channel_niche_keeps_more_fichas_than_other_niches(self):
        ciencia = [dict(ficha(f"c{i}", 10 + i), nicho="ciencia e tecnologia") for i in range(50)]
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "a.sqlite"
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE fichas (video_id TEXT PRIMARY KEY, ficha TEXT, modelo TEXT, revisao TEXT)")
            con.executemany("INSERT INTO fichas VALUES(?,?,?,NULL)", [(f["video_id"], json.dumps(f), "claude-haiku-5-5") for f in ciencia])
            con.commit(); con.close()
            with patch.dict(os.environ, {"CORTE_APRENDIZ_DB": str(db)}):
                items = aprendiz_contexto.fichas()
        self.assertEqual(len(items), aprendiz_contexto.POR_NICHO_CANAL)


if __name__ == "__main__":
    unittest.main()
