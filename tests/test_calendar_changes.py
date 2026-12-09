import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from meetwise.planner import Planner


class CalendarChangesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, MEETWISE_DB=str(Path(tmp.name) / "calendar.db"),
                         MEETWISE_TEXT_PROVIDER="rules")
        env.start()
        self.addCleanup(env.stop)
        self.app = Planner(SimpleNamespace(mode="mock"))

    def test_seed_edit_conflict_and_release(self):
        exam = next(e for e in self.app.home()["events"] if e["kind"] == "考试")
        command = dict(action="edit", event_key=exam["event_key"], revision=0, title="期末考试",
                       day="2026-12-10", start="19:00", end="20:00", room="S201")
        with self.assertRaisesRegex(ValueError, "冲突"):
            self.app.change_event(command)
        command.update(day="2026-12-08", start="13:00", end="14:00", room="C305")
        self.app.change_event(command)
        with self.assertRaisesRegex(ValueError, "变更"):
            self.app.change_event(command)
        request = {"text": "12月8日13:00到14:00预约自习室，60分钟"}
        self.assertEqual(self.app.plan(request)["status"], "unavailable")
        self.app.change_event(dict(command, action="delete", revision=1))
        self.assertEqual(self.app.plan(request)["status"], "ready")
        self.assertFalse(any(e["kind"] == "考试" for e in self.app.home()["events"]))

    def test_booking_slots_are_independent(self):
        plan = self.app.plan({"text": "考试是12月11日，帮我预约考前两晚自习室，每晚两小时"})
        self.app.confirm(plan["id"], 0)
        first, second = [e for e in self.app.home()["events"] if e["kind"] == "预约"]
        edit = dict(action="edit", event_key=first["event_key"], revision=0,
                    day=first["start"][:10], start="20:00", end="21:00", title="复习", room="Lab 2")
        with self.assertRaisesRegex(ValueError, "教室"):
            self.app.change_event(edit)
        self.app.change_event(dict(edit, room=first["room"]))
        self.app.change_event(dict(edit, action="delete", revision=1))
        self.assertEqual([e for e in self.app.home()["events"] if e["kind"] == "预约"], [second])
        self.assertEqual(self.app.confirm(plan["id"], 0)["status"], "changed")
