"""Planejamento semanal, revisão e processamento dos pacotes locais."""
import json
import hashlib
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import episode
import server as studio

try:
    ZONE=ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:
    ZONE=timezone(timedelta(hours=-3),"America/Sao_Paulo")
NAMES = ("episodio","corte1","corte2")  # pacote com dois Shorts (ritmos e narrado)
MAX_SHORTS = 10


def piece_names(spec):
    """Peças do pacote: o episódio e um Short por índice em spec["cuts"] (corte1, corte2, ...)."""
    return ("episodio",*("corte"+str(n+1) for n in range(len(spec.get("cuts") or []))))


def short_word(spec):
    count=len(spec.get("cuts") or [])
    return {1:"um corte",2:"dois cortes"}.get(count,str(count)+" cortes")
ACTIVE = ("uploading","scheduled","published","private","confirming")
# Postagem manual: o dono aprova aqui e posta nos Studios. Nada disso passa pela API do YouTube.
PLATFORMS = ("youtube","tiktok")
MANUAL = ("manual","manual_posted")
wake = threading.Event()
ROOT = Path(__file__).resolve().parent


def install(db):
    definitions = [
        """CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY, profile TEXT NOT NULL, active INTEGER DEFAULT 1,
           destination TEXT DEFAULT '', destination_name TEXT DEFAULT '', private_ok INTEGER DEFAULT 0,
           hourly_cost REAL DEFAULT 0, monetization TEXT DEFAULT 'Acompanhar no YouTube Studio')""",
        """CREATE TABLE IF NOT EXISTS packages(id INTEGER PRIMARY KEY, channel INTEGER NOT NULL, week TEXT NOT NULL,
           job INTEGER NOT NULL UNIQUE, phase TEXT NOT NULL, version INTEGER DEFAULT 1, spec TEXT DEFAULT '',
           claim TEXT DEFAULT '', touched INTEGER DEFAULT 0, error TEXT DEFAULT '', elapsed REAL DEFAULT 0,
           review_seconds REAL DEFAULT 0, UNIQUE(channel,week))""",
        """CREATE TABLE IF NOT EXISTS pieces(package INTEGER, kind TEXT, version INTEGER, status TEXT,
           title TEXT, description TEXT, slot TEXT, media TEXT, hash TEXT, origin TEXT, approval TEXT DEFAULT '',
           session TEXT DEFAULT '', remote TEXT DEFAULT '', error TEXT DEFAULT '', retry_at INTEGER DEFAULT 0,
           metrics TEXT DEFAULT '{}', PRIMARY KEY(package,kind))""",
        """CREATE TABLE IF NOT EXISTS package_history(id INTEGER PRIMARY KEY, package INTEGER, stamp INTEGER,
           detail TEXT)""",
        """CREATE TABLE IF NOT EXISTS package_requests(id INTEGER PRIMARY KEY, package INTEGER NOT NULL, version INTEGER,
           stamp INTEGER, block INTEGER, body TEXT NOT NULL)""",
    ]
    for statement in definitions:
        db.execute(statement)
    studio.add_columns(db,"pieces",{"final_attempt":"INTEGER DEFAULT 0","manual":"TEXT DEFAULT '{}'"})
    studio.add_columns(db,"packages",{"recoveries":"INTEGER DEFAULT 0","last_dispatch":"INTEGER DEFAULT 0",
                                     "retry_after":"INTEGER DEFAULT 0"})
    db.execute("INSERT OR IGNORE INTO channels(id,profile) VALUES(1,?)",(dump(episode.CHANNEL),))
    import contexto
    contexto.install(db)


def dump(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True)


def log(db, ident, body):
    db.execute("INSERT INTO package_history(package,stamp,detail) VALUES(?,?,?)",(ident,int(time.time()),body))


def profile_action(data):
    fmt=data.get("format","ritmos")
    if fmt not in ("ritmos","narrado","curiosidades"):
        raise studio.Problem("Formato editorial desconhecido.")
    profile=dict(episode.CURIOSIDADES if fmt=="curiosidades" else episode.CHANNEL)
    for key,limit in (("name",90),("niche",100),("audience",90),("identity",120)):
        profile[key]=studio.clean(data.get(key) or profile[key],limit,key)
    if fmt=="narrado":
        catalog=data.get("catalog",[])
        if not isinstance(catalog,list) or len(catalog)>60:
            raise studio.Problem("Revise as referências do catálogo.")
        for entry in catalog:
            for key,limit in (("title",100),("goal",280),("reference",900)):
                entry[key]=studio.clean(entry[key],limit,key)
            blocks=entry["blocks"]
            cuts=entry["cuts"]
            if not isinstance(blocks,list) or not 3<=len(blocks)<=40 or not isinstance(cuts,list) or len(cuts)!=2 or any(type(i) is not int or not 0<=i<len(blocks) for i in cuts) or cuts[0]==cuts[1]:
                raise studio.Problem("Cada pauta precisa de pelo menos três blocos e dois índices de corte distintos.")
            for block in blocks:
                block["speech"]=studio.clean(block["speech"],2500,"narração")
                block["heading"]=studio.clean(block["heading"],90,"título do bloco")
        if len({e["title"] for e in catalog})!=len(catalog):
            raise studio.Problem("Use títulos distintos nas pautas.")
        profile.update(format=fmt,catalog=catalog,kids=data.get("kids") is True)
    cost=float(data.get("hourly_cost",0))
    if not 0<=cost<=10000 or type(data.get("active")) is not bool:
        raise studio.Problem("Revise a periodicidade e o custo por hora.")
    with studio.database() as db:
        ident=data.get("id")
        if ident is None:
            ident=db.execute("INSERT INTO channels(profile,active,hourly_cost) VALUES(?,?,?)",
                             (dump(profile),data["active"],cost)).lastrowid
        else:
            if not db.execute("SELECT 1 FROM channels WHERE id=?",(ident,)).fetchone():
                raise studio.Problem("Perfil inexistente.",404)
            db.execute("UPDATE channels SET profile=?,active=?,hourly_cost=? WHERE id=?",
                       (dump(profile),data["active"],cost,ident))
    wake.set()
    return {"id":ident}


def directory(ident, version):
    return studio.DATA/"pacotes"/str(ident)/("r"+str(version))


def package(db, ident):
    row=db.execute("SELECT * FROM packages WHERE id=?",(ident,)).fetchone()
    if row is None:
        raise studio.Problem("Pacote não encontrado.",404)
    return row


