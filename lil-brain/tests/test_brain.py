import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain as B  # noqa: E402


def at(stamp):
    return B.Now.parse(stamp)


class TimeHelpers(unittest.TestCase):
    def test_to_minutes_and_format(self):
        self.assertEqual(B.to_minutes("07:30"), 450)
        self.assertIsNone(B.to_minutes("25:00"))
        self.assertIsNone(B.to_minutes("nope"))
        self.assertEqual(B.fmt_minutes(0), "12:00 AM")
        self.assertEqual(B.fmt_minutes(13 * 60 + 5), "1:05 PM")

    def test_overnight_block(self):
        sleep = {"id": "s", "start": "22:30", "end": "06:30", "title": "Sleep", "type": "sleep", "days": []}
        self.assertTrue(B.block_is_active(sleep, at("2026-09-26T23:15:00")))
        self.assertTrue(B.block_is_active(sleep, at("2026-09-26T03:00:00")))
        self.assertFalse(B.block_is_active(sleep, at("2026-09-26T12:00:00")))
        self.assertEqual(B.minutes_left(sleep, at("2026-09-26T23:30:00")), 420)

    def test_weekday_filter(self):
        # 2026-09-26 is a Saturday (weekday 5)
        weekdays_only = {"id": "w", "start": "09:00", "end": "10:00", "title": "Work", "type": "focus", "days": [0, 1, 2, 3, 4]}
        self.assertFalse(B.block_is_active(weekdays_only, at("2026-09-26T09:30:00")))
        self.assertTrue(B.block_is_active(weekdays_only, at("2026-09-28T09:30:00")))


class Streaks(unittest.TestCase):
    def test_current_and_best(self):
        today = dt.date(2026, 9, 26)
        hist = ["2026-09-20", "2026-09-21", "2026-09-22", "2026-09-24", "2026-09-25", "2026-09-26"]
        self.assertEqual(B.current_streak(hist, today), 3)
        self.assertEqual(B.best_streak(hist), 3)

    def test_streak_alive_until_end_of_today(self):
        today = dt.date(2026, 9, 26)
        self.assertEqual(B.current_streak(["2026-09-24", "2026-09-25"], today), 2)
        self.assertEqual(B.current_streak(["2026-09-23", "2026-09-24"], today), 0)

    def test_ignores_garbage(self):
        self.assertEqual(B.best_streak(["bad", None, "2026-01-01"]), 1)

    def test_stats_and_badges(self):
        data = B.default_brain()
        now = at("2026-09-26T10:00:00")
        for h in data["habits"]:
            h["history"] = ["2026-09-24", "2026-09-25", "2026-09-26"]
        data["sessions"] = [{"date": "2026-09-26", "minutes": 25}]
        stats = B.compute_stats(data, now)
        earned = {b["id"] for b in stats["badges"] if b["earned"]}
        self.assertIn("first-step", earned)
        self.assertIn("on-a-roll", earned)
        self.assertIn("perfect-day", earned)
        self.assertIn("focus-starter", earned)
        self.assertNotIn("week-warrior", earned)
        self.assertEqual(stats["points"], 12 * 10 + 25)
        self.assertEqual(stats["habits_done_today"], 4)


