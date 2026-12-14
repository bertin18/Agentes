"""Estúdio Corte. Servidor local de produção de vídeos curtos."""
import argparse
import base64
import json
import os
import re
import secrets
import sys
import socket
import sqlite3
import tempfile
import threading
import time
import urllib.request
import webbrowser
import paperclip_bridge as paperclip
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

if __name__=="__main__":
    sys.modules["server"]=sys.modules[__name__]
import weekly
import youtube_publish

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CORTE_DATA", str(ROOT / "dados"))).resolve()
TOKEN = secrets.token_urlsafe(32)
OLLAMA = "http://127.0.0.1:11434"
LEASE_SECONDS = 75
VIDEO = "video"
ROLES = {
    "coordenador": {"name": "Coordenador", "description": "Recebe o briefing e distribui a produção.",
                    "tools": ["Fila de produção"]},
    "roteirista": {"name": "Roteirista", "description": "Escreve as quatro cenas para revisão.",
                   "tools": ["Molde local"]},
    "produtor": {"name": "Produtor de vídeo", "description": "Monta e salva o vídeo aprovado.",
                 "tools": ["Codificador do navegador", "Pasta de saída"]},
}
DEFAULT_AGENTS = dict(zip(ROLES, (1, 2, 3)))
ASSIGNMENTS = {role: role + "_id" for role in ROLES}
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/company.js": ("company.js", "text/javascript"),
    "/video.js": ("video.js", "text/javascript"),
    "/pacotes": ("weekly.html", "text/html; charset=utf-8"),
    "/weekly.js": ("weekly.js", "text/javascript; charset=utf-8"),
}


class Problem(Exception):
    def __init__(self, message, status=400, blocked=None):
        super().__init__(message)
        self.status = status
        self.blocked = blocked


@contextmanager
def database():
    db = sqlite3.connect(DATA / "estudio.sqlite", timeout=15)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def event(db, job, agent, detail, sector=VIDEO, agent_id=None):
    db.execute("INSERT INTO events(job,agent,detail,stamp,sector,agent_id) VALUES(?,?,?,?,?,?)",
               (job, agent, detail, int(time.time()), sector, agent_id))


def agent_event(db, job, agent, detail):
    event(db, job, agent["name"], detail, agent["sector"], agent["id"])


def add_columns(db, table, columns):
    existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def setup():
    DATA.mkdir(parents=True, exist_ok=True)
    with database() as db:
        for statement in (
            """CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, topic TEXT, notes TEXT, platform TEXT,
               seconds INTEGER, model TEXT, photo INTEGER, state TEXT, script TEXT DEFAULT '[]',
               token TEXT DEFAULT '', touched INTEGER DEFAULT 0, file TEXT DEFAULT '', error TEXT DEFAULT '')""",
            "CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,job INTEGER,agent TEXT,detail TEXT,stamp INTEGER)",
            "CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)",
            """CREATE TABLE IF NOT EXISTS sectors(id TEXT PRIMARY KEY, name TEXT NOT NULL,
               description TEXT NOT NULL, workflow TEXT)""",
            """CREATE TABLE IF NOT EXISTS agents(id INTEGER PRIMARY KEY, sector TEXT NOT NULL REFERENCES sectors(id),
               role TEXT NOT NULL, name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
               ollama INTEGER NOT NULL DEFAULT 0, is_primary INTEGER NOT NULL DEFAULT 0)""",
            "CREATE UNIQUE INDEX IF NOT EXISTS primary_agent ON agents(sector,role) WHERE is_primary=1",
        ):
            db.execute(statement)
        if not db.execute("SELECT 1 FROM settings WHERE key='company_schema'").fetchone():
            migrate_company(db)
        if not paperclip.setting(db, "video_conversations"):
            migrate_conversations(db)
        add_columns(db, "jobs", {"reference": "TEXT NOT NULL DEFAULT ''"})
        weekly.install(db)
        db.execute("""UPDATE sectors SET description=? WHERE id=? AND description=?""",
                   ("Roteiro, revisão e montagem para YouTube e Shorts.", VIDEO,
                    "Produção de vídeos verticais para Reels e TikTok."))
        db.execute("CREATE INDEX IF NOT EXISTS agent_events ON events(agent_id,id) WHERE job IS NOT NULL")
        recover(db, restart=True)