def schedule_day(now):
    day=now.date()+timedelta(days=(5-now.weekday())%7)
    if day==now.date() and now.hour>=10:
        day+=timedelta(days=7)
    return day


def weekly_slot(week,kind,plan=None,total=None):
    """Horário da peça na semana: o padrão é sábado 10h para o episódio e terça e quinta 10h para os Shorts.
    plan vem de agenda_plan: dia (0 = sábado da semana) e hora sugeridos pelas métricas."""
    if kind=="episodio" or kind in ("corte1","corte2") and (total or 0)<=2:
        offset,hour={"episodio":(0,10),"corte1":(3,10),"corte2":(5,10)}[kind]
    else:
        # mais de dois Shorts: um por dia, de domingo a sexta às 10h; o que passar disso vai às 18h
        n=int(kind[5:])-1
        offset,hour=(1+n%6,10 if n<6 else 18)
    if plan and kind in plan:
        offset,hour=plan[kind]
    day=datetime.fromisoformat(week).replace(tzinfo=ZONE,hour=hour)
    return (day+timedelta(days=offset)).isoformat()


def agenda_plan(db, channel):
    """Agente de agenda: escolhe dia e hora pelas visualizações de 7 dias das peças já publicadas.
    Precisa de pelo menos 3 peças medidas do mesmo tipo; sem isso, mantém o padrão e diz por quê."""
    groups={"episodio":{},"short":{}}
    for row in db.execute("""SELECT pc.kind,pc.slot,pc.metrics FROM pieces pc JOIN packages p ON p.id=pc.package
                             WHERE p.channel=? AND pc.status='published' AND pc.slot!=''""",(channel,)):
        totals=(json.loads(row["metrics"] or "{}").get("7") or {}).get("totals") or []
        if not totals or totals[0][0] is None:
            continue
        slot=datetime.fromisoformat(row["slot"]).astimezone(ZONE)
        key=((slot.weekday()-5)%7,slot.hour)
        groups["episodio" if row["kind"]=="episodio" else "short"].setdefault(key,[]).append(totals[0][0])
    plan,reasons={},[]
    names=["sábado","domingo","segunda","terça","quarta","quinta","sexta"]
    for group,kinds in (("episodio",["episodio"]),("short",["corte"+str(n+1) for n in range(MAX_SHORTS)])):
        found=groups[group]
        measured=sum(len(v) for v in found.values())
        label="episódio" if group=="episodio" else "Shorts"
        if measured<3:
            reasons.append(f"{label}: {measured} de 3 peças medidas, horário padrão")
            continue
        ranked=sorted(found.items(),key=lambda kv:-sum(kv[1])/len(kv[1]))
        for kind,(key,views) in zip(kinds,ranked*len(kinds)):
            plan[kind]=key
        best=ranked[0]
        reasons.append(f"{label}: {names[best[0][0]]} às {best[0][1]}h teve a melhor média ({round(sum(best[1])/len(best[1]))} visualizações em 7 dias)")
    return plan,"; ".join(reasons)+"."


def create_due(channel_id, now=None):
    now=now or datetime.now(ZONE)
    week=schedule_day(now).isoformat()
    with studio.database() as db:
        channel=db.execute("SELECT * FROM channels WHERE id=?",(channel_id,)).fetchone()
        if not channel or not channel["active"]:
            raise studio.Problem("Canal sem produção semanal ativa.")
        old=db.execute("SELECT id FROM packages WHERE channel=? AND week=?",(channel_id,week)).fetchone()
        if old:
            return old[0]
        profile=json.loads(channel["profile"])
        requests=[r[0] for r in db.execute("""SELECT q.body FROM package_requests q JOIN packages p ON p.id=q.package
                  WHERE p.channel=? AND q.block IS NULL ORDER BY q.id DESC LIMIT 8""",(channel_id,))]
        previous=[json.loads(r[0]) for r in db.execute("SELECT spec FROM packages WHERE channel=? AND spec!='' ORDER BY id",(channel_id,))]
        try:
            preview=episode.brief(profile,previous,week)
        except ValueError as exc:
            raise studio.Problem(str(exc)) from exc
        if requests:
            preview["pedidos"]=requests[::-1]
        agents={role:studio.primary_agent(db,role) for role in studio.ROLES}
        for agent in agents.values():
            studio.require(agent)
        linked=bool(studio.paperclip.setting(db,"paperclip_company"))
        job=db.execute("""INSERT INTO jobs(topic,notes,platform,seconds,model,photo,state,sector,
            coordenador_id,roteirista_id,produtor_id,paperclip_enabled) VALUES(?,?,'YouTube',0,'',0,'package','video',?,?,?,?)""",
            (preview["title"],preview["novelty"],agents["coordenador"]["id"],agents["roteirista"]["id"],agents["produtor"]["id"],linked)).lastrowid
        ident=db.execute("INSERT INTO packages(channel,week,job,phase,spec) VALUES(?,?,?,'writing',?)",
                         (channel_id,week,job,dump(preview))).lastrowid
        handoff(db,ident,"coordenador","roteirista",("Planejar episódio: cada pergunta vira um Short. " if profile.get("format")=="curiosidades" else "Planejar episódio e marcar dois trechos autônomos. ")+preview["novelty"])
    wake.set()
    return ident


def handoff(db, ident, sender, recipient, text,status="todo"):
    p=package(db,ident)
    j=studio.current(db,p["job"])
    def name(role):
        return studio.get_agent(db,j[role+"_id"])["name"] if role in studio.ROLES else role
    owner=j[recipient+"_id"] if recipient in studio.ROLES else None
    curious=json.loads(p["spec"] or "{}").get("profile",{}).get("format")=="curiosidades"
    skills={"roteirista":["roteiro-curiosidades","youtube"] if curious else ["planejar-episodio","conformidade-infantil","youtube"],
            "produtor":["produzir-audio-cenas","extrair-cortes","ffmpeg","whisper"]}
    if recipient in skills:
        text+="\n"+", ".join("skills/"+s+"/SKILL.md" for s in skills[recipient])
    db.execute("UPDATE packages SET last_dispatch=? WHERE id=?",(int(time.time()),ident))
    db.execute("UPDATE jobs SET version=? WHERE id=?",(p["version"],p["job"]))
    j=studio.current(db,p["job"])
    studio.message(db,j,name(sender),name(recipient),text,status,owner)
    log(db,ident,text)


