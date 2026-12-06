"""Ponto de entrada do adaptador "process" do Paperclip para os agentes de vídeo."""
import os

import paperclip_bridge
import server
import weekly


def run():
    remote_id = os.environ["PAPERCLIP_AGENT_ID"]
    company = os.environ["PAPERCLIP_COMPANY_ID"]
    with server.database() as db:
        if company != paperclip_bridge.setting(db, "paperclip_company"):
            raise RuntimeError("A empresa não corresponde a este estúdio.")
        agent = db.execute("SELECT * FROM agents WHERE paperclip_id=?", (remote_id,)).fetchone()
        if not agent or not agent["enabled"]:
            return
        jobs = list(db.execute("""SELECT id,paperclip_issue FROM jobs WHERE roteirista_id=?
                               AND state='writing' AND paperclip_enabled=1 AND token=''""", (agent["id"],)))
    weekly.dispatch(agent)
    if agent["role"]!="roteirista":
        return
    for job in jobs:
        if not job["paperclip_issue"]:
            continue
        issue = paperclip_bridge.api("/issues/" + job["paperclip_issue"], token=os.environ.get("PAPERCLIP_API_KEY"))
        if issue.get("assigneeAgentId") == remote_id and issue.get("status") in ("todo", "in_progress"):
            server.write_script(job["id"])


if __name__ == "__main__":
    run()