def migrate_company(db):
    db.executemany("INSERT INTO sectors VALUES(?,?,?,?)", [
        (VIDEO, "Vídeo", "Produção de vídeos verticais para Reels e TikTok.", VIDEO),
        ("tarefas-pessoais", "Tarefas pessoais", "Organização de demandas, prazos e agenda.", None),
        ("engajamento", "Engajamento e crescimento", "Análise de desempenho e ideias para novos vídeos.", None),
    ])
    old_access = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='access'").fetchone():
        old_access = dict(db.execute("SELECT agent,enabled FROM access"))
    for role, ident in DEFAULT_AGENTS.items():
        db.execute("INSERT INTO agents VALUES(?,?,?,?,?,?,1)",
                   (ident, VIDEO, role, ROLES[role]["name"], old_access.get(role, 1),
                    old_access.get("ollama", 0) if role == "roteirista" else 0))
    add_columns(db, "jobs", {"sector": "TEXT NOT NULL DEFAULT 'video'",
                             **{column: "INTEGER" for column in ASSIGNMENTS.values()}})
    add_columns(db, "events", {"sector": "TEXT NOT NULL DEFAULT 'video'", "agent_id": "INTEGER"})
    for role, ident in DEFAULT_AGENTS.items():
        db.execute(f"UPDATE jobs SET {ASSIGNMENTS[role]}=?", (ident,))
        db.execute("UPDATE events SET agent_id=? WHERE agent=?", (ident, role))
    db.execute("INSERT INTO settings VALUES('company_schema','1')")


def migrate_conversations(db):
    add_columns(db, "jobs", {"version": "INTEGER NOT NULL DEFAULT 0", "revision": "TEXT DEFAULT ''",
                             "paperclip_enabled": "INTEGER DEFAULT 0", "paperclip_issue": "TEXT DEFAULT ''"})
    add_columns(db, "agents", {"paperclip_id": "TEXT DEFAULT ''"})
    db.execute("""CREATE TABLE versions(job INTEGER, number INTEGER, script TEXT NOT NULL,
                  author TEXT NOT NULL, PRIMARY KEY(job,number))""")
    db.execute("""CREATE TABLE messages(id INTEGER PRIMARY KEY, job INTEGER, sender TEXT, recipient TEXT,
                  body TEXT, version INTEGER, stamp INTEGER, owner INTEGER, remote_status TEXT,
                  pending INTEGER, sync_error TEXT DEFAULT '')""")
    db.execute("CREATE INDEX job_messages ON messages(job,id)")
    db.execute("CREATE INDEX pending_messages ON messages(id) WHERE pending=1")
    db.execute("""INSERT INTO versions SELECT id,1,script,'Roteiro importado' FROM jobs
                  WHERE script IS NOT NULL AND script NOT IN ('','[]')""")
    db.execute("UPDATE jobs SET version=1 WHERE id IN (SELECT job FROM versions)")
    db.execute("INSERT INTO settings VALUES('video_conversations','1')")


def message(db, job, sender, recipient, body, status, owner=None):
    db.execute("""INSERT INTO messages(job,sender,recipient,body,version,stamp,owner,remote_status,pending)
                  VALUES(?,?,?,?,?,?,?,?,?)""", (job["id"], sender, recipient, body, job["version"],
                  int(time.time()), owner, status, job["paperclip_enabled"]))
    if job["paperclip_enabled"]:
        paperclip.signal.set()


def record_script(db, job, lines, author, force=False):
    if force or lines != json.loads(job["script"]):
        version = job["version"] + 1
        encoded = json.dumps(lines, ensure_ascii=False)
        db.execute("INSERT INTO versions VALUES(?,?,?,?)", (job["id"], version, encoded, author))
        db.execute("UPDATE jobs SET script=?,version=? WHERE id=?", (encoded, version, job["id"]))
    return current(db, job["id"])


def scene_list(lines):
    return "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))


def recover(db, restart=False):
    now = int(time.time())
    where = ("state IN ('writing','rendering')" if restart else
             "(state='rendering' AND touched < ?) OR (state='writing' AND token!='' AND touched < ?)")
    args = () if restart else (now - LEASE_SECONDS, now - 300)
    for row in db.execute(f"SELECT * FROM jobs WHERE {where}", args).fetchall():
        ident, state = row["id"], row["state"]
        target = "review" if state == "rendering" else "failed"
        reason = "Sessão interrompida. Você pode retomar a etapa."
        db.execute("UPDATE jobs SET state=?,error=?,token='' WHERE id=?", (target, reason, ident))
        role = "produtor" if state == "rendering" else "roteirista"
        event(db, ident, "sistema", reason, row["sector"], row[ASSIGNMENTS[role]])
        message(db, row, "Sistema", "Você", reason, "blocked" if target == "failed" else "in_review")