def work(ident, role):
    phase={"roteirista":"writing","produtor":"rendering","coordenador":"checking"}[role]
    claim=secrets.token_hex(16)
    with studio.database() as db:
        p=package(db,ident)
        if p["phase"]!=phase or p["claim"]:
            return
        if phase=="rendering" and db.execute("SELECT 1 FROM packages WHERE phase='rendering' AND claim!=''").fetchone():
            return
        job=studio.current(db,p["job"])
        studio.require(studio.get_agent(db,job[role+"_id"]))
        spec=json.loads(p["spec"])
        db.execute("UPDATE packages SET claim=?,touched=? WHERE id=?",(claim,time.time(),ident))
    started=time.monotonic()
    folder=directory(ident,p["version"])
    try:
        folder.mkdir(exist_ok=True,parents=True)
        if phase=="writing":
            if "blocks" not in spec:
                import roteirista_ia
                spec=roteirista_ia.plan(spec)
            if spec.get("pedido_ia"):
                import editor_ia
                def keepalive():
                    with studio.database() as db:
                        if package(db,ident)["claim"]!=claim:
                            raise RuntimeError("Execução substituída.")
                        db.execute("UPDATE packages SET touched=? WHERE id=?",(time.time(),ident))
                try:
                    spec=editor_ia.apply(spec,spec["pedido_ia"],p["version"],keepalive)
                except editor_ia.EditorError as exc:
                    raise studio.Problem("IA de edição: "+str(exc)) from exc
            (folder/"roteiro.json").write_text(dump(spec),encoding="utf8")
        elif phase=="rendering":
            runtime=Path(os.environ.get("CORTE_RUNTIME",ROOT/"dados/runtime"))
            python=runtime/("Scripts/python.exe" if os.name=="nt" else "bin/python")
            if not python.is_file():
                raise RuntimeError("Prepare o ambiente de mídia indicado no LEIA-ME.")
            script=folder/"roteiro.json"
            script.write_text(dump(spec),encoding="utf8")
            with (folder/"render.log").open("w",encoding="utf8") as output:
                proc=subprocess.Popen([str(python),"-B",str(ROOT/"episode_media.py"),str(script),str(folder)],
                                      stdout=output,stderr=subprocess.STDOUT)
                try:
                    while proc.poll() is None:
                        with studio.database() as db:
                            if package(db,ident)["claim"]!=claim:
                                raise RuntimeError("Execução substituída.")
                            db.execute("UPDATE packages SET touched=? WHERE id=?",(time.time(),ident))
                        time.sleep(1)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                if proc.returncode:
                    raise RuntimeError((folder/"render.log").read_text(encoding="utf8",errors="replace")[-650:])
        else:
            manifest=json.loads((folder/"manifest.json").read_text(encoding="utf8"))
            if set(manifest["outputs"])!=set(piece_names(spec)) or manifest.get("specHash")!=episode.digest(spec):
                raise RuntimeError("Manifesto incompleto ou de outra versão do roteiro.")
            for kind,media in manifest["outputs"].items():
                expected=(1280,720) if kind=="episodio" else (720,1280)
                if (media["width"],media["height"])!=expected or fingerprint(folder/media["file"])!=media["sha256"] or not 0<media["peak"]<1 or kind!="episodio" and not 25<=media["seconds"]<=45:
                    raise RuntimeError("Arquivo ou duração do corte fora do intervalo: "+kind)
                if kind=="episodio" and spec["profile"].get("format","ritmos")=="ritmos" and not 480<=media["seconds"]<=600:
                    raise RuntimeError("A duração do episódio musical deve ficar entre 8 e 10 minutos.")
            if fingerprint(folder/"capa.jpg")!=manifest["coverHash"]:
                raise RuntimeError("A capa diverge do manifesto.")
        with studio.database() as db:
            if package(db,ident)["claim"]!=claim:
                return
            studio.require(studio.get_agent(db,job[role+"_id"]))
            next_phase={"writing":"rendering","rendering":"checking","checking":"review"}[phase]
            db.execute("UPDATE packages SET phase=?,claim='',error='',recoveries=0,elapsed=elapsed+? WHERE id=?",
                       (next_phase,time.monotonic()-started,ident))
            if phase=="checking":
                save_pieces(db,p,spec,manifest)
                handoff(db,ident,role,"Você","Episódio e "+short_word(spec)+" verificados. Confira o pacote antes de publicar.","in_review")
            elif phase=="writing":
                db.execute("UPDATE packages SET spec=? WHERE id=?",(dump(spec),ident))
                handoff(db,ident,role,"produtor","Roteiro por blocos entregue. Produzir áudio, episódio, capa e "+short_word(spec)+"."+context_note(spec))
            else:
                handoff(db,ident,role,"coordenador","Montagem concluída. Conferir o manifesto técnico das "+str(len(piece_names(spec)))+" peças.")
    except Exception as exc:
        with studio.database() as db:
            if package(db,ident)["claim"]==claim:
                retry=phase!="checking" and p["recoveries"]<2 and not isinstance(exc,studio.Problem)
                after=int(time.time()+60*(p["recoveries"]+1)) if retry else 0
                db.execute("UPDATE packages SET phase=?,claim='',error=?,recoveries=recoveries+1,retry_after=? WHERE id=?",
                           ("failed_"+phase,str(exc)[:700],after,ident))
                handoff(db,ident,role,"Você","Etapa interrompida: "+str(exc)[:400]+(". Nova tentativa na fila." if retry else ""),"blocked")
    finally:
        wake.set()


def context_note(spec):
    ctx=spec.get("contexto")
    if not ctx:
        return ""
    text="\nRoteirista: "+ctx["modelo"]+". Contexto: "+(", ".join(ctx["fontes"]) or "nenhum relatório ainda")+"."
    if ctx["aplicadas"]:
        text+="\nRecomendações usadas:\n"+"\n".join("- "+r for r in ctx["aplicadas"])
    if ctx["aviso"]:
        text+="\n"+ctx["aviso"]
    for item in (ctx.get("checagem") or {}).get("itens",[]):
        if item["status"]!="confirmado":
            text+=f"\nChecagem ({item['status']}): {item['pergunta']} · {item['nota']}"
    if (ctx.get("checagem") or {}).get("aviso"):
        text+="\n"+ctx["checagem"]["aviso"]
    if ctx.get("qualidade"):
        text+="\nPendências de qualidade:\n"+"\n".join("- "+q for q in ctx["qualidade"])
    return text