class WhatNow(unittest.TestCase):
    def setUp(self):
        self.data = B.default_brain()

    def pick(self, stamp, **state):
        now = at(stamp)
        if state:
            B.apply_state_change(self.data, now, **state)
        return B.what_now(self.data, now)

    def test_always_one_clear_action(self):
        for hour in range(24):
            s = self.pick(f"2026-09-26T{hour:02d}:10:00")
            self.assertTrue(s["title"])
            self.assertTrue(s["detail"])
            self.assertIsInstance(s["minutes"], int)
            self.assertTrue(s["reasons"])

    def test_night_means_sleep(self):
        s = self.pick("2026-09-26T23:40:00")
        self.assertEqual(s["kind"], "sleep")

    def test_high_energy_in_focus_block_targets_top_goal(self):
        s = self.pick("2026-09-26T09:30:00", energy="high")
        self.assertEqual(s["kind"], "goal")
        self.assertIn("Learn a new skill", s["title"])
        self.assertLessEqual(s["minutes"], 50)
        self.assertGreater(s["minutes"], 25)

    def test_overwhelmed_gets_tiny_step(self):
        s = self.pick("2026-09-26T10:00:00", flags_on=["overwhelmed"])
        self.assertEqual(s["kind"], "reset")
        self.assertLessEqual(s["minutes"], 10)

    def test_short_on_time_caps_minutes(self):
        s = self.pick("2026-09-26T15:00:00", flags_on=["short"])
        self.assertLessEqual(s["minutes"], 15)

    def test_tired_is_gentle(self):
        s = self.pick("2026-09-26T15:00:00", energy="tired")
        self.assertLessEqual(s["minutes"], 15)
        self.assertNotEqual(s["kind"], "goal")

    def test_skip_and_exclude(self):
        now = at("2026-09-26T10:00:00")
        first = B.what_now(self.data, now)
        second = B.what_now(self.data, now, skip=1)
        self.assertNotEqual(first["title"], second["title"])
        again = B.what_now(self.data, now, exclude=[first["title"]])
        self.assertNotEqual(again["title"], first["title"])
        wrap = B.what_now(self.data, now, skip=first["total"])
        self.assertEqual(wrap["title"], first["title"])

    def test_empty_brain_still_answers(self):
        data = B.default_brain()
        data["goals"], data["routine"], data["habits"] = [], [], []
        s = B.what_now(data, at("2026-09-26T14:00:00"))
        self.assertEqual(s["kind"], "plan")

    def test_state_expires_next_day(self):
        B.apply_state_change(self.data, at("2026-09-26T10:00:00"), energy="tired", flags_on=["behind"])
        self.assertEqual(B.effective_state(self.data, at("2026-09-26T18:00:00"))["energy"], "tired")
        fresh = B.effective_state(self.data, at("2026-09-27T08:00:00"))
        self.assertEqual(fresh["energy"], "normal")
        self.assertEqual(fresh["flags"], [])

    def test_toggle_flag(self):
        now = at("2026-09-26T10:00:00")
        B.apply_state_change(self.data, now, toggle="behind")
        self.assertIn("behind", B.effective_state(self.data, now)["flags"])
        B.apply_state_change(self.data, now, toggle="behind")
        self.assertNotIn("behind", B.effective_state(self.data, now)["flags"])


class Cleaning(unittest.TestCase):
    def test_clean_routine(self):
        out = B.clean_routine([
            {"start": "9:00", "end": "", "title": "Work", "type": "focus", "days": [0, 1, "x", 9]},
            {"start": "bad", "title": "Nope"},
            {"start": "07:00", "end": "07:00", "title": "Wake", "type": "weird"},
            {"start": "08:00", "title": ""},
        ])
        self.assertEqual([b["title"] for b in out], ["Wake", "Work"])
        self.assertEqual(out[0]["end"], "07:30")
        self.assertEqual(out[0]["type"], "other")
        self.assertEqual(out[1]["start"], "09:00")
        self.assertEqual(out[1]["days"], [0, 1])

    def test_clean_habits_keeps_history(self):
        existing = [{"id": "a", "name": "Water", "history": ["2026-09-25"], "created": "2026-09-01"}]
        out = B.clean_habits([{"id": "a", "name": "Water!!", "minutes": "abc"}, {"name": "New"}], existing)
        self.assertEqual(out[0]["history"], ["2026-09-25"])
        self.assertEqual(out[0]["minutes"], 10)
        self.assertEqual(out[1]["history"], [])
        self.assertTrue(out[1]["id"])

    def test_clean_goals_and_settings(self):
        g = B.clean_goals([{"title": "x", "priority": "9"}, {"title": ""}])
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0]["priority"], 3)
        s = B.clean_settings({"ai_mode": "hack", "claude_model": "evil", "focus_minutes": 1000,
                              "ollama_url": "javascript:alert(1)"}, B.default_brain()["settings"])
        self.assertEqual(s["ai_mode"], "offline")
        self.assertEqual(s["claude_model"], "claude-opus-5")
        self.assertEqual(s["focus_minutes"], 120)
        self.assertEqual(s["ollama_url"], "http://localhost:11434")