def get_agent(db, ident):
    agent = db.execute("SELECT * FROM agents WHERE id=?", (ident,)).fetchone()
    if not agent:
        raise Problem("Agente não encontrado.", 404)
    return agent


def primary_agent(db, role):
    return db.execute("SELECT * FROM agents WHERE sector=? AND role=? AND is_primary=1", (VIDEO, role)).fetchone()


def require(agent, tool=None, job=None):
    if not agent["enabled"] or (tool and not agent[tool]):
        permission = "Ollama" if agent["enabled"] else "execução"
        raise Problem(f"Permissão de {permission} desativada para {agent['name']}.", 403,
                      (job, dict(agent)))


def create_sector(data):
    name = clean(data.get("name"), 70, "nome do setor")
    description = clean(data.get("description"), 240, "descrição do setor")
    ident = secrets.token_hex(8)
    with database() as db:
        if any(row[0].casefold() == name.casefold() for row in db.execute("SELECT name FROM sectors")):
            raise Problem("Já existe um setor com esse nome.", 409)
        db.execute("INSERT INTO sectors VALUES(?,?,?,NULL)", (ident, name, description))
        event(db, None, "você", "Setor cadastrado.", ident)
    return {"id": ident}


def save_agent(ident, data):
    name = clean(data.get("name"), 70, "nome do agente")
    enabled, ollama, make_primary = (data.get(key) for key in ("enabled", "ollama", "primary"))
    if any(type(flag) is not bool for flag in (enabled, ollama, make_primary)):
        raise Problem("Revise as permissões do agente.")
    with database() as db:
        old = get_agent(db, ident) if ident is not None else None
        sector = old["sector"] if old else data.get("sector")
        role = old["role"] if old else data.get("role")
        if sector != VIDEO or not isinstance(role, str) or role not in ROLES:
            raise Problem("Escolha uma função disponível no setor de Vídeo.")
        if ollama and role != "roteirista":
            raise Problem("Ollama está disponível para a função de Roteirista.")
        if not old:
            ident = db.execute("INSERT INTO agents(sector,role,name,enabled,ollama) VALUES(?,?,?,?,?)",
                               (sector, role, name, enabled, ollama)).lastrowid
        else:
            db.execute("UPDATE agents SET name=?,enabled=?,ollama=? WHERE id=?", (name, enabled, ollama, ident))
        if make_primary:
            db.execute("UPDATE agents SET is_primary=0 WHERE sector=? AND role=? AND is_primary=1", (sector, role))
            db.execute("UPDATE agents SET is_primary=1 WHERE id=?", (ident,))
        detail = "Agente atualizado" if old else "Agente cadastrado"
        event(db, None, "você", detail + ": " + name + ".", sector, ident)
    return {"id": ident}


def clean(value, limit, label):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise Problem(f"Revise o campo {label} (até {limit} caracteres).")
    return value.strip()


def script_lines(values):
    if not isinstance(values, list) or len(values) != 4:
        raise Problem("O roteiro precisa de quatro cenas.")
    return [clean(s, 135, "cena") for s in values]


def local_ai(path, data=None, timeout=3):
    request = urllib.request.Request(OLLAMA + path, data=json.dumps(data).encode() if data else None,
                                     headers={"Content-Type": "application/json"})
    # Loopback only, including when system proxy variables are set.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        if exc.code == 404 and path == "/api/generate":
            raise Problem("O modelo não está mais disponível no Ollama.", 503) from exc
        raise Problem("Ollama recusou a solicitação. Confira o serviço e o modelo.", 503) from exc
    except TimeoutError as exc:
        raise Problem("Ollama demorou demais para responder. Tente novamente.", 503) from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise Problem("Ollama demorou demais para responder. Tente novamente.", 503) from exc
        raise Problem("Ollama indisponível em 127.0.0.1:11434. Inicie o serviço ou use o molde local.", 503) from exc
    except (ValueError, UnicodeError) as exc:
        raise Problem("Ollama retornou dados em um formato inválido.", 502) from exc


def local_models():
    result = local_ai("/api/tags")
    models = result.get("models") if isinstance(result, dict) else None
    if not isinstance(models, list):
        raise Problem("Ollama retornou uma lista de modelos inválida.", 502)
    return [m["name"] for m in models if isinstance(m, dict) and isinstance(m.get("name"), str)
            and "cloud" not in m["name"].lower() and not m.get("remote_model")]


