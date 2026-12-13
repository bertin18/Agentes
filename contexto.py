"""Contexto editorial do roteirista: relatórios do Analista de métricas, rankings da pesquisa de nichos e
padrões de vídeos virais aprendidos pelo aprendiz (aprendiz_contexto.py).

Os relatórios são produzidos no Paperclip. Este módulo copia os concluídos para o SQLite do Corte
e mantém uma cópia legível em dados/contexto/contexto.md.
"""
import time

import aprendiz_contexto
import paperclip_bridge
import server as studio

# título da tarefa no Paperclip -> tipo de contexto
SOURCES = {
    "Relatório semanal de métricas": "metricas",
    "Pesquisa semanal de nichos rentáveis": "nichos",
}
LABELS = {"metricas": "Relatório de métricas", "nichos": "Pesquisa de nichos", "aprendiz": aprendiz_contexto.LABEL}
LIMIT = 12000


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS insights(issue TEXT PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL,
                  body TEXT NOT NULL, stamp INTEGER NOT NULL)""")


def sync():
    """Copia os relatórios concluídos que ainda não estão no Corte. Devolve quantos foram gravados."""
    with studio.database() as db:
        company = paperclip_bridge.setting(db, "paperclip_company")
        known = {r[0] for r in db.execute("SELECT issue FROM insights")}
    if not company:
        return 0
    saved = 0
    for issue in paperclip_bridge.api("/companies/" + company + "/issues"):
        kind = SOURCES.get(issue.get("title"))
        if not kind or issue.get("status") != "done" or issue["id"] in known:
            continue
        comments = paperclip_bridge.api("/issues/" + issue["id"] + "/comments")
        bodies = [c.get("body") or "" for c in comments]
        body = max(bodies, key=len, default="")
        if len(body) < 200:
            continue
        label = issue.get("identifier") or issue["id"][:8]
        with studio.database() as db:
            db.execute("INSERT OR IGNORE INTO insights VALUES(?,?,?,?,?)",
                       (issue["id"], kind, label, body[:LIMIT], int(time.time())))
        saved += 1
    if saved:
        write_file()
    return saved


def latest():
    """Relatório mais recente de cada tipo: {tipo: {"label", "body", "stamp"}}."""
    with studio.database() as db:
        rows = db.execute("""SELECT kind,label,body,stamp FROM insights i WHERE stamp=(SELECT MAX(stamp) FROM insights
                             WHERE kind=i.kind) ORDER BY kind""").fetchall()
    ctx = {r["kind"]: {"label": r["label"], "body": r["body"], "stamp": r["stamp"]} for r in rows}
    learned = aprendiz_contexto.latest()
    if learned:
        ctx["aprendiz"] = learned
    return ctx


def sources(ctx):
    return [LABELS[k] + " " + v["label"] for k, v in sorted(ctx.items())]


def prompt_text(ctx, limit=LIMIT):
    parts = []
    for kind, item in sorted(ctx.items()):
        parts.append(f"## {LABELS[kind]} ({item['label']})\n{item['body'][:limit]}")
    return "\n\n".join(parts)


def write_file():
    ctx = latest()
    folder = studio.DATA / "contexto"
    folder.mkdir(parents=True, exist_ok=True)
    text = "# Contexto do roteirista\n\n" + (prompt_text(ctx) or "Nenhum relatório concluído ainda.") + "\n"
    (folder / "contexto.md").write_text(text, encoding="utf8")
