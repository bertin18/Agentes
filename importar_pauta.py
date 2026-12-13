"""Importa uma pauta de explicações curtas escrita fora dos agentes (por exemplo, sem a chave da Anthropic).

Uso, com o Corte encerrado ou aberto:
    py -3 importar_pauta.py pautas/pauta-2026-12-19.json 2026-12-19
    py -3 importar_pauta.py pautas/pauta-2026-12-19.json 2026-12-19 --substituir

Com --substituir, a pauta nova troca o roteiro de um pacote dessa semana que ainda não foi enviado ao YouTube:
o pacote ganha uma nova versão e volta para a produção (a versão anterior continua guardada).

O arquivo segue o formato do roteirista ("perguntas", "titulo", "objetivo", "descricao"). O campo opcional
"checagem" traz a checagem de fatos feita à mão, no mesmo formato do checador ("itens" com indice, status,
nota e links). A pauta passa pela mesma revisão de qualidade e pelo mesmo limite de fala da montagem; se algo
falhar, nada é criado. O pacote entra na fila do produtor (narração, episódio, um Short por pergunta, capas e
legendas) no canal de explicações curtas. Sem esse canal, o importador cria um, desligado da pauta automática.
"""
import json
from pathlib import Path
import sys
import time

import episode
import roteirista_ia
import server as studio
import weekly


def channel(db):
    for row in db.execute("SELECT id,profile FROM channels ORDER BY active DESC,id"):
        if json.loads(row["profile"]).get("format") == "curiosidades":
            return row["id"], json.loads(row["profile"])
    profile = dict(episode.CURIOSIDADES)
    # desligado: sem a chave da Anthropic, a pauta automática do canal ficaria em erro toda semana
    ident = db.execute("INSERT INTO channels(profile,active) VALUES(?,0)", (weekly.dump(profile),)).lastrowid
    return ident, profile


def importar(path, week, replace=False):
    answer = json.loads(Path(path).read_text(encoding="utf8"))
    checagem = answer.pop("checagem", None)
    answer.setdefault("recomendacoes_usadas", [])
    studio.setup()
    with studio.database() as db:
        ident, profile = channel(db)
        old = db.execute("SELECT * FROM packages WHERE channel=? AND week=?", (ident, week)).fetchone()
        if old and not replace:
            raise SystemExit(f"Já existe um pacote da semana {week} nesse canal. Use --substituir para trocar o roteiro dele.")
        if old and old["claim"]:
            raise SystemExit("O pacote dessa semana está em produção agora. Espere terminar e rode de novo.")
        previous = [json.loads(r[0]) for r in db.execute("SELECT spec FROM packages WHERE channel=? AND spec!='' AND week!=? ORDER BY id",
                                                         (ident, week))]
        brief = episode.brief(profile, previous, week)
        problems = roteirista_ia.review(answer, brief)
        if problems:
            raise SystemExit("A revisão de qualidade recusou a pauta:\n- " + "\n- ".join(problems))
        spec = roteirista_ia.from_curiosidades(brief, answer)
        items = []
        for item in (checagem or {}).get("itens", []):
            n = item["indice"]
            items.append({"indice": n, "pergunta": answer["perguntas"][n]["pergunta"], "status": item["status"],
                          "nota": roteirista_ia.fit(item.get("nota") or "Sem nota.", 500, "nota"),
                          "links": [l for l in item.get("links", []) if str(l).startswith("http")][:3]})
        spec["contexto"] = {"modelo": "pauta externa", "fontes": [], "aplicadas": [],
                            "aviso": "Pauta escrita fora dos agentes e importada com importar_pauta.py.",
                            "checagem": {"modelo": "checagem manual", "itens": items,
                                         "aviso": "" if items else "Fatos não checados pelo checador automático."}}
        if old:
            pieces = list(db.execute("SELECT kind,status,remote,session FROM pieces WHERE package=?", (old["id"],)))
            if any(r["status"] in weekly.ACTIVE or r["remote"] or r["session"] for r in pieces):
                raise SystemExit("Uma peça desse pacote já foi enviada ao YouTube; não dá para trocar o roteiro.")
            db.execute("UPDATE pieces SET status='adjustment',approval='' WHERE package=?", (old["id"],))
            db.execute("""UPDATE packages SET spec=?,version=version+1,phase='writing',recoveries=0,retry_after=0,error=''
                          WHERE id=?""", (weekly.dump(spec), old["id"]))
            weekly.handoff(db, old["id"], "coordenador", "roteirista",
                           f"Pauta externa substituída ({len(spec['blocks'])} perguntas). Nova versão completa.")
            weekly.log(db, old["id"], f"Roteiro trocado por {Path(path).name} em {time.strftime('%d/%m %H:%M')}.")
            weekly.wake.set()
            return old["id"], len(spec["blocks"])
        agents = {role: studio.primary_agent(db, role) for role in studio.ROLES}
        for agent in agents.values():
            studio.require(agent)
        linked = bool(studio.paperclip.setting(db, "paperclip_company"))
        job = db.execute("""INSERT INTO jobs(topic,notes,platform,seconds,model,photo,state,sector,
            coordenador_id,roteirista_id,produtor_id,paperclip_enabled) VALUES(?,?,'YouTube',0,'',0,'package','video',?,?,?,?)""",
            (spec["title"], spec["goal"], agents["coordenador"]["id"], agents["roteirista"]["id"], agents["produtor"]["id"], linked)).lastrowid
        package = db.execute("INSERT INTO packages(channel,week,job,phase,spec) VALUES(?,?,?,'writing',?)",
                             (ident, week, job, weekly.dump(spec))).lastrowid
        weekly.handoff(db, package, "coordenador", "roteirista",
                       f"Pauta externa importada ({len(spec['blocks'])} perguntas, cada uma vira um Short). Conferir e entregar ao produtor.")
        weekly.log(db, package, f"Pauta importada de {Path(path).name} em {time.strftime('%d/%m %H:%M')}.")
    weekly.wake.set()
    return package, len(spec["blocks"])


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--substituir"]
    if len(args) != 2:
        raise SystemExit("Uso: py -3 importar_pauta.py ARQUIVO.json AAAA-MM-DD [--substituir]")
    package, count = importar(args[0], args[1], "--substituir" in sys.argv)
    print(f"Pacote {package} pronto com {count} perguntas. Abra Pacotes semanais no painel do Corte para acompanhar.")
