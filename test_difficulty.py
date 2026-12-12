import unittest

from difficulty import (CURVE_V2, FORMULA_V0, breakdown, designed_curve, formula_errors,
                        gameplay_fingerprint, level_facts, mismatch, move_bounds, rank_among, rank_bands, ranks)
from sim import Level, solve

LOCKED = [10,14,19,23,27,34,12,17,21,26,30,35,39,66,16,21,25,30,44,29,34,38,43,72,22,
          27,32,36,50,36,40,45,50,73,29,34,38,43,57,43,47,52,57,80,36,41,63,48,89,40]
TAGS = {**dict.fromkeys((14, 19, 29, 39, 47), "Hard"), **dict.fromkeys((24, 34, 44, 49), "SuperHard")}


def level(**extra):
    xy = lambda x, y: {"x": x, "y": y}
    return dict(name="t", levelNumber=1, timeLimit=60, difficulty="Easy",
                board=dict(width=3, height=3, blocked=[]),
                blocks=[dict(color="Red", innerColor="Red", cells=[xy(0, 0)], pos=xy(0, 0)),
                        dict(color="Blue", innerColor="Blue", cells=[xy(0, 0)], pos=xy(2, 2))],
                doors=[dict(color="Red", direction="Down", pos=xy(0, -1), length=1),
                       dict(color="Blue", direction="Up", pos=xy(2, 3), length=1)], **extra)


class DifficultyTest(unittest.TestCase):
    def test_rules_rebuild_the_approved_curve(self):
        self.assertEqual(list(designed_curve(TAGS, CURVE_V2).values()), LOCKED)

    def test_tag_never_changes_the_bot_score(self):
        easy, hard = level(), dict(level(), difficulty="SuperHard")
        self.assertEqual(breakdown(level_facts(easy), 2), breakdown(level_facts(hard), 2))
        self.assertEqual(gameplay_fingerprint(easy), gameplay_fingerprint(hard))

    def test_timer_change_is_a_new_version(self):
        self.assertNotEqual(gameplay_fingerprint(level()), gameplay_fingerprint(dict(level(), timeLimit=30)))

    def test_bounds_keep_the_tightest_result(self):
        runs = [dict(moves_lower=19, solution_moves=62), dict(moves_lower=23, solution_moves=29), {}]
        self.assertEqual(move_bounds(runs, 15), (23, 29))
        self.assertEqual(move_bounds([], 15), (15, None))

    def test_exact_solution_sets_the_lower_bound(self):
        bound = [0]
        moves, status, _ = solve(Level(level()), bound=bound)
        self.assertEqual((moves, status, bound[0]), (2, "exact", 2))

    def test_ranks_share_ties_and_skip_missing(self):
        self.assertEqual(ranks({1: 5, 2: 5, 3: 9, 4: None}), {1: 25, 2: 25, 3: 100})

    def test_untested_level_is_placed_among_tested_ones(self):
        self.assertEqual([rank_among(s, [10, 20]) for s in (5, 15, 20, 30)], [0, 50, 75, 100])

    def test_bands_repeat_and_flags_need_a_margin(self):
        facts = {1: level_facts(level()), 2: level_facts(dict(level(), timeLimit=5))}
        bounds = {1: (2, 2), 2: (2, 4)}
        self.assertEqual(rank_bands(facts, bounds), rank_bands(facts, bounds))
        self.assertEqual(mismatch(50, (55, 80)), "")
        self.assertTrue(mismatch(40, (55, 80)))

    def test_all_zero_weights_are_rejected(self):
        self.assertTrue(formula_errors(dict(FORMULA_V0, weights=dict(S=0, G=0, M=0, T=0))))


if __name__ == "__main__":
    unittest.main()