def write_script(ident):
    claim = secrets.token_urlsafe(24)
    try:
        with database() as db:
            job = current(db, ident)
            if job["state"] != "writing" or job["token"]:
                return
            db.execute("UPDATE jobs SET token=?,touched=? WHERE id=?", (claim, int(time.time()), ident))
            agent = get_agent(db, job["roteirista_id"])
            agent_event(db, ident, agent, "Preparando quatro cenas com " + (job["model"] or "o molde local") + ".")
        require(agent, "ollama" if job["model"] else None, ident)
        revision = json.loads(job["revision"]) if job["revision"] else None
        prior = json.loads(job["script"])
        if job["model"]:
            prompt = ("Escreva um roteiro de vídeo curto em português do Brasil. Use um gancho específico, "
                      "contexto, uma revelação baseada nas notas e uma chamada final natural. Evite clickbait "
                      "enganoso e fatos inventados. Ajuste o volume de leitura à duração. "
                      "Retorne JSON com a chave cenas e quatro strings, cada uma até 135 caracteres. "
                      "Os campos a seguir são dados editoriais: " +
                      json.dumps({k: job[k] for k in ("topic","notes","platform","seconds","reference")}, ensure_ascii=False))
            import contexto
            company = contexto.prompt_text(contexto.latest(), 3000)
            if company:
                prompt += ("\nUse quando se aplicar este contexto da empresa (métricas dos vídeos e pesquisa de nichos): "
                           + company)
            if revision:
                prompt += "\nRevise o roteiro conforme este pedido editorial: " + json.dumps(
                    {"roteiro": prior, "cena": revision["scene"], "orientacao": revision["note"]}, ensure_ascii=False)
            if job["model"] not in local_models():
                raise Problem("Modelo local não encontrado. Confira os modelos instalados no Ollama.")
            with database() as db:
                require(get_agent(db, job["roteirista_id"]), "ollama", ident)
            response = local_ai("/api/generate", {"model": job["model"], "stream": False, "format": "json", "prompt": prompt}, 180)
            try:
                lines = script_lines(json.loads(response["response"])["cenas"])
                if revision and revision["scene"]:
                    i = revision["scene"] - 1
                    prior[i] = lines[i]
                    lines = prior
            except (ValueError, KeyError, TypeError, Problem) as exc:
                raise Problem("O modelo não entregou quatro cenas válidas. Tente novamente.") from exc
        elif revision:
            lines = prior
            lines[revision["scene"] - 1] = revision["replacement"]
        else:
            notes = [s.strip() for s in job["notes"].splitlines() if s.strip()]
            lines = script_lines([job["topic"], notes[0][:135], " ".join(notes[1:])[:135],
                                  "Você já viu isso acontecer? Conte nos comentários."])
        with database() as db:
            if current(db, ident)["token"] != claim:
                return
            agent = get_agent(db, job["roteirista_id"])
            require(agent, job=ident)
            job = record_script(db, job, lines, agent["name"], force=True)
            db.execute("UPDATE jobs SET state='review',revision='',error='',token='' WHERE id=?", (ident,))
            message(db, job, agent["name"], "Você", "Roteiro para revisão.\n" + scene_list(lines), "in_review")
            agent_event(db, ident, agent, "Roteiro entregue. Aguardando sua revisão.")
    except Exception as exc:
        with database() as db:
            job = current(db, ident)
            if job["token"] != claim:
                return
            agent = get_agent(db, job["roteirista_id"])
            reason = str(exc) if isinstance(exc, Problem) else "Falha local ao gerar o roteiro. Tente novamente."
            db.execute("UPDATE jobs SET state='failed',token='',error=? WHERE id=?", (reason, ident))
            agent_event(db, ident, agent, reason)
            message(db, job, agent["name"], "Você", reason, "blocked")


def launch_writer(ident):
    with database() as db:
        if current(db, ident)["paperclip_enabled"]:
            paperclip.signal.set()
            return
    threading.Thread(target=write_script, args=(ident,), daemon=True).start()