def piece_text(spec,kind,indices):
    """Título e descrição de cada peça para o YouTube."""
    fmt=spec["profile"].get("format","ritmos")
    if fmt=="curiosidades":
        blocks=spec["blocks"] if kind=="episodio" else [spec["blocks"][i] for i in indices]
        sources=list(dict.fromkeys(c["source"] for b in blocks for c in b.get("claims",[])))
        if kind=="episodio":
            title=spec["title"]
            body=spec.get("description") or spec["goal"]
            body+="\n\n"+"\n".join(f"{n+1}. {b['game']}" for n,b in enumerate(blocks))
        else:
            title=blocks[0].get("short_title") or blocks[0]["game"]
            body=blocks[0]["game"]+" Responda nos comentários."
        if sources:
            body+="\n\nFontes: "+"; ".join(sources[:12])
        return title[:100],(body+("\n\n#shorts" if kind!="episodio" else ""))[:4900]
    title=spec["title"] if kind=="episodio" else spec["blocks"][indices[0]]["game"]
    return title,spec["goal"]+("" if fmt=="narrado" else ". Brincadeira musical original em português.")


def save_pieces(db,p,spec,manifest):
    plan,reason=agenda_plan(db,p["channel"])
    log(db,p["id"],"Agenda: "+reason)
    for kind,m in manifest["outputs"].items():
        title,description=piece_text(spec,kind,m["indices"])
        origin={"start":m["start"],"seconds":m["seconds"],"indices":m["indices"],"version":p["version"]}
        old=db.execute("SELECT * FROM pieces WHERE package=? AND kind=?",(p["id"],kind)).fetchone()
        if old:
            # Independent cuts retain their approval when their source blocks did not change.
            if old["status"]!="adjustment":
                db.execute("UPDATE pieces SET origin=? WHERE package=? AND kind=?",(dump(origin),p["id"],kind))
                continue
            db.execute("""UPDATE pieces SET version=?,status='review',media=?,hash=?,origin=?,approval='',error=''
                          WHERE package=? AND kind=?""",(p["version"],m["file"],m["sha256"],dump(origin),p["id"],kind))
        else:
            db.execute("""INSERT INTO pieces(package,kind,version,status,title,description,slot,media,hash,origin)
                VALUES(?,?,?,'review',?,?,?,?,?,?)""",(p["id"],kind,p["version"],title,
                description,weekly_slot(p["week"],kind,plan,len(spec.get("cuts") or [])),
                m["file"],m["sha256"],dump(origin)))


def fingerprint(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1048576),b""):
            h.update(chunk)
    return h.hexdigest()


def dispatch(agent):
    with studio.database() as db:
        rows=list(db.execute("""SELECT p.id,p.phase,j.paperclip_issue,j.coordenador_id,j.roteirista_id,j.produtor_id
                 FROM packages p JOIN jobs j ON j.id=p.job WHERE p.claim='' AND j.paperclip_enabled=1
                 AND p.phase IN ('writing','rendering','checking') ORDER BY p.id"""))
    phases={"roteirista":"writing","produtor":"rendering","coordenador":"checking"}
    for row in rows:
        if row["phase"]!=phases.get(agent["role"]) or row[agent["role"]+"_id"]!=agent["id"] or not row["paperclip_issue"]:
            continue
        issue=studio.paperclip.api("/issues/"+row["paperclip_issue"],token=os.environ.get("PAPERCLIP_API_KEY"))
        if issue.get("assigneeAgentId")==agent["paperclip_id"] and issue.get("status") in ("todo","in_progress"):
            work(row["id"],agent["role"])


def overview():
    with studio.database() as db:
        channels=[]
        for c in db.execute("SELECT * FROM channels ORDER BY id"):
            channels.append({**dict(c),"profile":json.loads(c["profile"]),
                             "notice":studio.paperclip.setting(db,"channel_notice_"+str(c["id"]))})
        packs=[dict(p) for p in db.execute("""SELECT p.id,p.channel,p.week,p.version,p.phase,p.error,p.elapsed,p.review_seconds,
               j.topic,j.paperclip_issue FROM packages p JOIN jobs j ON j.id=p.job ORDER BY p.week DESC,p.id DESC""")]
        return {"channels":channels,"packages":packs}


def detail(ident):
    with studio.database() as db:
        p=package(db,ident)
        spec=json.loads(p["spec"])
        channel=dict(db.execute("SELECT * FROM channels WHERE id=?",(p["channel"],)).fetchone())
        items=[]
        for row in db.execute("""SELECT kind,version,status,title,description,slot,hash,origin,remote,error,metrics,manual
                               FROM pieces WHERE package=? ORDER BY kind DESC""",(ident,)):
            items.append({**dict(row),"origin":json.loads(row["origin"]),"metrics":json.loads(row["metrics"]),
                          "manual":json.loads(row["manual"] or "{}")})
        logrows=[dict(x) for x in db.execute("SELECT stamp,detail FROM package_history WHERE package=? ORDER BY id DESC",(ident,))]
        requests=[dict(x) for x in db.execute("SELECT version,stamp,block,body FROM package_requests WHERE package=? ORDER BY id DESC",(ident,))]
        agenda=agenda_plan(db,p["channel"])[1]
        sync=db.execute("SELECT sync_error FROM messages WHERE job=? AND pending=1 ORDER BY id LIMIT 1",(p["job"],)).fetchone()
    path=directory(ident,p["version"])/"manifest.json"
    return {"id":ident,"phase":p["phase"],"version":p["version"],"error":p["error"],"spec":spec,"production":production(p,spec),
            "channel":channel,"items":items,"history":logrows,"requests":requests,"agenda":agenda,"elapsed":p["elapsed"],"review_seconds":p["review_seconds"],
            "sync":(sync[0] or "Aguardando sincronização com o Paperclip.") if sync else "",
            "manifest":json.loads(path.read_text(encoding="utf8")) if path.exists() else {}}


def posted_any(row):
    """True quando a peça já foi marcada como postada em alguma plataforma."""
    return any(json.loads(row["manual"] or "{}").get("platforms",{}).values())


def manual_status(platforms):
    return "manual_posted" if platforms and all(platforms.values()) else "manual"


