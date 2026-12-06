"""Publica os encaminhamentos das produções na API local do Paperclip."""
import json
import os
import threading
import uuid
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


BASE = "http://127.0.0.1:3100"
lock = threading.Lock()
signal = threading.Event()


class BridgeError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def api(path, method="GET", data=None, token=None):
    headers = {"Content-Type": "application/json", "Origin": BASE}
    key = token or os.environ.get("CORTE_PAPERCLIP_TOKEN")
    if key:
        headers["Authorization"] = "Bearer " + key
    body = json.dumps(data).encode() if data is not None else None
    request = Request(BASE + "/api" + path, data=body, headers=headers, method=method)
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=8) as response:
            return json.load(response)
    except HTTPError as exc:
        detail = exc.read(1500).decode(errors="replace")
        raise BridgeError(f"Paperclip recusou a operação (HTTP {exc.code}): {detail[:300]}") from exc
    except (URLError, OSError, ValueError) as exc:
        raise BridgeError("Paperclip indisponível. Confira o serviço local na porta 3100.") from exc


def setting(db, key):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else ""


def configure(database):
    with lock:
        with database() as db:
            db.execute("INSERT OR IGNORE INTO settings VALUES('studio_instance',?)", (str(uuid.uuid4()),))
            marker = "Estúdio Corte · " + setting(db, "studio_instance")
            company = setting(db, "paperclip_company")
        if company:
            api("/companies/" + company)
        else:
            companies = api("/companies")
            match = next((entry for entry in companies if entry.get("description") == marker), None)
            if not match:
                match = api("/companies", "POST", {"name": "Estúdio Corte", "description": marker})
            company = str(uuid.UUID(match["id"]))
        with database() as db:
            team = list(db.execute("SELECT id FROM agents WHERE sector='video' AND is_primary=1"))
        for agent in team:
            worker_agent(database, company, agent["id"])
        with database() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('paperclip_company',?)", (company,))
        return company


def worker_agent(database, company, agent_id):
    if agent_id is None:
        return None
    with database() as db:
        agent = db.execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
        data_dir = str(Path(db.execute("PRAGMA database_list").fetchone()["file"]).parent)
        if agent["paperclip_id"]:
            return agent["paperclip_id"]
    path = "/companies/" + company + "/agents"
    remote = next((a for a in api(path) if (a.get("metadata") or {}).get("corteAgent") == agent_id), None)
    if not remote:
        worker = Path(__file__).resolve().with_name("paperclip_worker.py")
        remote = api(path, "POST", {
            "name": agent["name"], "role": "general", "title": agent["role"],
            "adapterType": "process", "adapterConfig": {"command": sys.executable, "cwd": str(worker.parent),
                "args": ["-B", str(worker)], "env": {"CORTE_DATA": data_dir}, "timeoutSec": 5400},
            "runtimeConfig": {"heartbeat": {"enabled": False, "wakeOnDemand": True}},
            "metadata": {"corteAgent": agent_id},
        })
    ident = str(uuid.UUID(remote["id"]))
    with database() as db:
        db.execute("UPDATE agents SET paperclip_id=? WHERE id=?", (ident, agent_id))
    return ident


def enable_package_agents(database, company, job):
    for role in ("coordenador","roteirista","produtor"):
        local = job[role+"_id"]
        remote = worker_agent(database,company,local)
        key = "package_adapter_"+remote
        with database() as db:
            if setting(db,key):
                continue
        agent = api("/agents/"+remote)
        if (agent.get("metadata") or {}).get("corteAgent") != local or agent["adapterType"]!="process":
            raise BridgeError("Confira o adaptador do agente de vídeo no Paperclip.")
        runtime = agent.get("runtimeConfig") or {}
        heartbeat = {**runtime.get("heartbeat",{}),"wakeOnDemand":True}
        api("/agents/"+remote,"PATCH",{"runtimeConfig":{**runtime,"heartbeat":heartbeat},
            "adapterConfig":{**agent["adapterConfig"],"timeoutSec":5400}})
        with database() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",(key,"1"))


def deliver(database, company, item):
    with database() as db:
        job = db.execute("SELECT * FROM jobs WHERE id=?", (item["job"],)).fetchone()
        instance = setting(db, "studio_instance")
    issue = job["paperclip_issue"]
    if job["state"]=="package":
        enable_package_agents(database,company,job)
    if not issue:
        path = "/companies/" + company + "/issues"
        marker = f"corte-{instance}-{job['id']}"
        matches = api(path + "?q=" + quote(marker))
        existing = next((entry for entry in matches if marker in (entry.get("description") or "").splitlines()), None)
        if not existing:
            existing = api(path, "POST", {
                "title": job["topic"], "status": "backlog",
                "assigneeAgentId": worker_agent(database, company, job["coordenador_id"]),
                "description": f"{job['platform']} · "+("Pacote semanal" if job["state"]=="package" else f"{job['seconds']} s")+f"\n\n{job['notes']}\n\n{marker}",
            })
        issue = str(uuid.UUID(existing["id"]))
        with database() as db:
            db.execute("UPDATE jobs SET paperclip_issue=? WHERE id=?", (issue, job["id"]))
    path = "/issues/" + issue
    marker = f"[Corte {instance}/{item['id']}]"
    # A resposta pode ter se perdido depois que o Paperclip gravou o comentário.
    if not any(c["body"].endswith(marker) for c in api(path + "/comments")):
        assignee = worker_agent(database, company, item["owner"])
        version = f"v{item['version']}" if item["version"] else "Briefing"
        api(path, "PATCH", {"status": item["remote_status"], "assigneeAgentId": assignee,
            "comment": f"{item['sender']} → {item['recipient']} · {version}\n\n{item['body']}\n\n{marker}"})
    with database() as db:
        db.execute("UPDATE messages SET pending=0,sync_error='' WHERE id=?", (item["id"],))


def incoming(database, ident):
    with database() as db:
        job = db.execute("SELECT paperclip_issue FROM jobs WHERE id=?", (ident,)).fetchone()
        marker = "[Corte " + setting(db, "studio_instance") + "/"
    if not job or not job["paperclip_issue"]:
        return []
    items = api("/issues/" + job["paperclip_issue"] + "/comments")
    return [{"id": row["id"], "body": row["body"]} for row in items
            if marker not in row["body"].split("\n")[-1]]


def sync(database):
    with lock:
        with database() as db:
            company = setting(db, "paperclip_company")
            rows = list(db.execute("SELECT * FROM messages WHERE pending=1 ORDER BY id LIMIT 100"))
        failed = set()
        for row in rows:
            if row["job"] in failed:
                continue
            try:
                deliver(database, company, row)
            except (BridgeError, KeyError, TypeError, ValueError) as exc:
                failed.add(row["job"])
                with database() as db:
                    db.execute("UPDATE messages SET sync_error=? WHERE id=?", (str(exc)[:450], row["id"]))
        return len(rows), len(failed)


def run(database):
    while True:
        signal.clear()
        count, failures = sync(database)
        if count < 100 or failures:
            # O roteirista do Paperclip entrega em outro processo e só sinaliza pelo SQLite.
            signal.wait(30 if failures else 3)