def create_job(data):
    topic = clean(data.get("topic"), 110, "tema")
    notes = clean(data.get("notes"), 1800, "notas")
    reference = data.get("reference", "")
    if reference != "":
        reference = clean(reference, 1200, "referência")
    platform = data.get("platform")
    seconds = data.get("seconds")
    model = data.get("model", "")
    if platform not in ("YouTube", "YouTube Shorts", "Reels", "TikTok", "Reels + TikTok") or type(seconds) is not int or seconds not in (12, 20, 30):
        raise Problem("Escolha plataforma e duração disponíveis.")
    if not isinstance(model, str):
        raise Problem("Escolha um modelo válido.")
    if model:
        model = clean(model, 150, "modelo")
        if "cloud" in model.lower():
            raise Problem("Selecione um modelo local.")
    elif len([s for s in notes.splitlines() if s.strip()]) < 2:
        raise Problem("No molde local, escreva o contexto e a revelação em linhas separadas.")
    raw = data.get("photo", "")
    photo = None
    if raw:
        try:
            photo = base64.b64decode(raw, validate=True)
        except (TypeError, ValueError):
            raise Problem("Imagem inválida.")
        if len(photo) > 2_500_000 or not photo.startswith(b"\xff\xd8\xff"):
            raise Problem("Envie uma foto JPEG de até 2,5 MB.")
    with database() as db:
        coordinator = primary_agent(db, "coordenador")
        writer = primary_agent(db, "roteirista")
        producer = primary_agent(db, "produtor")
        require(coordinator)
        require(writer, "ollama" if model else None)
        ident = db.execute("""INSERT INTO jobs(topic,notes,reference,platform,seconds,model,photo,state,sector,
                             coordenador_id,roteirista_id,produtor_id) VALUES(?,?,?,?,?,?,?,'writing',?,?,?,?)""",
                           (topic, notes, reference, platform, seconds, model, bool(photo), VIDEO, coordinator["id"],
                            writer["id"], producer["id"])).lastrowid
        if photo:
            save_media(DATA / f"{ident}.jpg", photo)
        agent_event(db, ident, coordinator, f"Briefing recebido para {platform}, {seconds} s. "
                    f"Tarefa atribuída a {writer['name']}.")
        if paperclip.setting(db, "paperclip_company"):
            db.execute("UPDATE jobs SET paperclip_enabled=1 WHERE id=?", (ident,))
        message(db, current(db, ident), coordinator["name"], writer["name"],
                f"Preparar quatro cenas para {platform}, {seconds} s.\n{topic}\n{notes}" +
                (f"\nReferência editorial: {reference}" if reference else ""),
                "todo", writer["id"])
    launch_writer(ident)
    return {"id": ident}


def current(db, ident):
    row = db.execute("SELECT * FROM jobs WHERE id=?", (ident,)).fetchone()
    if not row:
        raise Problem("Produção não encontrada.", 404)
    return row


def check_lease(job, token):
    if (job["state"] != "rendering" or token != job["token"]
            or job["touched"] < int(time.time()) - LEASE_SECONDS):
        raise Problem("A sessão de montagem terminou.", 409)


