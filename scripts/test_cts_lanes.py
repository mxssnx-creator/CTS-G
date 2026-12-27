import random
import unittest
from cts_forward import allocate
from cts_lanes import PATHS, advance, run_path, passes
from cts_report import validate_ledger


class Ancestors(unittest.TestCase):
    def test_deduplicated_type_votes_and_prior_closes(self):
        configs = [["trend/10", 1, 5, 1, "Fast"], ["trend/20", 1, 5, 1, "Fast"], ["breakout/10", 1, 5, 1, "Fast"]]
        tape = [[t, t, "A", i, 1, "TP"] for t in range(10) for i in [0, 1]]
        tape.extend([[10, 10, "B", 2, 1, "TP"], [10, 10, "C", 0, 1, "TP"]])
        allowed = allocate(tape, configs, "Fast")
        self.assertEqual([(r[0], r[2], r[3]) for r in allowed], [(8, "A", 0), (9, "A", 0), (10, "C", 0)])

    def test_exposure_slots_reserved_through_exit(self):
        configs = [["trend/10", 1, 5, 1, "Fast"]]
        tape = [[t, t + 1, s, 0, 1, "TP"] for t in range(3) for s in "ABCD"]
        admitted = allocate(tape, configs, None)
        self.assertEqual([r[0] for r in admitted], [0, 0, 0, 2, 2, 2])

    def test_axis_can_backfill_with_another_set_on_the_same_symbol(self):
        configs = [["trend/10", 1, 5, 1, "Fast"], ["trend/20", 1, 5, 1, "Fast"]]
        tape = [[0, 3, symbol, i, 1, "TP"] for i in (0, 1) for symbol in "ABCD"]
        allowed = allocate(tape, configs, None, tradable={(0, symbol, 1) for symbol in "ABCD"})
        self.assertEqual([(row[2], row[3]) for row in allowed], [("A", 1), ("B", 1), ("C", 1)])

    def test_strictly_prior_and_complete(self):
        rows = [[0, 1, "A", 1, "TP"], [1, 2, "B", 1, "TP"], [2, 3, "C", 1, "TP"], [3, 4, "D", 1, "TP"]]
        self.assertEqual([x[2] for x in advance(rows, (2, 0, 1), 1, True)], ["D"])

    def test_all_paths_against_plain_entry_walk(self):
        rng = random.Random(236)
        rows = [[t - rng.randrange(5), t, "A", rng.choice([-1, 1, 1, 1]), "X"] for t in range(5, 505)]
        for name, specs in PATHS.items():
            stages, ledger = run_path(rows, name, 12, True)
            validate_ledger(stages, ledger, 12, name)
            tape = rows
            for k, (n, pause, follow) in enumerate(specs):
                admitted = []
                for row in tape:
                    past = [x[3] for x in tape if x[1] < row[0]]
                    cursor = n
                    allow = False
                    while cursor <= len(past):
                        window = past[cursor - n : cursor]
                        allow = window.count(1) >= (1.18 + k * 0.05) * window.count(-1)
                        cursor += follow if allow else pause + 1
                    if allow:
                        admitted.append(row)
                tape = admitted
                self.assertEqual(len(tape), stages[k + 1][0])
            self.assertTrue(tape)
            self.assertEqual(tape, [r[:5] for r in ledger])

    def test_mixed_lanes_cannot_qualify(self):
        stages = [[100, 2, 1, 50]] * 4
        self.assertTrue(passes(stages, 10))
        for index in (1, 2, 3):
            mixed = stages.copy()
            mixed[index] = [100, 1.1, 1, 50]
            self.assertFalse(passes(mixed, 10))


if __name__ == "__main__":
    unittest.main()
