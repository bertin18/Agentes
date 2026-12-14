import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch

import server
import weekly
import youtube_publish as yt


class WeeklyTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override=patch.object(server,"DATA",Path(self.tmp.name))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        import roteirista_ia
        offline=patch.object(roteirista_ia,"client",side_effect=roteirista_ia.Unavailable("teste sem rede"))
        offline.start()
        self.addCleanup(offline.stop)
        self.now=datetime(2030,5,1,9,tzinfo=weekly.ZONE)
        self.pid=weekly.create_due(1,self.now)

    def row(self,kind="corte1"):
        with server.database() as db:
            return dict(db.execute("""SELECT x.*,p.channel,c.destination,c.private_ok FROM pieces x JOIN packages p ON p.id=x.package
                JOIN channels c ON c.id=p.channel WHERE package=? AND kind=?""",(self.pid,kind)).fetchone())

    def prepare(self):
        weekly.work(self.pid,"roteirista")
        p=weekly.detail(self.pid)
        folder=weekly.directory(self.pid,1)
        (folder/"capa.jpg").write_bytes(b"cover")
        outputs={}
        for i,kind in enumerate(weekly.NAMES):
            path=folder/(kind+".mp4")
            path.write_bytes(kind.encode())
            outputs[kind]={"file":path.name,"sha256":weekly.fingerprint(path),"seconds":540 if i==0 else 35,
                "width":1280 if i==0 else 720,"height":720 if i==0 else 1280,"peak":.7,
                "start":0 if not i else 35*i,"indices":list(range(13)) if not i else [p["spec"]["cuts"][i-1]]}
        manifest={"outputs":outputs,"specHash":weekly.episode.digest(p["spec"]),"coverHash":weekly.fingerprint(folder/"capa.jpg")}
        (folder/"manifest.json").write_text(json.dumps(manifest),encoding="utf8")
        with server.database() as db:
            db.execute("UPDATE packages SET phase='checking' WHERE id=?",(self.pid,))
        weekly.work(self.pid,"coordenador")
        self.assertEqual(weekly.detail(self.pid)["phase"],"review")

    def decision(self,kind="corte1",mode="private",hold=False,**options):
        p=self.row(kind)
        choice={k:p[k] for k in ("kind","title","description","slot","hash")}
        weekly.action(self.pid,"review",{"version":1,"mode":mode,"destination":"UC-test",
            "pieces":[{**choice,"hold":hold,**options}]})

    def connect(self):
        with server.database() as db:
            db.execute("UPDATE channels SET destination='UC-test' WHERE id=1")

    def test_calendar_dedup_writer_and_recovery(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids=list(pool.map(lambda _: weekly.create_due(1,self.now),range(6)))
        self.assertEqual(set(ids),{self.pid})
        with server.database() as db:
            db.execute("UPDATE packages SET claim='dead',touched=0")
            weekly.recover(db)
        weekly.work(self.pid,"roteirista")
        self.assertEqual(len(weekly.detail(self.pid)["spec"]["blocks"]),13)
        server.setup()
        later=weekly.create_due(1,self.now+timedelta(days=7))
        self.assertNotEqual(weekly.detail(self.pid)["spec"]["theme"],weekly.detail(later)["spec"]["theme"])

    def test_narrated_profile_and_reference_needed(self):
        profile={"active":True,"format":"narrado","name":"História","catalog":[]}
        channel=weekly.profile_action(profile)["id"]
        with self.assertRaisesRegex(server.Problem,"referência"):
            weekly.create_due(channel,self.now)
        source={"title":"Uma viagem","reference":"Acervo próprio","goal":"Conhecer a rota","cuts":[0,2],
                "blocks":[{"heading":str(i),"speech":"Uma explicação"} for i in range(3)]}
        weekly.profile_action({**profile,"id":channel,"catalog":[source]})
        ident=weekly.create_due(channel,self.now)
        weekly.work(ident,"roteirista")
        self.assertFalse(weekly.detail(ident)["spec"]["profile"]["kids"])
        self.assertEqual(weekly.detail(ident)["spec"]["reference"],"Acervo próprio")
        with self.assertRaisesRegex(server.Problem,"referência"):
            weekly.create_due(channel,self.now+timedelta(days=8))

    def test_explainer_profile_needs_writer_and_titles_each_short(self):
        channel=weekly.profile_action({"active":True,"format":"curiosidades"})["id"]
        with server.database() as db:
            profile=json.loads(db.execute("SELECT profile FROM channels WHERE id=?",(channel,)).fetchone()[0])
        self.assertEqual(profile["format"],"curiosidades")
        self.assertFalse(profile["kids"])
        ident=weekly.create_due(channel,self.now)
        self.assertEqual([t["pilar"] for t in weekly.detail(ident)["spec"]["mix"]],["Ciência","Tecnologia e IA"])
        weekly.work(ident,"roteirista")
        detail=weekly.detail(ident)
        self.assertEqual(detail["phase"],"failed_writing")
        self.assertIn("Roteirista de curiosidades",detail["error"])
        block=lambda q,src:{"type":"narrado","game":q,"short_title":q+" explicado","speech":"x","claims":[{"text":"t","source":src}]}
        spec={"title":"Semana","goal":"Fio","description":"Descrição da semana.","profile":profile,
              "blocks":[block("Por que bocejamos?","Fiocruz"),block("E se a Lua sumisse?","NASA")]}
        title,desc=weekly.piece_text(spec,"corte1",[1])
        self.assertEqual(title,"E se a Lua sumisse? explicado")
        self.assertIn("Fontes: NASA",desc)
        self.assertIn("#shorts",desc)
        title,desc=weekly.piece_text(spec,"episodio",[0,1])
        self.assertEqual(title,"Semana")
        self.assertIn("2. E se a Lua sumisse?",desc)
        self.assertIn("Fiocruz; NASA",desc)

    def test_revision_retains_unaffected_cut_and_rejects_stale_review(self):
        self.prepare()
        self.decision("corte2",hold=True)
        weekly.action(self.pid,"revise",{"version":1,"block":2,"speech":"Vamos bater palmas.","pause":2})
        self.assertEqual(self.row("episodio")["status"],"adjustment")
        self.assertEqual(self.row("corte1")["status"],"adjustment")
        self.assertEqual(self.row("corte2")["status"],"held")
        with self.assertRaisesRegex(server.Problem,"versão"):
            self.decision()
        self.assertEqual(self.row("corte2")["version"],1)

    def test_full_rebuild_without_edits_keeps_script(self):
        self.prepare()
        with server.database() as db:
            before=json.loads(db.execute("SELECT spec FROM packages WHERE id=?",(self.pid,)).fetchone()[0])
        weekly.action(self.pid,"revise",{"version":1,"edits":[],"note":"Quero ver com capa e legenda."})
        with server.database() as db:
            p=db.execute("SELECT * FROM packages WHERE id=?",(self.pid,)).fetchone()
            body=db.execute("SELECT body FROM package_requests WHERE package=?",(self.pid,)).fetchone()[0]
        self.assertEqual((p["version"],p["phase"]),(2,"writing"))
        self.assertEqual(json.loads(p["spec"])["blocks"],before["blocks"])
        self.assertEqual(body,"Quero ver com capa e legenda.")
        for kind in ("episodio","corte1","corte2"):
            self.assertEqual(self.row(kind)["status"],"adjustment")

    def test_owner_request_is_applied_by_editing_ai(self):
        import editor_ia
        self.prepare()
        weekly.action(self.pid,"revise",{"version":1,"edits":[],"note":"Voz infantil, mostrar o som e criar um personagem."})
        answer={"resumo":"Voz mais leve e o Tico apresenta.","mudancas":["Tom da voz +5","Personagem Tico"],
                "nao_possivel":["Voz de criança real"],
                "episodio":{"voz":{"tom":12,"velocidade":1.1},"personagem":{"nome":"Tico","cor":"#ffaa00"}},
                "rodadas":[{"indice":0,"speech":"Oi! Eu sou o Tico!","guia":2,"nomes":True,"bpm":300},{"indice":99,"speech":"x"}]}
        with patch.object(editor_ia,"ask",return_value=answer) as ask:
            weekly.work(self.pid,"roteirista")
        self.assertIn("Voz infantil",ask.call_args[0][0])
        p=weekly.detail(self.pid)
        spec=p["spec"]
        self.assertEqual(p["phase"],"rendering")
        self.assertEqual(spec["voz"],{"tom":7.0,"velocidade":1.1})
        self.assertEqual(spec["personagem"]["nome"],"Tico")
        self.assertEqual((spec["blocks"][0]["speech"],spec["blocks"][0]["guia"],spec["blocks"][0]["nomes"],spec["blocks"][0]["bpm"]),
                         ("Oi! Eu sou o Tico!",.6,True,130))
        self.assertNotIn("pedido_ia",spec)
        edit=spec["edicoes_ia"][-1]
        self.assertEqual((edit["versao"],edit["mudancas"],edit["nao_possivel"]),(2,["Tom da voz +5","Personagem Tico"],["Voz de criança real"]))

    def test_editing_ai_retries_when_video_would_be_too_long(self):
        import editor_ia
        self.prepare()
        spec=weekly.detail(self.pid)["spec"]
        long={"resumo":"Mais falas.","rodadas":[{"indice":i,"speech":"Muito bem, "*30} for i in range(len(spec["blocks"]))]}
        fine={"resumo":"Abertura nova.","rodadas":[{"indice":0,"speech":"Oi, turma!"}]}
        with patch.object(editor_ia,"ask",side_effect=[long,fine]) as ask:
            spec=editor_ia.apply(spec,"Mais falas.",2)
        self.assertEqual(ask.call_count,2)
        self.assertIn("não coube no tempo",ask.call_args[0][0])
        self.assertEqual(spec["blocks"][0]["speech"],"Oi, turma!")
        self.assertTrue(spec["blocks"][1]["speech"]!="Muito bem, "*30)
        with patch.object(editor_ia,"ask",side_effect=[long,long]):
            with self.assertRaisesRegex(editor_ia.EditorError,"fora do tempo"):
                editor_ia.apply(spec,"Mais falas.",3)

    def test_editing_ai_failure_stops_before_rendering(self):
        import editor_ia
        self.prepare()
        weekly.action(self.pid,"revise",{"version":1,"edits":[],"note":"Mais animado."})
        with patch.object(editor_ia,"ask",side_effect=editor_ia.EditorError("sem login")):
            weekly.work(self.pid,"roteirista")
        p=weekly.detail(self.pid)
        self.assertEqual(p["phase"],"failed_writing")
        self.assertIn("IA de edição: sem login",p["error"])
        self.assertEqual(p["spec"]["pedido_ia"],"Mais animado.")

    def test_cover_choice_updates_manifest_until_approval(self):
        self.prepare()
        folder=weekly.directory(self.pid,1)
        manifest=json.loads((folder/"manifest.json").read_text(encoding="utf8"))
        covers=[]
        for n in (1,2,3):
            (folder/f"capa-{n}.jpg").write_bytes(f"capa {n}".encode())
            covers.append({"file":f"capa-{n}.jpg","sha256":weekly.fingerprint(folder/f"capa-{n}.jpg")})
        manifest.update(covers=covers,coverChoice=1)
        (folder/"manifest.json").write_text(json.dumps(manifest),encoding="utf8")
        weekly.action(self.pid,"cover",{"version":1,"choice":3})
        chosen=weekly.detail(self.pid)["manifest"]
        self.assertEqual(chosen["coverChoice"],3)
        self.assertEqual((folder/"capa.jpg").read_bytes(),b"capa 3")
        self.assertEqual(chosen["coverHash"],weekly.fingerprint(folder/"capa.jpg"))
        with self.assertRaisesRegex(server.Problem,"capas"):
            weekly.action(self.pid,"cover",{"version":1,"choice":4})
        with server.database() as db:
            db.execute("UPDATE pieces SET status='approved' WHERE package=? AND kind='episodio'",(self.pid,))
        with self.assertRaisesRegex(server.Problem,"aprovado"):
            weekly.action(self.pid,"cover",{"version":1,"choice":2})

    def test_agenda_uses_metrics_only_with_enough_data(self):
        with server.database() as db:
            plan,reason=weekly.agenda_plan(db,1)
        self.assertEqual(plan,{})
        self.assertIn("0 de 3",reason)
        with server.database() as db:
            for n,(slot,views) in enumerate([("2030-05-04T10:00:00-03:00",50),("2030-05-11T10:00:00-03:00",60),("2030-05-19T16:00:00-03:00",400)]):
                ident=db.execute("INSERT INTO packages(channel,week,job,phase) VALUES(1,?,?,'review')",(f"2031-01-0{n+1}",9000+n)).lastrowid
                db.execute("INSERT INTO pieces(package,kind,version,status,slot,metrics) VALUES(?,'episodio',1,'published',?,?)",
                           (ident,slot,json.dumps({"7":{"totals":[[views,10,60]]}})))
            plan,reason=weekly.agenda_plan(db,1)
        self.assertEqual(plan["episodio"],(1,16))
        self.assertIn("domingo às 16h",reason)
        self.assertEqual(weekly.weekly_slot("2031-02-01","episodio",plan),"2031-02-02T16:00:00-03:00")

    def test_one_short_per_question_spreads_over_the_week(self):
        spec={"cuts":list(range(6))}
        self.assertEqual(weekly.piece_names(spec),("episodio","corte1","corte2","corte3","corte4","corte5","corte6"))
        days=[weekly.weekly_slot("2031-02-01","corte"+str(n),None,6)[:13] for n in range(1,7)]
        self.assertEqual(days,["2031-02-0"+str(d)+"T10" for d in range(2,8)])
        self.assertEqual(weekly.weekly_slot("2031-02-01","episodio",None,6),"2031-02-01T10:00:00-03:00")
        self.assertEqual(weekly.weekly_slot("2031-02-01","corte2"),"2031-02-06T10:00:00-03:00")

    def test_factory_follows_package_through_stations(self):
        board=weekly.factory()
        self.assertEqual(board["package"]["id"],self.pid)
        states={s["key"]:s["state"] for s in board["stations"]}
        self.assertEqual(states["pauta"],"done")
        self.assertEqual(states["roteiro"],"working")
        self.assertEqual(states["agenda"],"queue")
        self.prepare()
        states={s["key"]:s["state"] for s in weekly.factory()["stations"]}
        self.assertEqual(states["checagem"],"done")
        self.assertEqual(states["aprovacao"],"waiting")

    def test_batch_revision_records_owner_requests(self):
        self.prepare()
        weekly.action(self.pid,"note",{"version":1,"note":"Mais música, menos fala."})
        with self.assertRaisesRegex(server.Problem,"andamento"):
            weekly.action(self.pid,"revise",{"version":1,"edits":[{"block":1,"speech":"Oi","pause":1,"bpm":200}]})
        weekly.action(self.pid,"revise",{"version":1,"note":"Abertura mais animada.","edits":[
            {"block":0,"speech":"Olá! Vamos cantar?","pause":1,"note":"Mais curta."},
            {"block":3,"speech":"Todo mundo!","pause":1.5,"bpm":120,"song":["Um!","Dois,","Três!","Vamos!"]}]})
        detail=weekly.detail(self.pid)
        self.assertEqual(detail["version"],2)
        self.assertEqual(detail["spec"]["blocks"][3]["bpm"],120)
        self.assertEqual(detail["spec"]["blocks"][3]["song"],["Um!","Dois,","Três!","Vamos!"])
        self.assertEqual([(r["block"],r["body"]) for r in detail["requests"]],
                         [(0,"Mais curta."),(None,"Abertura mais animada."),(None,"Mais música, menos fala.")])

    def test_approval_target_private_gate_integrity_and_schedule(self):
        self.prepare()
        with self.assertRaisesRegex(server.Problem,"Conecte"):
            self.decision()
        self.connect()
        with self.assertRaisesRegex(server.Problem,"privado"):
            self.decision(mode="schedule")
        self.decision("episodio")
        row=self.row("episodio")
        self.assertIn("coverHash",json.loads(row["approval"]))
        (weekly.directory(self.pid,1)/"capa.jpg").write_bytes(b"modified")
        with patch.object(yt,"access",return_value="local"),patch.object(yt,"verify_target"),patch.object(yt,"upload") as upload:
            yt.tick()
            upload.assert_not_called()
        self.assertEqual(self.row("episodio")["status"],"upload_error")
        self.decision()
        row=self.row()
        yt.change(row,remote="yt1",status="confirming")
        response={"items":[{"snippet":{"channelId":"UC-test","title":row["title"],"description":row["description"]},
                            "status":{"privacyStatus":"private","uploadStatus":"processed","selfDeclaredMadeForKids":True}}]}
        with patch.object(yt,"access",return_value="local"),patch.object(yt,"verify_target"),patch.object(yt,"google",return_value=response):
            yt.tick()
        self.assertEqual(self.row()["status"],"private")
        with self.assertRaisesRegex(server.Problem,"futuro"):
            self.decision(mode="schedule",slot="2000-01-01T10:00:00-03:00")
        self.decision(mode="schedule")
        self.assertEqual(self.row()["remote"],"yt1")

    def manual(self,kind="corte1",platforms=("youtube","tiktok"),**options):
        p=self.row(kind)
        choice={k:p[k] for k in ("kind","title","description","slot","hash")}
        weekly.action(self.pid,"manual",{"version":1,"pieces":[{**choice,"platforms":list(platforms),**options}]})

    def test_manual_approval_needs_no_channel_and_never_uploads(self):
        self.prepare()
        self.manual("episodio",platforms=["youtube"],title="Título revisto")
        self.manual("corte1")
        row=self.row("episodio")
        self.assertEqual((row["status"],row["title"],row["approval"]),("manual","Título revisto",""))
        self.assertEqual(json.loads(self.row()["manual"])["platforms"],{"youtube":0,"tiktok":0})
        with patch.object(yt,"access") as access,patch.object(yt,"upload") as upload:
            yt.tick()
            access.assert_not_called()
            upload.assert_not_called()
        self.assertEqual(self.row()["status"],"manual")
        detail=weekly.detail(self.pid)
        self.assertEqual(next(i for i in detail["items"] if i["kind"]=="corte1")["manual"]["platforms"],{"youtube":0,"tiktok":0})
        self.assertEqual(weekly.factory()["stations"][-1]["state"],"working")
        with self.assertRaisesRegex(server.Problem,"onde postar"):
            self.manual("corte2",platforms=[])
        with self.assertRaisesRegex(server.Problem,"onde postar"):
            self.manual("corte2",platforms=["instagram"])
        with self.assertRaisesRegex(server.Problem,"fuso"):
            self.manual("corte2",slot="2030-05-04T10:00:00")

    def test_marking_posted_per_platform_and_locks(self):
        self.prepare()
        with self.assertRaisesRegex(server.Problem,"primeiro"):
            weekly.action(self.pid,"posted",{"version":1,"kind":"corte1","platform":"youtube","posted":True})
        self.manual("corte1")
        with self.assertRaisesRegex(server.Problem,"Plataforma"):
            weekly.action(self.pid,"posted",{"version":1,"kind":"corte1","platform":"instagram","posted":True})
        weekly.action(self.pid,"posted",{"version":1,"kind":"corte1","platform":"youtube","posted":True})
        self.assertEqual(self.row()["status"],"manual")
        weekly.action(self.pid,"posted",{"version":1,"kind":"corte1","platform":"tiktok","posted":True})
        self.assertEqual(self.row()["status"],"manual_posted")
        # já postado: não volta para espera, não reaprova e não é refeito
        with self.assertRaisesRegex(server.Problem,"mudou"):
            self.decision("corte1",hold=True)
        with self.assertRaisesRegex(server.Problem,"mudou"):
            self.manual("corte1")
        with self.assertRaisesRegex(server.Problem,"publicada"):
            weekly.action(self.pid,"revise",{"version":1,"edits":[],"note":"Refazer tudo"})
        weekly.action(self.pid,"posted",{"version":1,"kind":"corte1","platform":"tiktok","posted":False})
        self.assertEqual(self.row()["status"],"manual")
        stamp=json.loads(self.row()["manual"])["platforms"]["youtube"]
        self.manual("corte1",platforms=["youtube"])
        self.assertEqual(json.loads(self.row()["manual"])["platforms"],{"youtube":stamp})

    def test_manual_piece_can_go_back_to_hold_or_to_the_api_path(self):
        self.prepare()
        self.manual("corte1")
        self.decision("corte1",hold=True)
        self.assertEqual((self.row()["status"],self.row()["manual"]),("held","{}"))
        self.manual("corte2")
        with self.assertRaisesRegex(server.Problem,"Conecte"):
            self.decision("corte2")
        self.connect()
        self.decision("corte2")
        self.assertEqual((self.row("corte2")["status"],self.row("corte2")["manual"]),("approved","{}"))
        self.manual("episodio",platforms=["youtube"])
        weekly.action(self.pid,"revise",{"version":1,"block":0,"speech":"Vamos bater palmas.","pause":2})
        self.assertEqual((self.row("episodio")["status"],self.row("episodio")["manual"]),("adjustment","{}"))

    def test_interrupted_final_chunk_reuses_remote_video(self):
        self.prepare()
        self.connect()
        self.decision()
        row=self.row()
        proof=json.loads(row["approval"])
        file=weekly.directory(self.pid,1)/row["media"]
        location="https://www.googleapis.com/upload/session"
        calls=[(200,{"Location":location},b""),(308,{},b""),yt.GoogleError(503,"Interrompido")]
        with patch.object(yt,"http",side_effect=calls), self.assertRaises(yt.GoogleError):
            yt.upload(row,proof,"token",file)
        row=self.row()
        self.assertEqual(row["session"],location)
        self.assertEqual(row["final_attempt"],1)
        with patch.object(yt,"http",return_value=(201,{},b'{"id":"same"}')) as wire:
            self.assertEqual(yt.upload(row,proof,"token",file),"same")
            self.assertEqual(wire.call_count,1)
        responses=[{"items":[{"contentDetails":{"relatedPlaylists":{"uploads":"uploads"}}}]},
                   {"items":[{"contentDetails":{"videoId":"same"}}]},
                   {"items":[{"id":"same","snippet":{"channelId":"UC-test","tags":[proof["uploadTag"]]}}]}]
        with patch.object(yt,"http",side_effect=yt.GoogleError(410,"expirado")),patch.object(yt,"google",side_effect=responses):
            self.assertEqual(yt.upload(row,proof,"token",file),"same")


if __name__=="__main__":
    unittest.main()