def action(ident,op,data):
    with studio.database() as db:
        p=package(db,ident)
        if data.get("version")!=p["version"]:
            raise studio.Problem("A versão mudou. Atualize o pacote.",409)
        if op=="retry":
            phase=p["phase"].removeprefix("failed_")
            role={"writing":"roteirista","rendering":"produtor","checking":"coordenador"}.get(phase)
            if not role or p["claim"]:
                raise studio.Problem("Etapa indisponível para retomada.",409)
            db.execute("UPDATE packages SET phase=?,error='',recoveries=0,retry_after=0 WHERE id=?",(phase,ident))
            handoff(db,ident,"Você",role,"Retomar a última etapa pendente.")
            wake.set()
            return {}
        if op=="note":
            note=studio.clean(data.get("note"),2000,"comentário")
            db.execute("INSERT INTO package_requests(package,version,stamp,block,body) VALUES(?,?,?,NULL,?)",
                       (ident,p["version"],int(time.time()),note))
            log(db,ident,"Comentário do dono: "+note)
            return {}
        if op=="cover":
            if p["phase"]!="review":
                raise studio.Problem("O pacote ainda está em produção.",409)
            folder=directory(ident,p["version"])
            path=folder/"manifest.json"
            manifest=json.loads(path.read_text(encoding="utf8"))
            choice=data.get("choice")
            covers=manifest.get("covers") or []
            if type(choice) is not int or not 1<=choice<=len(covers):
                raise studio.Problem("Escolha uma das capas.")
            ep=db.execute("SELECT status,remote,session,manual FROM pieces WHERE package=? AND kind='episodio'",(ident,)).fetchone()
            if ep and posted_any(ep):
                raise studio.Problem("O episódio já foi postado. A capa não muda mais.",409)
            if ep and (ep["status"] in ACTIVE or ep["status"]=="approved" or ep["remote"] or ep["session"]):
                raise studio.Problem("O episódio já foi aprovado para envio. Mantenha em espera para trocar a capa.",409)
            source=folder/covers[choice-1]["file"]
            if fingerprint(source)!=covers[choice-1]["sha256"]:
                raise studio.Problem("A capa escolhida diverge do manifesto.",409)
            (folder/"capa.tmp").write_bytes(source.read_bytes())
            (folder/"capa.tmp").replace(folder/"capa.jpg")
            manifest.update(coverChoice=choice,coverHash=fingerprint(folder/"capa.jpg"))
            tmp=path.with_suffix(".tmp")
            tmp.write_text(json.dumps(manifest,ensure_ascii=False),encoding="utf8")
            tmp.replace(path)
            log(db,ident,f"Capa {choice} escolhida.")
            return {}
        if p["phase"]!="review" and not (op=="revise" and p["phase"] in ("failed_checking","failed_rendering")):
            raise studio.Problem("O pacote ainda está em produção.",409)
        rows={r["kind"]:r for r in db.execute("SELECT * FROM pieces WHERE package=?",(ident,))}
        if op=="revise":
            spec=json.loads(p["spec"])
            edits=data.get("edits")
            if edits is None:
                edits=[{k:data.get(k) for k in ("block","speech","pause")}]
            if not isinstance(edits,list) or len(edits)>len(spec["blocks"]):
                raise studio.Problem("Altere pelo menos uma rodada.")
            note=studio.clean(data["note"],2000,"comentário") if str(data.get("note") or "").strip() else ""
            affected,lines,notes=[],[],[]
            for edit in edits:
                index=edit.get("block") if isinstance(edit,dict) else None
                if type(index) is not int or not 0<=index<len(spec["blocks"]):
                    raise studio.Problem("Selecione uma rodada.")
                block=spec["blocks"][index]
                pause=float(edit.get("pause",block["pause"]))
                if not 0.5<=pause<=3:
                    raise studio.Problem("A pausa deve ficar entre 0,5 e 3 segundos.")
                block["pause"]=pause
                block["speech"]=studio.clean(edit.get("speech"),2500 if block.get("type")=="narrado" else 350,"fala revisada")
                if edit.get("bpm") is not None and block.get("style")=="musical":
                    bpm=edit["bpm"]
                    if type(bpm) is not int or not 90<=bpm<=130:
                        raise studio.Problem("O andamento deve ficar entre 90 e 130 batidas por minuto.")
                    block["bpm"]=bpm
                if edit.get("song") is not None and "song" in block:
                    song=edit["song"]
                    if not isinstance(song,list) or len(song)!=len(block["song"]):
                        raise studio.Problem("O refrão precisa de "+str(len(block["song"]))+" versos.")
                    block["song"]=[studio.clean(v,60,"verso do refrão") for v in song]
                if str(edit.get("note") or "").strip():
                    notes.append((index,studio.clean(edit["note"],500,"comentário da rodada")))
                affected+=[k for k,r in rows.items() if index in json.loads(r["origin"])["indices"] and k not in affected]
                lines.append(str(index+1))
            if note:
                # o pedido geral vai para a IA de edição, que pode mudar qualquer rodada, voz ou personagem
                spec["pedido_ia"]=note
            if not edits or note:
                # Refaz o pacote inteiro (ganha capas, legendas e pronúncia novas).
                affected=[k for k in piece_names(spec) if k in rows]
            if any(rows[k]["status"] in ACTIVE or rows[k]["remote"] or rows[k]["session"] or posted_any(rows[k]) for k in affected):
                raise studio.Problem("Uma das peças afetadas já está em envio ou publicada.",409)
            for kind in affected:
                db.execute("UPDATE pieces SET status='adjustment',approval='',manual='{}' WHERE package=? AND kind=?",(ident,kind))
            db.execute("UPDATE packages SET spec=?,version=version+1,phase='writing',recoveries=0,retry_after=0,error='' WHERE id=?",(dump(spec),ident))
            stamp=int(time.time())
            if note:
                db.execute("INSERT INTO package_requests(package,version,stamp,block,body) VALUES(?,?,?,NULL,?)",(ident,p["version"]+1,stamp,note))
            for index,text in notes:
                db.execute("INSERT INTO package_requests(package,version,stamp,block,body) VALUES(?,?,?,?,?)",(ident,p["version"]+1,stamp,index,text))
            text=(("Ajuste solicitado na rodada " if len(lines)==1 else "Ajustes solicitados nas rodadas ")+", ".join(lines) if lines
                  else "Nova versão completa" if note else "Nova versão completa com o mesmo roteiro")+". Peças afetadas: "+", ".join(affected)
            if note:
                text+="\nPedido do dono para a IA de edição aplicar nesta versão: "+note
            text+="".join(f"\nRodada {i+1}: {t}" for i,t in notes)
            handoff(db,ident,"Você","roteirista",text)
        elif op=="review":
            channel=db.execute("SELECT * FROM channels WHERE id=?",(p["channel"],)).fetchone()
            mode=data.get("mode")
            if mode not in ("private","schedule"):
                raise studio.Problem("Modo de envio inválido.")
            decisions=data.get("pieces")
            if not isinstance(decisions,list) or len(decisions)>3 or not decisions:
                raise studio.Problem("Selecione as peças a verificar.")
            for choice in decisions:
                if not isinstance(choice,dict) or choice.get("kind") not in rows:
                    raise studio.Problem("Peça inválida.")
                old=rows[choice["kind"]]
                if old["hash"]!=choice.get("hash") or old["status"] not in ("review","held","private","approved","manual") or posted_any(old) or old["session"] and not old["remote"]:
                    raise studio.Problem("A peça mudou ou está em envio.",409)
                if choice.get("hold"):
                    if old["status"]!="private":
                        db.execute("UPDATE pieces SET status='held',approval='',manual='{}' WHERE package=? AND kind=?",(ident,old["kind"]))
                    continue
                if not channel["destination"] or data.get("destination")!=channel["destination"]:
                    raise studio.Problem("Conecte e confira o canal do YouTube antes de aprovar.",409)
                if mode=="schedule" and not channel["private_ok"]:
                    raise studio.Problem("Valide primeiro o envio privado do piloto.")
                slot=datetime.fromisoformat(choice["slot"])
                if slot.tzinfo is None or (mode=="schedule" and slot.timestamp()<=time.time()):
                    raise studio.Problem("Escolha um horário futuro com fuso.")
                title=studio.clean(choice["title"],100,"título")
                desc=studio.clean(choice["description"],4900,"descrição")
                proof={"hash":old["hash"],"version":old["version"],"title":title,"description":desc,
                       "channel":channel["destination"],"slot":slot.isoformat(),"mode":mode,
                       "kids":json.loads(p["spec"])["profile"]["kids"]}
                prior=json.loads(old["approval"] or "{}")
                proof["uploadTag"]=prior.get("uploadTag") or "corte-"+secrets.token_hex(16)
                if old["kind"]=="episodio":
                    manifest=directory(ident,old["version"])/"manifest.json"
                    proof["coverHash"]=json.loads(manifest.read_text(encoding="utf8"))["coverHash"]
                db.execute("""UPDATE pieces SET title=?,description=?,slot=?,status='approved',approval=?,error='',retry_at=0,manual='{}'
                              WHERE package=? AND kind=?""",(title,desc,slot.isoformat(),dump(proof),ident,old["kind"]))
            seconds=max(0,min(int(data.get("review_seconds",0)),7200))
            db.execute("UPDATE packages SET review_seconds=review_seconds+? WHERE id=?",(seconds,ident))
            log(db,ident,"Verificação registrada. Destino: "+(channel["destination_name"] or "local"))
        elif op=="manual":
            # Aprovação para postar à mão nos Studios: não exige canal conectado e não envia nada.
            decisions=data.get("pieces")
            if not isinstance(decisions,list) or not decisions or len(decisions)>len(rows):
                raise studio.Problem("Selecione as peças a aprovar.")
            done=[]
            for choice in decisions:
                if not isinstance(choice,dict) or choice.get("kind") not in rows:
                    raise studio.Problem("Peça inválida.")
                old=rows[choice["kind"]]
                if old["hash"]!=choice.get("hash") or old["status"] not in ("review","held","manual") or old["remote"] or old["session"]:
                    raise studio.Problem("A peça mudou, já foi postada ou está em envio pelo YouTube.",409)
                chosen=choice.get("platforms")
                if not isinstance(chosen,list) or not chosen or any(x not in PLATFORMS for x in chosen):
                    raise studio.Problem("Escolha onde postar: YouTube, TikTok ou os dois.")
                try:
                    slot=datetime.fromisoformat(str(choice.get("slot")))
                except ValueError:
                    raise studio.Problem("Escolha a data e a hora da postagem.") from None
                if slot.tzinfo is None:
                    raise studio.Problem("Escolha um horário com fuso.")
                title=studio.clean(choice.get("title"),100,"título")
                desc=studio.clean(choice.get("description"),4900,"descrição")
                before=json.loads(old["manual"] or "{}").get("platforms",{})
                platforms={x:before.get(x,0) for x in PLATFORMS if x in chosen}
                state={"platforms":platforms,"approved":int(time.time())}
                db.execute("""UPDATE pieces SET title=?,description=?,slot=?,status=?,approval='',error='',manual=?
                              WHERE package=? AND kind=?""",(title,desc,slot.isoformat(),manual_status(platforms),dump(state),ident,old["kind"]))
                done.append(old["kind"])
            seconds=max(0,min(int(data.get("review_seconds",0)),7200))
            db.execute("UPDATE packages SET review_seconds=review_seconds+? WHERE id=?",(seconds,ident))
            log(db,ident,"Aprovado para postagem manual: "+", ".join(done))
        elif op=="posted":
            kind,platform,flag=data.get("kind"),data.get("platform"),data.get("posted")
            if kind not in rows or rows[kind]["status"] not in MANUAL:
                raise studio.Problem("Aprove a peça para postagem manual primeiro.",409)
            state=json.loads(rows[kind]["manual"] or "{}")
            platforms=state.get("platforms",{})
            if platform not in platforms or type(flag) is not bool:
                raise studio.Problem("Plataforma fora da aprovação desta peça.")
            platforms[platform]=int(time.time()) if flag else 0
            db.execute("UPDATE pieces SET status=?,manual=? WHERE package=? AND kind=?",
                       (manual_status(platforms),dump(state),ident,kind))
            log(db,ident,f"{kind}: {'postado' if flag else 'desmarcado'} no {'YouTube' if platform=='youtube' else 'TikTok'}.")
        else:
            raise studio.Problem("Operação indisponível.")
    wake.set()
    return {}


