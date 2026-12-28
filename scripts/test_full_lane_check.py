import unittest
from full_lane_check import audit,fixture
from lane_support import support


class FullLaneTests(unittest.TestCase):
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
