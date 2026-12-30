"""Time and market identity must survive a replay across revisions."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from x01_match import basket, cut


class Comparison(unittest.TestCase):
    def test_exact_slice(self):
        bars = np.ones((6, 710))
        bars[0] = np.arange(710) * 60000
        end = datetime.fromtimestamp(700 * 60, timezone.utc)
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            cfg = folder / "test.json"
            cfg.write_text(json.dumps({"laneBook": {"symbols": ["B", "A"]}}))
            self.assertEqual(basket(cfg), ["B", "A"])
            for name in basket(cfg):
                np.save(folder / (name + ".npy"), bars)
            target = folder / "matched"
            cut(folder, target, basket(cfg), end, 10, 600)
            np.testing.assert_array_equal(np.load(target / "A.npy"), bars[:, 90:700])
            with self.assertRaises(FileExistsError):
                cut(folder, target, basket(cfg), end, 10, 600)
            with self.assertRaises(ValueError):
                cut(
                    folder,
                    folder / "naive",
                    basket(cfg),
                    end.replace(tzinfo=None),
                    10,
                    600,
                )
            bars[0, 695] += 60000
            np.save(folder / "A.npy", bars)
            with self.assertRaises(ValueError):
                cut(folder, folder / "bad", basket(cfg), end, 10, 600)
            self.assertFalse((folder / "bad").exists())
            for names in (["A", "A"], ["../private"], []):
                cfg.write_text(json.dumps({"laneBook": {"symbols": names}}))
                with self.assertRaises(ValueError):
                    basket(cfg)


if __name__ == "__main__":
    unittest.main()