class ChatHelpers(unittest.TestCase):
    def test_detect_state(self):
        c = B.detect_state_change("I'm feeling overwhelmed and so tired today")
        self.assertIn("overwhelmed", c["on"])
        self.assertEqual(c["energy"], "tired")
        c = B.detect_state_change("I only have 15 minutes and I'm behind schedule")
        self.assertIn("short", c["on"])
        self.assertIn("behind", c["on"])
        c = B.detect_state_change("What's the capital of France?")
        self.assertEqual(c, {"energy": None, "on": [], "off": []})

    def test_remember(self):
        self.assertEqual(B.remember_request("Remember that I hate mornings"), "I hate mornings")
        self.assertEqual(B.remember_request("note to self: call mum on Sundays"), "call mum on Sundays")
        self.assertIsNone(B.remember_request("Do you remember me?"))

    def test_extract_tags(self):
        text, timer, rem = B.extract_tags("Let's go!\n\n[[timer:25|Write intro]]\n[[remember: likes tea]]")
        self.assertEqual(text, "Let's go!")
        self.assertEqual(timer, {"minutes": 25, "label": "Write intro"})
        self.assertEqual(rem, ["likes tea"])
        text, timer, rem = B.extract_tags("No tags here")
        self.assertIsNone(timer)
        self.assertEqual(rem, [])

    def test_offline_replies(self):
        data = B.default_brain()
        data["profile"]["name"] = "Sam"
        now = at("2026-09-26T10:00:00")
        B.apply_state_change(data, now, flags_on=["overwhelmed"])
        s = B.what_now(data, now)
        reply, timer = B.offline_reply(data, "I'm feeling overwhelmed today", now, s)
        self.assertIn("Sam", reply)
        self.assertIn("lighter", reply)
        self.assertIsNotNone(timer)
        reply, timer = B.offline_reply(data, "I want to kill myself", now, s)
        self.assertIn("14416", reply)
        self.assertIsNone(timer)
        for msg in ["hi", "plan my day", "what should I do now?", "my goals", "habits", "thanks", "blah blah",
                    "I can't focus", "make my day lighter", "I'm sad", "done!"]:
            reply, _ = B.offline_reply(data, msg, now, s)
            self.assertTrue(reply.strip(), msg)

    def test_context_mentions_everything(self):
        data = B.default_brain()
        now = at("2026-09-26T09:30:00")
        B.add_memory(data, "Prefers evening workouts", now)
        ctx = B.build_context(data, now, B.what_now(data, now))
        for bit in ["Learn a new skill", "Deep focus work", "<-- NOW", "Drink 8 glasses", "Prefers evening workouts",
                    "What now?"]:
            self.assertIn(bit, ctx)


class Storage(unittest.TestCase):
    def test_roundtrip_and_backup(self):
        with tempfile.TemporaryDirectory() as d:
            b = B.Brain(d)
            b.data["profile"]["name"] = "Alex"
            b.save()
            again = B.Brain(d)
            self.assertEqual(again.data["profile"]["name"], "Alex")
            self.assertTrue(os.listdir(os.path.join(d, "backups")))

    def test_corrupt_file_is_kept_and_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "brain.json"), "w") as f:
                f.write("{ not json")
            b = B.Brain(d)
            self.assertIn("goals", b.data)
            self.assertTrue(any(n.startswith("brain.broken-") for n in os.listdir(d)))

    def test_migration_adds_missing_keys(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "brain.json"), "w") as f:
                json.dump({"profile": {"name": "Old"}, "settings": {"ai_mode": "offline"}}, f)
            b = B.Brain(d)
            self.assertEqual(b.data["profile"]["name"], "Old")
            self.assertEqual(b.data["goals"], [])
            self.assertEqual(b.data["settings"]["focus_minutes"], 25)


if __name__ == "__main__":
    unittest.main()
