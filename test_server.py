import json
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import server


BRIEF = {"topic": "Como criar suspense com dois planos?", "notes": "A porta se abre.\nCorte para a reação.",
         "platform": "Reels", "seconds": 12}
SCENES = ["Gancho revisado", "Contexto", "Revelação", "Chamada"]

# Small container fixtures exercise the upload and retrieval path without a browser encoder.
MP4 = b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00\x00\x00\x00\x08moov"
WEBM = b"\x1a\x45\xdf\xa3\x87\x42\x82\x84webm\x18\x53\x80\x67\x80"


class CompanyTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enter_data_dir()
        self.data = Path(tmp.name)
        self.http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(self.close_server, thread)

    def enter_data_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = patch.object(server, "DATA", Path(tmp.name))
        override.start()
        self.addCleanup(override.stop)
        return tmp

    def close_server(self, thread):
        self.http.shutdown()
        thread.join(timeout=3)
        self.http.server_close()

    def request(self, path, payload=None, headers=None, status=200):
        connection = HTTPConnection("127.0.0.1", self.http.server_port, timeout=3)
        request_headers = {"X-Studio-Token": server.TOKEN, **(headers or {})}
        data = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        try:
            connection.request("GET" if payload is None else "POST", path, data, request_headers)
            response = connection.getresponse()
            content = response.read()
            if response.headers.get_content_type() == "application/json":
                content = json.loads(content)
            self.assertEqual(response.status, status, content)
            return content
        finally:
            connection.close()

    def wait_job(self, ident, expected):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            state = self.request("/api/state")
            job = next(job for job in state["jobs"] if job["id"] == ident)
            if job["state"] == expected:
                return job
            time.sleep(0.02)
        self.fail(f"Estado esperado: {expected}. Último estado: {job}")

    def create_job(self, **changes):
        return self.request("/api/jobs", {**BRIEF, **changes}, status=201)["id"]

    def approve(self, ident):
        return self.request(f"/api/jobs/{ident}/approve", {"script": SCENES})["lease"]

    def test_full_video_flow_and_download(self):
        server.setup()
        ident = self.create_job()
        self.wait_job(ident, "review")
        self.request(f"/api/jobs/{ident}/save", {"script": SCENES})
        self.assertEqual(self.wait_job(ident, "review")["script"], SCENES)
        lease = self.approve(ident)
        base = f"/api/jobs/{ident}/"
        self.request(base + "heartbeat", {"lease": lease})
        self.request(base + "upload", b"invalid", {"X-Render-Lease": lease}, status=400)
        self.request(base + "upload", MP4, {"X-Render-Lease": "incorrect"}, status=409)
        saved = self.request(base + "upload", MP4, {"X-Render-Lease": lease})
        self.assertEqual(self.wait_job(ident, "done")["file"], saved["file"])
        self.assertEqual(self.request("/media/" + saved["file"]), MP4)
        self.assertEqual(self.request("/media/" + saved["file"], headers={"Range": "bytes=4-7"}, status=206), b"ftyp")
        self.assertEqual(self.request("/media/" + saved["file"], headers={"Range": "bytes=-4"}, status=206), b"moov")
        self.request("/media/" + saved["file"], headers={"Range": "bytes=99-"}, status=416)
        self.assertEqual(list(self.data.glob("*.part")), [])
        self.assertEqual(server.video_extension(WEBM), "webm")

    def test_youtube_brief_and_editorial_reference(self):
        server.setup()
        reference = "Referência de montagem: segure o primeiro plano."
        for platform in ("YouTube", "YouTube Shorts"):
            with self.subTest(platform=platform):
                ident = self.create_job(platform=platform, reference=reference)
                job = self.wait_job(ident, "review")
                self.assertEqual(job["platform"], platform)
                self.assertNotIn(reference, "".join(job["script"]))
                briefing = self.request(f"/api/jobs/{ident}/conversation")["messages"][0]["body"]
                self.assertIn(reference, briefing)
                self.assertIn(platform, briefing)

    def test_agent_assignment_and_suspended_permission(self):
        server.setup()
        first = self.create_job()
        self.wait_job(first, "review")
        sector = self.request("/api/sectors", {"name": "Operações", "description": "Demandas locais"}, status=201)
        self.assertIsNone(next(s["workflow"] for s in self.request("/api/state")["sectors"] if s["id"] == sector["id"]))
        data = {"name": "Segundo produtor", "role": "produtor", "sector": "video",
                "enabled": False, "ollama": False, "primary": True}
        agent = self.request("/api/agents", data, status=201)["id"]
        second = self.create_job()
        self.assertEqual(self.wait_job(first, "review")["produtor_id"], 3)
        self.assertEqual(self.wait_job(second, "review")["produtor_id"], agent)
        self.request(f"/api/jobs/{second}/approve", {"script": SCENES}, status=403)
        state = self.request("/api/state")
        self.assertTrue(any(event["agent_id"] == agent and event["job"] == second
                            and "desativada" in event["detail"] for event in state["events"]))
        self.request(f"/api/agents/{agent}", {**data, "enabled": True, "primary": False})
        self.approve(second)
        self.approve(first)

    def test_expired_and_interrupted_mounts(self):
        server.setup()
        ident = self.create_job()
        self.wait_job(ident, "review")
        lease = self.approve(ident)
        with server.database() as db:
            db.execute("UPDATE jobs SET touched=0 WHERE id=?", (ident,))
        base = f"/api/jobs/{ident}/"
        self.request(base + "upload", WEBM, {"X-Render-Lease": lease}, status=409)
        self.assertIn("interrompida", self.wait_job(ident, "review")["error"])
        lease = self.approve(ident)
        server.setup()
        self.wait_job(ident, "review")
        self.request(base + "heartbeat", {"lease": lease}, status=409)

    def test_scene_revision_and_approved_delivery(self):
        server.setup()
        ident = self.create_job()
        first = self.wait_job(ident, "review")
        base = f"/api/jobs/{ident}/"
        request = {"version": 1, "scene": 2, "note": "Use uma ação visível.", "replacement": "Uma mão gira a maçaneta."}
        self.request(base + "revise", request)
        second = self.wait_job(ident, "review")
        expected = first["script"][:]
        expected[1] = request["replacement"]
        self.assertEqual(second["script"], expected)
        self.assertEqual(second["version"], 2)
        self.request(base + "approve", {"version": 1, "script": first["script"]}, status=409)
        approved = self.request(base + "approve", {"version": 2, "script": expected})
        self.request(base + "approve", {"version": 2, "script": expected}, status=409)
        self.assertEqual(approved["script"], expected)
        self.request(base + "upload", MP4, {"X-Render-Lease": approved["lease"]})
        history = self.request(base + "conversation")
        self.assertEqual([v["script"] for v in history["versions"]], [expected,first["script"]])
        self.assertEqual(history["messages"][-1]["version"], 2)
        self.assertEqual([m["remote_status"] for m in history["messages"]],
                         ["todo","in_review","todo","in_review","in_progress","done"])

    def test_paperclip_dispatch_recovers_after_ack_loss(self):
        server.setup()
        company = "04712960-917a-4b1d-9242-c6de086cabb0"
        issue = "618ee83c-23bb-4510-9a37-e54a3dde1839"
        writer = "2bd0437c-8a8b-48ab-9927-80cbd789219f"
        coordinator = "9ca5ba82-a6b8-4874-ac42-12d13c217d93"
        comments = []
        def remote(path, method="GET", data=None, **kwargs):
            if path.endswith("/agents"):
                return [] if method == "GET" else {"id": writer if data["title"] == "roteirista" else coordinator}
            if "?q=" in path:
                return []
            if path.endswith("/issues"):
                return {"id": issue}
            if path.endswith("/comments"):
                return comments
            if method == "PATCH":
                comments.append({"id":"example","body":data["comment"]})
                raise server.paperclip.BridgeError("Resposta interrompida")
            self.fail(path)
        with server.database() as db:
            db.executemany("INSERT INTO settings VALUES(?,?)", [("paperclip_company",company),("studio_instance","test")])
        ident = self.create_job()
        self.assertEqual(self.wait_job(ident, "writing")["version"], 0)
        with patch.object(server.paperclip, "api", side_effect=remote):
            self.assertEqual(server.paperclip.sync(server.database), (1,1))
            self.assertTrue(self.request(f"/api/jobs/{ident}/conversation")["messages"][0]["sync_error"])
            self.assertEqual(server.paperclip.sync(server.database), (1,0))
            self.assertEqual(len(comments), 1)
            self.assertEqual(self.request(f"/api/jobs/{ident}/paperclip-comments")["comments"], [])
        import paperclip_worker
        with patch.dict(server.os.environ, {"PAPERCLIP_AGENT_ID":writer,"PAPERCLIP_COMPANY_ID":company}):
            with patch.object(server.paperclip,"api",return_value={"assigneeAgentId":writer,"status":"todo"}):
                paperclip_worker.run()
                paperclip_worker.run()
        self.assertEqual(self.wait_job(ident,"review")["version"],1)

    def test_legacy_database_migration_is_repeatable(self):
        with closing(sqlite3.connect(self.data / "estudio.sqlite")) as db:
            db.executescript("""
                CREATE TABLE access(agent TEXT PRIMARY KEY, enabled INTEGER NOT NULL);
                CREATE TABLE jobs(id INTEGER PRIMARY KEY, topic TEXT, notes TEXT, platform TEXT,
                  seconds INTEGER, model TEXT, photo INTEGER, state TEXT, script TEXT DEFAULT '[]',
                  token TEXT DEFAULT '', touched INTEGER DEFAULT 0, file TEXT DEFAULT '', error TEXT DEFAULT '');
                CREATE TABLE events(id INTEGER PRIMARY KEY,job INTEGER,agent TEXT,detail TEXT,stamp INTEGER);
                INSERT INTO access VALUES('produtor',0),('ollama',1);
                INSERT INTO jobs(id,topic,platform,seconds,state,file) VALUES(7,'Antigo','Reels',12,'done','7.mp4');
                INSERT INTO events VALUES(1,7,'produtor','Vídeo salvo.',1);
            """)
        (self.data / "7.mp4").write_bytes(MP4)
        server.setup()
        server.setup()
        state = self.request("/api/state")
        self.assertEqual(len(state["sectors"]), 3)
        self.assertEqual(len(state["agents"]), 3)
        self.assertEqual(state["jobs"][0]["sector"], "video")
        self.assertEqual(state["jobs"][0]["produtor_id"], 3)
        self.assertEqual(state["events"][0]["agent_id"], 3)
        self.assertFalse(state["access"]["produtor"])
        self.assertTrue(state["access"]["ollama"])
        self.assertEqual(self.request("/media/7.mp4"), MP4)

    def test_ollama_failure_and_retry(self):
        server.setup()
        self.request("/api/agents/2", {"name": "Roteirista", "enabled": True, "ollama": True, "primary": False})
        with patch.object(server, "local_ai", return_value={"models": []}):
            ident = self.create_job(model="modelo:local")
            self.assertIn("não encontrado", self.wait_job(ident, "failed")["error"])
        replies = [{"models": [{"name": "modelo:local"}]}, {"response": json.dumps({"cenas": SCENES})}]
        with patch.object(server, "local_ai", side_effect=replies):
            self.request(f"/api/jobs/{ident}/retry", {})
            self.assertEqual(self.wait_job(ident, "review")["script"], SCENES)


if __name__ == "__main__":
    unittest.main()