def run():
    from youtube_publish import tick
    last_plan=0
    last_context=0
    context_error=""
    while True:
        if time.time()-last_context>600:
            last_context=time.time()
            try:
                import contexto
                contexto.sync()
                if context_error:
                    print("Contexto do roteirista: Paperclip de volta, relatórios sincronizados.",flush=True)
                context_error=""
            except Exception as exc:
                # avisa uma vez por problema, em vez de repetir a cada 10 minutos
                if str(exc)!=context_error:
                    print("Contexto do roteirista:",str(exc)[:300],"(o aviso não se repete até mudar)",flush=True)
                context_error=str(exc)
        try:
            if time.time()-last_plan>60:
                with studio.database() as db:
                    channels=[r[0] for r in db.execute("SELECT id FROM channels WHERE active=1")]
                for ident in channels:
                    try:
                        create_due(ident)
                        notice=""
                    except studio.Problem as exc:
                        notice=str(exc)
                    with studio.database() as db:
                        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",("channel_notice_"+str(ident),notice))
                last_plan=time.time()
            with studio.database() as db:
                rows=list(db.execute("""SELECT p.id,p.phase FROM packages p JOIN jobs j ON j.id=p.job
                          WHERE j.paperclip_enabled=0 AND p.claim='' AND p.phase IN ('writing','rendering','checking')"""))
                recover(db)
            for row in rows:
                work(row["id"],{"writing":"roteirista","rendering":"produtor","checking":"coordenador"}[row["phase"]])
            tick()
        except Exception as exc:
            print("Fila semanal:",str(exc)[:300],flush=True)
        wake.wait(5)
        wake.clear()


