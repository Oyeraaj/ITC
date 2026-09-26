import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai  # noqa: E402
import server  # noqa: E402

NOW = "2026-09-26T10:00:00"


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.no_install = mock.patch.object(ai, "install_in_background", lambda: None)
        cls.no_install.start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = server.App(cls.tmp.name)
        cls.httpd = server.make_server(cls.app, "127.0.0.1", 0)
        cls.base = f"http://127.0.0.1:{cls.app.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()
        cls.no_install.stop()

    def req(self, path, body=None, headers=None, method=None):
        data = None if body is None else json.dumps(body).encode()
        h = {"Content-Type": "application/json"} if body is not None else {}
        h.update(headers or {})
        r = urllib.request.Request(self.base + path, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if "json" in resp.headers.get("Content-Type", "") else raw)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw

    def post(self, path, **body):
        body.setdefault("now", NOW)
        return self.req(path, body)

    # ------------------------------------------------------------------
    def test_static_files(self):
        for path, needle in [("/", b"Lil Brain"), ("/app.js", b"whatNow"), ("/styles.css", b"--primary"),
                             ("/icon.svg", b"<svg"), ("/manifest.webmanifest", b"Lil Brain")]:
            status, body = self.req(path)
            self.assertEqual(status, 200, path)
            self.assertIn(needle, body if isinstance(body, bytes) else json.dumps(body).encode())

    def test_path_traversal_blocked(self):
        status, _ = self.req("/../server.py")
        self.assertEqual(status, 404)
        status, _ = self.req("/%2e%2e/data/secrets.json")
        self.assertEqual(status, 404)

    def test_brain_payload(self):
        status, b = self.req("/api/brain?now=" + NOW)
        self.assertEqual(status, 200)
        for key in ["profile", "goals", "routine", "habits", "state", "stats", "whatnow", "settings"]:
            self.assertIn(key, b)
        self.assertNotIn("anthropic_api_key", json.dumps(b))

    def test_state_toggle_recalculates(self):
        status, r = self.post("/api/state", energy="high")
        self.assertEqual(status, 200)
        self.assertEqual(r["state"]["energy"], "high")
        status, r2 = self.post("/api/state", toggle="overwhelmed")
        self.assertIn("overwhelmed", r2["state"]["flags"])
        self.assertNotEqual(r["whatnow"]["title"], r2["whatnow"]["title"])
        status, r3 = self.post("/api/state", reset=True)
        self.assertEqual(r3["state"], {"energy": "normal", "flags": [], "date": "2026-09-26"})

    def test_whatnow_skip(self):
        _, a = self.post("/api/whatnow")
        _, b = self.post("/api/whatnow", skip=1)
        self.assertNotEqual(a["title"], b["title"])

    def test_habit_toggle_and_streak(self):
        _, b = self.req("/api/brain?now=" + NOW)
        hid = b["habits"][0]["id"]
        # Build a 2-day history, then complete today -> 3-day milestone
        self.post("/api/habits/toggle", habit_id=hid, now="2026-09-24T09:00:00")
        self.post("/api/habits/toggle", habit_id=hid, now="2026-09-25T09:00:00")
        status, r = self.post("/api/habits/toggle", habit_id=hid)
        self.assertEqual(status, 200)
        self.assertTrue(r["completed"])
        self.assertEqual(r["habit"]["streak"], 3)
        self.assertEqual(r["milestone"], 3)
        self.assertIn("on-a-roll", [x["id"] for x in r["new_badges"]])
        status, r = self.post("/api/habits/toggle", habit_id=hid)
        self.assertFalse(r["completed"])
        self.assertEqual(r["habit"]["streak"], 2)
        status, r = self.post("/api/habits/toggle", habit_id="nope")
        self.assertEqual(status, 404)

    def test_session_logging(self):
        status, r = self.post("/api/session", minutes=25, title="Deep work")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(r["stats"]["focus_minutes_today"], 25)
        status, r = self.post("/api/session", minutes="lots")
        self.assertEqual(status, 400)

    def test_offline_chat_adjusts_state_and_saves(self):
        status, r = self.post("/api/chat", message="I'm feeling overwhelmed today")
        self.assertEqual(status, 200)
        self.assertIn("overwhelmed", r["state"]["flags"])
        self.assertTrue(r["status_note"])
        self.assertEqual(r["message"]["role"], "assistant")
        self.assertIn("lighter", r["message"]["content"])
        status, r = self.post("/api/chat", message="Remember that I study best after lunch")
        self.assertIn("I study best after lunch", r["remembered"])
        _, b = self.req("/api/brain?now=" + NOW)
        self.assertTrue(any(m["text"] == "I study best after lunch" for m in b["memories"]))
        self.assertGreaterEqual(len(b["conversations"]), 4)
        self.post("/api/state", reset=True)

    def test_empty_chat_rejected(self):
        status, r = self.post("/api/chat", message="   ")
        self.assertEqual(status, 400)

    def test_claude_mode_uses_ai_and_falls_back(self):
        self.post("/api/settings", settings={"ai_mode": "claude"}, api_key="sk-ant-test-1234567890")
        _, b = self.req("/api/brain?now=" + NOW)
        self.assertTrue(b["settings"]["api_key_set"])
        self.assertNotIn("sk-ant-test-1234567890", json.dumps(b))
        seen = {}

        def fake_claude(api_key, model, context, messages, max_tokens=8000):
            seen.update(key=api_key, model=model, context=context, messages=messages)
            return "Let's do this!\n[[timer:20|Study session]]\n[[remember: has an exam in March]]"

        with mock.patch.object(ai, "chat_claude", side_effect=fake_claude):
            status, r = self.post("/api/chat", message="Help me study")
        self.assertEqual(status, 200)
        self.assertEqual(r["message"]["content"], "Let's do this!")
        self.assertEqual(r["message"]["timer"], {"minutes": 20, "label": "Study session"})
        self.assertIn("has an exam in March", r["remembered"])
        self.assertEqual(seen["key"], "sk-ant-test-1234567890")
        self.assertEqual(seen["model"], "claude-opus-5")
        self.assertEqual(seen["messages"][-1], {"role": "user", "content": "Help me study"})
        self.assertEqual(seen["messages"][0]["role"], "user")
        self.assertIn("Learn a new skill", seen["context"])

        with mock.patch.object(ai, "chat_claude", side_effect=ai.AIError("Claude rejected the API key.")):
            status, r = self.post("/api/chat", message="what should I do now?")
        self.assertEqual(status, 200)
        self.assertIn("rejected", r["notice"])
        self.assertEqual(r["message"]["source"], "offline")
        self.assertTrue(r["message"]["content"])

        status, r = self.post("/api/settings", api_key="not-a-key")
        self.assertEqual(status, 400)
        self.post("/api/settings", settings={"ai_mode": "offline"}, api_key="")
        _, b = self.req("/api/brain?now=" + NOW)
        self.assertFalse(b["settings"]["api_key_set"] and not b["settings"]["api_key_from_env"])

    def test_settings_roundtrip(self):
        _, b = self.req("/api/brain?now=" + NOW)
        habits = [{"id": h["id"], "name": h["name"], "emoji": h["emoji"], "minutes": h["minutes"]} for h in b["habits"]]
        habits.append({"name": "Floss", "emoji": "🦷", "minutes": 2})
        status, r = self.post("/api/settings", profile={"name": "Priya", "about": "Student"},
                              goals=[{"title": "Pass the exam", "priority": 1, "next_step": "Revise chapter 1"}],
                              routine=[{"start": "08:00", "end": "09:00", "title": "Study", "type": "learning"}],
                              habits=habits)
        self.assertEqual(status, 200)
        self.assertEqual(r["profile"]["name"], "Priya")
        self.assertEqual([g["title"] for g in r["goals"]], ["Pass the exam"])
        self.assertEqual(len(r["routine"]), 1)
        self.assertEqual(r["habits"][-1]["name"], "Floss")
        # restore example data for other tests
        self.post("/api/reset")

    def test_export_and_import(self):
        status, raw = self.req("/api/export")
        self.assertEqual(status, 200)
        backup = raw if isinstance(raw, dict) else json.loads(raw)
        backup["profile"]["name"] = "Imported"
        status, r = self.post("/api/import", brain=backup)
        self.assertEqual(status, 200)
        self.assertEqual(r["profile"]["name"], "Imported")
        status, r = self.post("/api/import", brain="nope")
        self.assertEqual(status, 400)

    # ---- security -------------------------------------------------------
    def test_rejects_non_json_posts(self):
        r = urllib.request.Request(self.base + "/api/state", data=b"energy=high",
                                   headers={"Content-Type": "application/x-www-form-urlencoded"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(r, timeout=5)
        self.assertEqual(cm.exception.code, 415)

    def test_rejects_cross_site_origin(self):
        status, _ = self.req("/api/state", {"energy": "high"}, headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)

    def test_rejects_foreign_host_header(self):
        status, _ = self.req("/api/brain", headers={"Host": "evil.example"})
        self.assertEqual(status, 403)

    def test_history_for_ai_is_clean(self):
        convo = [{"role": "assistant", "content": "hi"}, {"role": "user", "content": "a"},
                 {"role": "user", "content": "b"}, {"role": "assistant", "content": "c", "error": True},
                 {"role": "assistant", "content": "d"}]
        self.assertEqual(ai.history_for_ai(convo),
                         [{"role": "user", "content": "a\n\nb"}, {"role": "assistant", "content": "d"}])


if __name__ == "__main__":
    unittest.main()
