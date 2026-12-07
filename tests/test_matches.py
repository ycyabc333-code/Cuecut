import unittest

from cuecut.matches import Kill, Observation, Scene, clip_window, find_matches
from cuecut.media import SECOND


def frame(seconds, scene, kills=None, settlement=None):
    return Observation(round(seconds * SECOND), scene, kills, settlement)


class MatchTests(unittest.TestCase):
    def test_consecutive_matches_apply_inclusive_threshold(self):
        matches = find_matches([
            frame(0, Scene.SELECT),
            frame(1, Scene.PLAY, 11), frame(1.5, Scene.PLAY, 11),
            frame(2, Scene.RESULT, settlement=11), frame(3, Scene.LOBBY),
            frame(5, Scene.SELECT),
            frame(6, Scene.PLAY, 12), frame(6.5, Scene.PLAY, 12),
            frame(7, Scene.RESULT, settlement=12), frame(8, Scene.RETURNING),
            frame(9, Scene.RESULT, settlement=12), frame(10, Scene.LOBBY),
        ], 11 * SECOND)
        self.assertEqual([(m.start, m.end, m.total_kills, m.status) for m in matches], [
            (0, 3 * SECOND, 11, "skip"),
            (5 * SECOND, 8 * SECOND, 12, "keep"),
        ])

    def test_spectated_player_counts_never_become_personal(self):
        match, = find_matches([
            frame(0, Scene.SELECT),
            frame(1, Scene.PLAY, 1), frame(1.5, Scene.PLAY, 1),
            frame(2, Scene.SPECTATE, 13), frame(2.5, Scene.SPECTATE, 14),
            frame(3, Scene.PLAY, 1), frame(3.5, Scene.PLAY, 1),
            frame(4, Scene.RESULT, settlement=1),
            frame(5, Scene.LOBBY),
        ], 6 * SECOND)
        self.assertEqual(match.status, "skip")
        self.assertEqual(match.rises, [])

    def test_result_opens_frame_search_for_last_rapid_kills(self):
        match, = find_matches([
            frame(0, Scene.SELECT),
            frame(1, Scene.PLAY, 10), frame(1.5, Scene.PLAY, 10),
            frame(2, Scene.RESULT), frame(3, Scene.RETURNING),
            frame(4, Scene.RESULT, settlement=12), frame(5, Scene.LOBBY),
        ], 6 * SECOND)
        rise, = match.rises
        self.assertEqual((rise.before, rise.after, rise.first_after), (10, 12, 2 * SECOND))

    def test_first_counter_requires_a_visible_elimination_if_zero_was_hidden(self):
        match, = find_matches([
            frame(0, Scene.SELECT), frame(1, Scene.PLAY),
            frame(29, Scene.PLAY, 1), frame(30, Scene.PLAY, 1),
            frame(31, Scene.RESULT, settlement=1), frame(32, Scene.LOBBY),
        ], 33 * SECOND)
        rise, = match.rises
        self.assertEqual((rise.before, rise.after), (0, 1))
        self.assertTrue(rise.unshown_zero)

    def test_no_verified_total_leaves_match_for_review(self):
        match, = find_matches([
            frame(0, Scene.SELECT), frame(1, Scene.PLAY, 11),
            frame(2, Scene.SPECTATE), frame(10, Scene.RESULT),
            frame(11, Scene.LOBBY),
        ], 12 * SECOND)
        self.assertEqual(match.status, "review")

    def test_windows_keep_exact_offsets_unless_match_boundary_intervenes(self):
        match, = find_matches([
            frame(10, Scene.SELECT), frame(11, Scene.PLAY, 12),
            frame(99, Scene.RESULT, settlement=12), frame(100, Scene.LOBBY),
        ], 101 * SECOND)
        self.assertEqual(clip_window(match, Kill(1, 50 * SECOND)), (20 * SECOND, 55 * SECOND))
        self.assertEqual(clip_window(match, Kill(1, 15 * SECOND)), (10 * SECOND, 20 * SECOND))
        self.assertEqual(clip_window(match, Kill(12, 98 * SECOND)), (68 * SECOND, 100 * SECOND))
