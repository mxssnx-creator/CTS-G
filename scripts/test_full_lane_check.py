import unittest
import json
from pathlib import Path
from full_lane_check import audit,fixture
from lane_support import support


class FullLaneTests(unittest.TestCase):
    def test_profile_regression_including_distinct_pf_and_open_progress(self):
        rows, grid = fixture()
        expected = json.loads((Path(__file__).resolve().parents[1]/'reports/full-lane-check.json').read_text())
        actual = {name:audit(rows[-70:],profile) for name,profile in grid.profiles().items()}
        self.assertEqual(json.loads(json.dumps(actual)),expected)

    def test_primary_admissions(self):
        rows,grid = fixture()
        result = audit(rows[-70:],grid)
        self.assertEqual(result['openProbe'],(2,2,2,2))
        self.assertEqual(result['counts']['exec']['passed'],118)
        self.assertEqual(result['counts']['exec']['distinct'],6)

    def test_own_samples_separate_from_gate(self):
        rows,grid = fixture()
        result = support(rows[-140:],grid)
        self.assertEqual(result['atLeast'][20],1)
        self.assertEqual(result['maxSamples'],20)
        self.assertEqual(result['valid'],1177)