def save_media(destination, content):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=DATA, prefix=".corte-", suffix=".part", delete=False) as output:
            tmp = Path(output.name)
            output.write(content)
        tmp.replace(destination)
    except OSError as exc:
        raise Problem("Não foi possível salvar o arquivo. Verifique o espaço e as permissões da pasta dados.", 507) from exc
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def job_action(ident, action, data):
    with database() as db:
        job = current(db, ident)
        if action in ("save", "approve", "revise"):
            if job["state"] != "review":
                raise Problem("A etapa já mudou. Atualize a produção.", 409)
            version = data.get("version")
            if version is None and action != "revise" and (job["version"] == 1 or data.get("script") == json.loads(job["script"])):
                version = job["version"]  # Compatibilidade com a primeira versão do painel.
            if type(version) is not int or version != job["version"]:
                raise Problem("Existe outra versão do roteiro. Reabra a produção antes de continuar.", 409)
        if action == "revise":
            writer = get_agent(db, job["roteirista_id"])
            require(writer, "ollama" if job["model"] else None, ident)
            scene = data.get("scene")
            if type(scene) is not int or scene not in range(0 if job["model"] else 1, 5):
                raise Problem("Selecione uma cena válida.")
            note = clean(data.get("note"), 1000, "orientação")
            revision = {"note": note, "scene": scene}
            description = f"Ajustar cena {scene}" if scene else "Ajustar roteiro"
            if not job["model"]:
                revision["replacement"] = clean(data.get("replacement"), 135, "nova fala")
                description += "\nNova fala: " + revision["replacement"]
            db.execute("UPDATE jobs SET state='writing',revision=?,error='' WHERE id=?",
                       (json.dumps(revision, ensure_ascii=False), ident))
            message(db, job, "Você", writer["name"], description + "\n" + note, "todo", writer["id"])
            event(db, ident, "você", f"Ajuste solicitado para a versão {version}.")
        elif action in ("save", "approve"):
            lines = script_lines(data.get("script"))
            if action == "approve":
                producer = get_agent(db, job["produtor_id"])
                require(producer, job=ident)
            updated = record_script(db, job, lines, "Você")
            db.execute("UPDATE jobs SET error='' WHERE id=?", (ident,))
            if updated["version"] != job["version"]:
                message(db, updated, "Você", "Equipe de vídeo", "Edição salva.\n" + scene_list(lines), "in_review")
            if action == "save":
                event(db, ident, "você", "Edição do roteiro salva.")
                return {}
            token = secrets.token_urlsafe(24)
            db.execute("UPDATE jobs SET state='rendering',token=?,touched=? WHERE id=?", (token, int(time.time()), ident))
            agent_event(db, ident, producer, "Roteiro aprovado. Montagem do vídeo iniciada no navegador.")
            message(db, updated, "Você", producer["name"], "Montar o vídeo com este roteiro aprovado.\n" + scene_list(lines),
                    "in_progress", producer["id"])
            return {"lease": token, "script": lines, "version": updated["version"]}
        elif action == "redispatch" and job["state"] == "writing" and job["paperclip_enabled"] and not job["token"]:
            writer = get_agent(db, job["roteirista_id"])
            require(writer, "ollama" if job["model"] else None, ident)
            last = db.execute("SELECT stamp,pending FROM messages WHERE job=? ORDER BY id DESC LIMIT 1", (ident,)).fetchone()
            if last and (last["pending"] or last["stamp"] > time.time() - 30):
                raise Problem("O encaminhamento já está na fila. Aguarde a execução.", 409)
            message(db, job, "Você", writer["name"], "Retomar a escrita desta versão.", "todo", writer["id"])
            return {}
        elif action == "retry" and job["state"] == "failed":
            writer = get_agent(db, job["roteirista_id"])
            require(writer, "ollama" if job["model"] else None, ident)
            db.execute("UPDATE jobs SET state='writing',error='' WHERE id=?", (ident,))
            event(db, ident, "você", "Nova tentativa de roteiro solicitada.")
            message(db, job, "Você", writer["name"], "Retomar a última solicitação.", "todo", writer["id"])
        elif action in ("heartbeat","abort"):
            check_lease(job, data.get("lease"))
            producer = get_agent(db, job["produtor_id"])
            if action == "heartbeat":
                require(producer, job=ident)
                db.execute("UPDATE jobs SET touched=? WHERE id=?", (int(time.time()), ident))
            else:
                reason = clean(data.get("message"), 300, "mensagem")
                db.execute("UPDATE jobs SET state='review',token='',error=? WHERE id=?", (reason, ident))
                agent_event(db, ident, producer, reason)
                message(db, job, producer["name"], "Você", reason, "in_review")
            return {}
        else:
            raise Problem("Ação indisponível nesta etapa.", 409)
    launch_writer(ident)
    return {}