def recover(db):
    roles={"writing":"roteirista","rendering":"produtor","checking":"coordenador"}
    now=int(time.time())
    for p in db.execute("SELECT * FROM packages WHERE retry_after>0 AND retry_after<=?",(now,)).fetchall():
        phase=p["phase"].removeprefix("failed_")
        db.execute("UPDATE packages SET phase=?,error='',retry_after=0 WHERE id=?",(phase,p["id"]))
        handoff(db,p["id"],"coordenador",roles[phase],"Repetindo a etapa interrompida.")
    for p in db.execute("SELECT * FROM packages WHERE claim!='' AND touched<?",(now-180,)).fetchall():
        retry=p["phase"] in roles and p["recoveries"]<3
        db.execute("UPDATE packages SET phase=?,claim='',recoveries=recoveries+1,error=? WHERE id=?",
                   (p["phase"] if retry else "failed_"+p["phase"],"" if retry else "Etapa interrompida repetidamente.",p["id"]))
        if retry:
            handoff(db,p["id"],"coordenador",roles[p["phase"]],"Retomando a etapa após interrupção.")
    pending=db.execute("""SELECT p.* FROM packages p JOIN jobs j ON j.id=p.job WHERE j.paperclip_enabled=1
        AND p.claim='' AND p.phase IN ('writing','rendering','checking') AND p.last_dispatch<?
        AND NOT EXISTS(SELECT 1 FROM messages WHERE job=p.job AND pending=1)
        AND (p.phase!='rendering' OR NOT EXISTS(SELECT 1 FROM packages WHERE phase='rendering' AND claim!=''))""",(now-180,)).fetchall()
    for p in pending:
        handoff(db,p["id"],"coordenador",roles[p["phase"]],"Retomar a etapa pendente da fila.")
        wake_agent(db,p,roles[p["phase"]])


def wake_agent(db, p, role):
    """Chama o agente direto no Paperclip. Um comentário na tarefa pode ficar adiado para sempre quando o
    Paperclip guarda uma execução antiga cancelada; a chamada direta faz o agente olhar a fila do Corte."""
    try:
        agent=studio.get_agent(db,studio.current(db,p["job"])[role+"_id"])
        if agent["paperclip_id"]:
            studio.paperclip.api("/agents/"+agent["paperclip_id"]+"/heartbeat/invoke","POST",{})
    except Exception as exc:
        print("Fila do Corte: não consegui chamar o "+role+":",str(exc)[:200],flush=True)



STATIONS = [("pauta","Pauta","coordenador"),("roteiro","Roteiro","roteirista"),("narracao","Narração e trilha","produtor"),
            ("montagem","Montagem","produtor"),("shorts","Shorts","produtor"),("capa","Capa","produtor"),
            ("checagem","Checagem","coordenador"),("aprovacao","Aprovação","voce"),("agenda","Agenda","publicacao")]


def render_progress(ident, version):
    """Lê o render.log: (estação atual, bloco feito, total de blocos, short em produção)."""
    path=directory(ident,version)/"render.log"
    lines=path.read_text(encoding="utf8",errors="replace").splitlines() if path.exists() else []
    done,total,short=0,0,""
    station="narracao"
    for line in lines:
        if line.startswith("Bloco "):
            done,total=(int(x) for x in line[6:].split("/"))
        elif line.startswith("Etapa: "):
            step=line[7:]
            station={"montagem":"montagem","capa":"capa","pronuncia":"checagem"}.get(step,"shorts")
            short=step[7:] if step.startswith("shorts") else short
    return station,done,total,short


PRODUCTION = [("ia","IA de edição",8),("roteiro","Roteiro",2),("narracao","Narração e trilha",58),("montagem","Montagem do episódio",8),
              ("shorts","Shorts",8),("capa","Capas",3),("pronuncia","Legendas e pronúncia",9),("checagem","Checagem",4)]


