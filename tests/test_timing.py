import unittest

import numpy as np

from video2agent.timing import measure_window, track_patch


class TimingTests(unittest.TestCase):
    def test_nonuniform_and_short_pulse(self):
        im = np.zeros((50, 80), np.uint8)
        on = im.copy()
        on[20:30, 10:20] = 180
        r = measure_window([(1000, im), (1125, on), (1133.3, im)], start_ms=1000, end_ms=1200)
        self.assertEqual([(e["ms"], e["kind"], e["cell"]) for e in r["edges"]],
                         [(1125, "rise", [2, 1]), (1133.3, "fall", [2, 1])])
        self.assertEqual(r["coverage"]["max_gap_ms"], 125)
        self.assertIsNone(r["coverage"]["audio_ms"])

    def test_sound_between_bins_and_delayed_audio(self):
        x = np.zeros(1600)
        x[64:864] = np.sin(2 * np.pi * 1200 * np.arange(800) / 16000) * .5
        r = measure_window([], start_ms=1000, end_ms=1500, audio=x, audio_start_ms=1150)
        self.assertEqual(len(r["sounds"]), 1)
        self.assertAlmostEqual(r["sounds"][0]["ms"], 1154, delta=.2)
        self.assertEqual(r["sounds"][0]["hz"], 1200)
        self.assertEqual(r["coverage"]["frames"], 0)

    def test_missing_and_silent_are_different(self):
        payload = measure_window([], start_ms=0, end_ms=250, audio=np.zeros(4000))
        self.assertEqual(payload["sounds"], [])
        self.assertEqual(payload["coverage"]["audio_ms"], [0, 250])

    def test_limits(self):
        im = np.zeros((10, 16), np.uint8)
        r = measure_window(((t, im + 200 * (t % 2)) for t in range(1005)),
                           start_ms=0, end_ms=2000, budget=3)
        self.assertEqual(len(r["edges"]), 3)
        self.assertEqual(r["coverage"]["edges_dropped"], 996)
        self.assertTrue(r["coverage"]["frame_cap"])
        for end in (0, 8001, float("nan")):
            with self.assertRaises(ValueError):
                measure_window([], start_ms=0, end_ms=end)
        with self.assertRaises(ValueError):
            measure_window([(10, im), (10, im)], start_ms=0, end_ms=100)
        with self.assertRaises(ValueError):
            measure_window([], start_ms=0, end_ms=100, audio=np.full(400, np.nan))

    @staticmethod
    def frame(*positions):
        im = np.zeros((60, 120), np.uint8)
        for index, x in enumerate(positions):
            im[26:35, x-3:x+4] = 200 - 7 * index
            im[28:30, x:x+2] = 0
        return im

    def test_turn_and_stop(self):
        xs = [30, 35, 40, 45, 50, 42, 42, 42, 42]
        r = track_patch(((10*i, self.frame(x)) for i, x in enumerate(xs)), center=(30, 30))
        self.assertIsNone(r["stop"])
        self.assertIn((40, 50, 30), r["path"])
        self.assertIn((50, 42, 30), r["path"])

    def test_curved_track_keeps_turns_with_same_point_budget(self):
        from video2agent.timing import _polyline

        t = np.arange(120) * 30.
        x = np.round(55 + 13 * np.sin(t / 124) + 6 * np.cos(t / 54))
        y = np.round(30 + 6 * np.cos(t / 110))
        pts = list(zip(t, x, y))
        result = _polyline(pts, "lost", 16)
        self.assertEqual(result["stop"], "lost")
        self.assertEqual(len(result["path"]), 16)
        self.assertEqual(result["path"][::15], [pts[0], pts[-1]])
        times, px, py = np.asarray(result["path"]).T
        error = np.hypot(x - np.interp(t, times, px), y - np.interp(t, times, py))
        self.assertLess(float(np.mean(error ** 2)), 7)
        self.assertAlmostEqual(result["max_error_px"], error.max(), places=3)

    def test_bounded_polyline_preserves_actual_times_and_simple_motion(self):
        from video2agent.timing import _polyline

        pts = [(1_000_000. + i * 7.5 + (i % 3), i % 40, 20) for i in range(1000)]
        for budget in (2, 16, 64):
            path = _polyline(pts, None, budget)["path"]
            self.assertLessEqual(len(path), budget)
            self.assertEqual(path, sorted(set(path)))
            self.assertTrue(set(path) <= set(pts))
        still = [(ts, 10, 20) for ts, _, _ in pts]
        self.assertEqual(_polyline(still, None, 16)["path"], [still[0], still[-1]])

    def test_ambiguous_or_lost(self):
        for im, reason in [(self.frame(30, 45), "ambiguous"), (self.frame(), "lost")]:
            r = track_patch([(0, self.frame(35)), (10, im)], center=(35, 30), search=16)
            self.assertEqual(r["stop"], reason)
            self.assertEqual(r["frames"], 1)
        self.assertEqual(track_patch([(0, self.frame())], center=(20, 30))["stop"], "flat")

    def test_flat_seed_returns_a_labelled_candidate(self):
        frames = [(i * 30, self.frame(43+i)) for i in range(24)]
        r = track_patch(iter(frames), center=(26, 25))
        self.assertTrue(r["candidate_only"])
        self.assertEqual(r["seed_px"], (26, 25))
        self.assertEqual(r["frames"], len(frames))
        self.assertLessEqual(abs(r["path"][0][1] - 43), 4)
        self.assertEqual(r["path"][-1][1] - r["path"][0][1], 23)

    def test_flat_seed_refuses_static_or_multiple_targets(self):
        for targets, reason in [((38,), "flat"), ((38, 80), "ambiguous")]:
            frames = []
            for i in range(10):
                im = self.frame(*targets)
                frames.append((i, np.roll(im, i, axis=0) if len(targets) > 1 else im))
            r = track_patch(frames, center=(59, 30))
            self.assertEqual(r["stop"], reason)
            self.assertFalse(r["path"])

    def test_anchor_rejects_cumulative_drift(self):
        frames = [(i, self.frame(30) + i * 5) for i in range(12)]
        r = track_patch(frames, center=(30, 30))
        self.assertEqual(r["stop"], "lost")
        self.assertLess(r["frames"], len(frames))

    def test_candidate_preview_validates_bounds(self):
        frames = [(0, self.frame(40)), (1, self.frame(41)), (2, self.frame(42))]
        r = track_patch([*frames, (8000, self.frame(43))], center=(23, 30))
        self.assertEqual(r["stop"], "limit")
        self.assertEqual(r["frames"], 3)
        with self.assertRaises(ValueError):
            track_patch([*frames, (1, self.frame(44))], center=(23, 30))
