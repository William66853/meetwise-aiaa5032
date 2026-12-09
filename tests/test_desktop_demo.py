import unittest
from unittest.mock import patch
from meetwise.load_demo import LoadDemo


class LoadDemoTest(unittest.TestCase):
    def test_same_arrivals_and_bounded_complete_run(self):
        demo = LoadDemo()
        with patch("meetwise.load_demo.time.monotonic", return_value=100):
            demo.state("start")
        with patch("meetwise.load_demo.time.monotonic", return_value=180):
            s = demo.state()
        self.assertEqual(s["phase"], "done")
        self.assertEqual(s["offered"], 60)
        for policy in ("agent", "fixed"):
            self.assertEqual(s[policy]["completed"], s["offered"])
            self.assertEqual(s[policy]["waiting"] + s[policy]["running"], 0)
        self.assertEqual(s["agent"]["width"], s["fixed"]["width"])
        self.assertEqual(s["agent"]["budget"], s["fixed"]["budget"])
        self.assertTrue({"短输入优先", "久等优先"} <= {v["reason"] for v in demo.actions})
        self.assertLess(s["agent"]["short_avg"], s["fixed"]["short_avg"])
        self.assertLess(s["agent"]["avg"], s["fixed"]["avg"])

    def test_pause_resume_and_repeat(self):
        demo = LoadDemo()
        with patch("meetwise.load_demo.time.monotonic", return_value=10):
            demo.state("start")
        with patch("meetwise.load_demo.time.monotonic", return_value=18):
            paused = demo.state("pause")
        with patch("meetwise.load_demo.time.monotonic", return_value=80):
            self.assertEqual(paused, demo.state())
            self.assertEqual(demo.state("start")["t"], paused["t"])
        with patch("meetwise.load_demo.time.monotonic", return_value=81):
            self.assertEqual(demo.state()["t"], paused["t"] + 1)
            restarted = demo.state("restart")
        self.assertEqual(restarted["offered"], 1)
        self.assertEqual(restarted["actions"], [])