def production(p, spec):
    """Andamento da revisão em produção: etapas, porcentagem, tempo e as últimas linhas do registro."""
    base=p["phase"].removeprefix("failed_")
    if base not in ("writing","rendering","checking"):
        return None
    folder=directory(p["id"],p["version"])
    lines=[]
    if (folder/"render.log").exists():
        lines=[l.strip() for l in (folder/"render.log").read_text(encoding="utf8",errors="replace").splitlines() if l.strip()]
    edited=bool(spec.get("pedido_ia")) or any(e.get("versao")==p["version"] for e in spec.get("edicoes_ia",[]))
    steps=[s for s in PRODUCTION if s[0]!="ia" or edited]
    keys=[s[0] for s in steps]
    current,detail,partial="checagem","conferindo arquivos, duração e sincronia",0
    if base=="writing":
        current,detail=("ia","reescrevendo o roteiro com o seu pedido") if spec.get("pedido_ia") else ("roteiro","preparando o roteiro")
    elif base=="rendering":
        current,detail="narracao","começando"
        for line in lines:
            if line.startswith("Bloco "):
                done,total=(int(x) for x in line[6:].split("/"))
                partial=done/total
                detail=f"bloco {done} de {total}"
            elif line.startswith("Etapa: "):
                step=line[7:]
                current={"montagem":"montagem","capa":"capa","pronuncia":"pronuncia"}.get(step,"shorts")
                partial=0
                detail={"montagem":"juntando as rodadas e gravando o episódio","capa":"desenhando as 3 capas",
                        "pronuncia":"transcrevendo as falas para conferir"}.get(step,"Short "+step[7:])
        cuts=len(spec.get("cuts") or [])
        if current=="shorts" and cuts and detail[6:].isdigit():
            partial=(int(detail[6:])-1)/cuts
    index=keys.index(current)
    total=sum(s[2] for s in steps)
    percent=round(100*(sum(s[2] for s in steps[:index])+steps[index][2]*partial)/total)
    started=folder.stat().st_ctime if folder.exists() else 0
    activity=max([f.stat().st_mtime for f in folder.iterdir()],default=started) if folder.exists() else 0
    worker={"writing":"Roteirista","rendering":"Produtor de vídeo","checking":"Coordenador"}[base]
    waiting="" if p["claim"] or p["phase"].startswith("failed_") else f"Na fila: esperando o {worker} começar."
    return {"steps":[{"key":k,"title":t,"state":"done" if i<index else ("failed" if p["phase"].startswith("failed_") else "working") if i==index else "queue"}
                     for i,(k,t,_) in enumerate(steps)],
            "current":current,"detail":detail,"percent":min(percent,99),"worker":worker,"waiting":waiting,
            "started":int(started),"activity":int(activity),"log":[l for l in lines if not l.startswith("Bloco ")][-6:] or lines[-3:]}


def factory():
    """Linha de produção do pacote em foco, com o agente e a atividade de cada estação."""
    with studio.database() as db:
        rows=[dict(r) for r in db.execute("""SELECT p.*,j.coordenador_id,j.roteirista_id,j.produtor_id FROM packages p
               JOIN jobs j ON j.id=p.job ORDER BY p.week DESC,p.id DESC""")]
        busy=[r for r in rows if r["phase"].removeprefix("failed_") in ("writing","rendering","checking")]
        focus=(busy or [r for r in rows if r["phase"]=="review"] or rows or [None])[0]
        names={}
        pieces=[]
        if focus:
            for role in studio.ROLES:
                agent=studio.get_agent(db,focus[role+"_id"])
                names[role]=agent["name"] if agent else role
            pieces=[dict(r) for r in db.execute("SELECT kind,status,slot FROM pieces WHERE package=?",(focus["id"],))]
    team=[]
    try:
        with studio.database() as db:
            company=studio.paperclip.setting(db,"paperclip_company")
        if company:
            issues=studio.paperclip.api("/companies/"+company+"/issues")
            doing={i.get("assigneeAgentId"):i.get("title") for i in issues if i.get("status")=="in_progress"}
            for a in studio.paperclip.api("/companies/"+company+"/agents"):
                team.append({"name":a.get("name"),"title":a.get("title") or "","status":a.get("status") or "idle",
                             "task":doing.get(a.get("id"),"")})
    except Exception as exc:
        team=[{"name":"Paperclip","title":"","status":"error","task":str(exc)[:160]}]
    if not focus:
        return {"package":None,"stations":[],"team":team}
    spec=json.loads(focus["spec"] or "{}")
    phase=focus["phase"]
    base=phase.removeprefix("failed_")
    failed=phase.startswith("failed_")
    keys=[s[0] for s in STATIONS]
    progress=("narracao",0,0,"")
    if base=="writing":
        current="roteiro"
    elif base=="rendering":
        progress=render_progress(focus["id"],focus["version"])
        current=progress[0]
    elif base=="checking":
        current="checagem"
    else:
        statuses={p["status"] for p in pieces}
        if statuses and statuses<={"published","manual_posted"}:
            current=None
        elif statuses & {"approved","uploading","confirming","private","scheduled","published","manual","manual_posted"}:
            current="agenda"
        else:
            current="aprovacao"
    at=keys.index(current) if current else len(keys)
    blocks=spec.get("blocks") or []
    manifest=directory(focus["id"],focus["version"])/"manifest.json"
    outputs=json.loads(manifest.read_text(encoding="utf8"))["outputs"] if manifest.exists() and at>keys.index("capa") else {}
    scheduled=sorted(p["slot"] for p in pieces if p["status"] in ("scheduled","approved","manual") and p["slot"])
    doing={
        "pauta":"escolhendo o tema da semana",
        "roteiro":"escrevendo as rodadas de "+spec.get("title",""),
        "narracao":"gravando falas e trilha"+(f" · bloco {min(progress[1]+1,progress[2] or len(blocks))} de {progress[2] or len(blocks)}" if blocks else ""),
        "montagem":"juntando as rodadas no episódio",
        "shorts":"recortando o Short "+(progress[3] or "1"),
        "capa":"desenhando a capa",
        "checagem":"ouvindo cada fala para conferir a pronúncia" if base=="rendering" else "conferindo duração, áudio e formato das peças",
        "aprovacao":"esperando o seu OK no painel",
        "agenda":"preparando o envio" + (" para "+scheduled[0][:16].replace("T"," às ") if scheduled else ""),
    }
    done={
        "pauta":spec.get("title",""),
        "roteiro":f"{len(blocks)} rodadas"+(" · "+spec["contexto"]["modelo"] if spec.get("contexto") else ""),
        "narracao":(f"{round(outputs['episodio']['seconds']/60,1)} min de áudio".replace(".",",") if outputs else "falas e trilha prontas"),
        "montagem":"episódio montado",
        "shorts":str(len(spec.get("cuts") or []))+" Shorts recortados",
        "capa":"capa pronta",
        "checagem":"duração, áudio, formato e pronúncia conferidos",
        "aprovacao":"aprovado por você",
        "agenda":"publicado",
    }
    stations=[]
    for i,(key,title,role) in enumerate(STATIONS):
        state="done" if i<at else "queue" if i>at else ("failed" if failed else "waiting" if key=="aprovacao" else "working")
        who={"voce":"Você","publicacao":"Publicação no YouTube"}.get(role) or names.get(role,role)
        text=done[key] if state=="done" else (focus["error"][:200] or "etapa interrompida") if state=="failed" else doing[key] if state!="queue" else "na fila"
        stations.append({"key":key,"title":title,"agent":who,"state":state,"text":text})
    return {"package":{"id":focus["id"],"title":spec.get("title",""),"week":focus["week"],"phase":phase,"version":focus["version"]},
            "stations":stations,"team":team,"production":production(focus,spec)}
