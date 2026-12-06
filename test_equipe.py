import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import equipe_paperclip as equipe
import server


class FakePaperclip:
    def __init__(self):
        self.agents, self.routines, self.triggers, self.issues, self.patches = [], [], [], [], []

    def __call__(self, path, method="GET", data=None, token=None):
        if path.endswith("/agents") and method == "GET":
            return list(self.agents)
        if path.endswith("/agents"):
            self.agents.append({**data, "id": "a%d" % len(self.agents)})
            return self.agents[-1]
        if path.endswith("/routines") and method == "GET":
            return list(self.routines)
        if path.endswith("/routines"):
            self.routines.append({**data, "id": "r%d" % len(self.routines)})
            return self.routines[-1]
        if path.endswith("/triggers"):
            self.triggers.append(data)
            return {}
        if path.endswith("/issues") and method == "GET":
            return list(self.issues)
        if path.endswith("/issues"):
            self.issues.append({**data, "id": "i%d" % len(self.issues)})
            return self.issues[-1]
        if method == "PATCH":
            self.patches.append((path, data))
            for issue in self.issues:
                if path == "/issues/" + issue["id"]:
                    issue["status"] = data["status"]
            return {}
        raise AssertionError(path)


class EquipeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = patch.object(server, "DATA", Path(tmp.name))
        override.start()
        self.addCleanup(override.stop)
        server.setup()
        with server.database() as db:
            db.execute("INSERT INTO settings VALUES('paperclip_company','c1')")
        self.remote = FakePaperclip()
        api = patch.object(equipe.paperclip_bridge, "api", side_effect=self.remote)
        api.start()
        self.addCleanup(api.stop)

    def test_create_is_repeatable(self):
        self.assertEqual(equipe.main(["x", "criar"]), 0)
        self.assertEqual(equipe.main(["x", "criar"]), 0)
        self.assertEqual(len(self.remote.agents), len(equipe.TEAM))
        self.assertEqual(len(self.remote.routines), 2)
        self.assertTrue(all(t["timezone"] == "America/Sao_Paulo" for t in self.remote.triggers))
        byname = {a["name"]: a for a in self.remote.agents}
        self.assertEqual(byname["Pesquisador de demanda"]["reportsTo"], byname["Líder de pesquisa de nichos"]["id"])
        self.assertEqual(byname["Coletor de métricas"]["adapterType"], "process")
        self.assertEqual(byname["Analista de métricas"]["adapterType"], "claude_local")
        self.assertIn("AGENTS.md", byname["Analista de métricas"]["instructionsBundle"]["files"])

    def test_collect_sends_report_to_analyst(self):
        equipe.main(["x", "criar"])
        with server.database() as db:
            db.execute("""INSERT INTO pieces(package,kind,version,status,title,slot,remote,metrics)
                VALUES(1,'corte1',1,'published','O trem dos sons','2030-05-04T10:00:00-03:00','vid',?)""",
                (json.dumps({"7": {"totals": [[120, 30, 15]], "retention": [[0.25, 0.8], [0.5, 0.6], [0.75, 0.4]], "revenueBRL": None}}),))
            db.execute("INSERT INTO packages(id,channel,week,job,phase) VALUES(1,1,'2030-05-04',1,'review')")
        ids = {a["metadata"]["corteEquipe"]: a["id"] for a in self.remote.agents}
        self.remote.issues.append({"id": "routine", "assigneeAgentId": ids["coletor"], "status": "todo"})
        env = {"PAPERCLIP_AGENT_ID": ids["coletor"], "PAPERCLIP_COMPANY_ID": "c1"}
        with patch.dict(equipe.os.environ, env):
            equipe.collect()
            equipe.collect()
        sent = [i for i in self.remote.issues if i.get("assigneeAgentId") == ids["metricas"]]
        self.assertEqual(len(sent), 1)
        self.assertIn("| Oficina de Ritmos | corte1 | O trem dos sons | 2030-05-04 | 7 dias | 120 | 30 | 15 | 80%/60%/40% |", sent[0]["description"])
        self.assertEqual(self.remote.patches[0][1]["status"], "done")


if __name__ == "__main__":
    unittest.main()