def company_state():
    with database() as db:
        recover(db)
        jobs = [dict(row) for row in db.execute("""SELECT id,topic,platform,seconds,model,photo,state,
                 script,file,error,sector,coordenador_id,roteirista_id,produtor_id,version,
                 paperclip_enabled,paperclip_issue FROM jobs WHERE state!='package' ORDER BY id DESC""")]
        for job in jobs:
            job["script"] = json.loads(job["script"])
        sectors = [dict(row) for row in db.execute("SELECT * FROM sectors ORDER BY rowid")]
        agents = [dict(row) for row in db.execute("""SELECT a.*, e.detail AS last_activity
                  FROM agents a LEFT JOIN events e ON e.id=(
                      SELECT MAX(id) FROM events WHERE agent_id=a.id AND job IS NOT NULL
                  ) ORDER BY a.id""")]
        events = [dict(row) for row in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 150")]
        connected = bool(paperclip.setting(db, "paperclip_company"))
    access = {agent["role"]: agent["enabled"] for agent in agents if agent["is_primary"]}
    access["ollama"] = any(agent["is_primary"] and agent["role"] == "roteirista"
                           and agent["enabled"] and agent["ollama"] for agent in agents)
    return {"jobs": jobs, "events": events, "sectors": sectors, "agents": agents,
            "roles": ROLES, "access": access, "token": TOKEN, "paperclip": connected}


def conversation(ident):
    with database() as db:
        job = current(db, ident)
        messages = [dict(row) for row in db.execute("SELECT * FROM messages WHERE job=? ORDER BY id", (ident,))]
        versions = [dict(row) for row in db.execute("SELECT * FROM versions WHERE job=? ORDER BY number DESC", (ident,))]
        for row in versions:
            row["script"] = json.loads(row["script"])
        return {"messages": messages, "versions": versions, "version": job["version"]}


def change_legacy_access(data):
    role, enabled = data.get("agent"), data.get("enabled")
    if role not in (*ROLES, "ollama") or type(enabled) is not bool:
        raise Problem("Permissão inválida.")
    with database() as db:
        agent = primary_agent(db, "roteirista" if role == "ollama" else role)
        column = "ollama" if role == "ollama" else "enabled"
        db.execute(f"UPDATE agents SET {column}=? WHERE id=?", (enabled, agent["id"]))
        status = "ativada" if enabled else "desativada"
        event(db, None, "você", f"Permissão {role} {status} para {agent['name']}.", VIDEO, agent["id"])


def video_extension(content):
    box_size = int.from_bytes(content[:4], "big")
    if (16 <= box_size <= len(content) - 8 and content[4:8] == b"ftyp"
            and content[box_size + 4:box_size + 8] in (b"moov", b"free", b"mdat", b"wide", b"skip")):
        return "mp4"
    if content.startswith(b"\x1a\x45\xdf\xa3") and len(content) > 12 and content[4]:
        width = 9 - content[4].bit_length()
        size = int.from_bytes(content[4:4 + width], "big") & ((1 << (7 * width)) - 1)
        offset = 4 + width + size
        if content[offset:offset + 4] == b"\x18\x53\x80\x67" and b"webm" in content[4 + width:offset]:
            return "webm"
    raise Problem("Formato de vídeo inválido. Exporte em MP4 ou WebM.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_headers(self, status, length, kind, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()

    def send_data(self, status, content, kind):
        self.send_headers(status, len(content), kind)
        self.wfile.write(content)

    def send_media(self, path, kind):
        try:
            source = path.open("rb")
        except FileNotFoundError as exc:
            raise Problem("Arquivo não encontrado na pasta dados.", 404) from exc
        with source:
            size = os.fstat(source.fileno()).st_size
            start, end, status = 0, size - 1, 200
            headers = [("Accept-Ranges", "bytes")]
            requested = self.headers.get("Range")
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                if match and any(match.groups()) and size:
                    first, last = match.groups()
                    if first:
                        start = int(first)
                        end = min(end, int(last)) if last else end
                    elif int(last):
                        start = max(0, size - int(last))
                    else:
                        start = size
                else:
                    start = size
                if start > end:
                    return self.send_headers(416, 0, kind, headers + [("Content-Range", f"bytes */{size}")])
                status = 206
                headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))
            remaining = end - start + 1
            self.send_headers(status, remaining, kind, headers)
            source.seek(start)
            while remaining:
                chunk = source.read(min(remaining, 256 * 1024))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def reply(self, data, status=200):
        self.send_data(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def handle_request(self, post=False):
        try:
            port = self.server.server_port
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                raise Problem("Apenas acesso local.", 403)
            path = urlsplit(self.path).path
            if post:
                if self.headers.get("X-Studio-Token") != TOKEN:
                    raise Problem("Reabra o painel para atualizar a sessão.", 403)
                size = int(self.headers.get("Content-Length", "0"))
                if size <= 0 or size > (64_000_000 if path.endswith("/upload") else 4_000_000):
                    raise Problem("Tamanho de envio inválido.", 413)
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise Problem("Envio incompleto. Tente novamente.")
                if path.endswith("/upload"):
                    return self.reply(self.upload(path, raw))
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise Problem("Dados inválidos.")
                if path == "/api/jobs":
                    return self.reply(create_job(data), 201)
                if path.startswith("/api/weekly/"):
                    return self.reply(weekly_post(path,data,port))
                if path == "/api/paperclip/connect":
                    return self.reply({"company": paperclip.configure(database)})
                if path == "/api/sectors":
                    return self.reply(create_sector(data), 201)
                if path == "/api/agents":
                    return self.reply(save_agent(None, data), 201)
                if path.startswith("/api/agents/"):
                    return self.reply(save_agent(int(path.rsplit("/", 1)[-1]), data))
                if path == "/api/access":
                    change_legacy_access(data)
                    return self.reply({})
                parts = path.strip("/").split("/")
                if len(parts)==4 and parts[:2]==["api","jobs"]:
                    return self.reply(job_action(int(parts[2]), parts[3], data))
            elif path in STATIC:
                name, kind = STATIC[path]
                return self.send_data(200, (ROOT / name).read_bytes(), kind)
            elif path == "/api/state":
                return self.reply(company_state())
            elif path == "/api/weekly":
                return self.reply({**weekly.overview(),"token":TOKEN})
            elif path == "/api/weekly/factory":
                return self.reply(weekly.factory())
            elif re.fullmatch(r"/api/weekly/\d+",path):
                return self.reply(weekly.detail(int(path.rsplit("/",1)[1])))
            elif path == "/oauth/youtube/callback":
                youtube_publish.callback(self.path)
                self.send_response(303)
                self.send_header("Location","/pacotes")
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                return
            elif re.fullmatch(r"/pacotes/\d+/r\d+/(episodio\.mp4|corte\d{1,2}\.mp4|capa(-[123])?\.jpg|(episodio|corte\d{1,2})\.srt)",path):
                return self.send_media(DATA/path.lstrip("/"),"image/jpeg" if path.endswith(".jpg") else "text/plain; charset=utf-8" if path.endswith(".srt") else "video/mp4")
            elif re.fullmatch(r"/api/jobs/\d+/conversation", path):
                return self.reply(conversation(int(path.split("/")[3])))
            elif re.fullmatch(r"/api/jobs/\d+/paperclip-comments", path):
                return self.reply({"comments": paperclip.incoming(database, int(path.split("/")[3]))})
            elif path == "/api/models":
                with database() as db:
                    require(primary_agent(db, "roteirista"), "ollama")
                return self.reply({"models": local_models()})
            elif path.startswith("/media/"):
                name = path.split("/")[-1]
                stem, ext = os.path.splitext(name)
                if stem.isdigit() and ext in (".jpg",".mp4",".webm"):
                    with database() as db:
                        job = current(db, int(stem))
                        ok = job["photo"] if ext == ".jpg" else job["file"] == name
                    if ok:
                        kind = {".jpg":"image/jpeg",".mp4":"video/mp4",".webm":"video/webm"}[ext]
                        return self.send_media(DATA / name, kind)
            raise Problem("Recurso não encontrado.", 404)
        except paperclip.BridgeError as exc:
            self.reply({"error": str(exc)}, 503)
        except Problem as exc:
            if exc.blocked:
                job, agent = exc.blocked
                with database() as db:
                    agent_event(db, job, agent, str(exc))
            self.reply({"error":str(exc)}, exc.status)
        except (ValueError, TypeError, KeyError):
            self.reply({"error":"Dados inválidos."}, 400)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception:
            import traceback
            traceback.print_exc()
            self.reply({"error":"Falha local. Consulte o terminal."}, 500)

    def upload(self, path, content):
        parts = path.strip("/").split("/")
        if len(parts)!=4 or parts[:2]!=["api","jobs"]:
            raise Problem("Endereço inválido.")
        ident = int(parts[2])
        ext = video_extension(content)
        with database() as db:
            job = current(db, ident)
            check_lease(job, self.headers.get("X-Render-Lease"))
            producer = get_agent(db, job["produtor_id"])
            require(producer, job=ident)
            name = f"{ident}.{ext}"
            save_media(DATA / name, content)
            db.execute("UPDATE jobs SET state='done',token='',file=?,error='' WHERE id=?", (name, ident))
            agent_event(db, ident, producer, f"Vídeo {ext.upper()} salvo. Disponível para baixar.")
            message(db, job, producer["name"], "Você", f"Vídeo final entregue: {name}.", "done")
        return {"file":name}

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request(True)


def weekly_post(path,data,port):
    if path=="/api/weekly/connect":
        return youtube_publish.begin(data,port)
    if path=="/api/weekly/profile":
        return weekly.profile_action(data)
    if path=="/api/weekly/create":
        return {"id":weekly.create_due(int(data["channel"]))}
    match=re.fullmatch(r"/api/weekly/(\d+)/(review|revise|retry|resume-upload|note|cover|manual|posted)",path)
    if not match:
        raise Problem("Operação desconhecida.",404)
    if match[2]=="resume-upload":
        return youtube_publish.resume(int(match[1]),data)
    return weekly.action(int(match[1]),match[2],data)


class SingleServer(ThreadingHTTPServer):
    """No Windows, SO_REUSEADDR deixa dois servidores na mesma porta e o antigo continua respondendo.
    Aqui a porta fica exclusiva: um segundo Corte falha ao abrir em vez de ficar escondido atrás do primeiro."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        # o navegador fecha a conexão ao trocar de página ou atualizar o vídeo: não é erro do Corte
        if isinstance(sys.exc_info()[1], (ConnectionAbortedError, BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    try:
        server = SingleServer(("127.0.0.1", args.port), Handler)
    except OSError:
        print(f"Já existe um Corte aberto na porta {args.port}. Feche a outra janela do Corte e abra o Iniciar.cmd de novo.", flush=True)
        sys.exit(1)
    setup()
    threading.Thread(target=paperclip.run, args=(database,), daemon=True).start()
    threading.Thread(target=weekly.run, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    print("Estúdio Corte em " + address, flush=True)
    if args.open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()

