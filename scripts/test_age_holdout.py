import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile
import numpy as np
from age_holdout import evaluate
from independent_minutes import fetch


class Validation(unittest.TestCase):
    def test_existing_archive_is_verified_before_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'BTCUSDT-1m-2025-04.zip'
            with zipfile.ZipFile(path,'w') as archive:
                archive.writestr(path.stem+'.csv','open_time,open,high,low,close,volume\n1,2,3,1,1,10\n')
            check = hashlib.sha256(path.read_bytes()).hexdigest()
            Path(str(path)+'.CHECKSUM').write_text(check+'  '+path.name)
            self.assertEqual(fetch(path.parent,'BTC',4)[-1],10)
            path.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'Checksum'):
                fetch(path.parent,'BTC',4)

    def test_flips_and_equal_volume_with_inactive_weeks(self):
        rows = np.array([[10,0,1,1,10,60,.01],[31,1,1,1,1,60,-.02],
                         [61,0,1,1,60,62,-.01],[91,1,1,1,61,92,.02]])
        result = evaluate(rows,0)
        self.assertEqual(result['transitions']['lossToProfit'],1)
        self.assertEqual(result['transitions']['profitToLoss'],1)
        self.assertEqual(sum(r['base']['orders'] for r in result['byTP'].values()),len(rows))
        for key in ('equal','scaled'):
            self.assertEqual(result['total'][key]['exposure'],2.5)
            self.assertEqual(result['weeks'][-1][key]['orders'],0)

    def test_capacity_ties_and_tampered_book(self):
        from check_age_book import check_selection, check_settlements
        events = np.array([[10,s,1,1,10,20,.02] for s in range(5)]+
                          [[20,4,1,1,20,25,-.01],[21,4,1,1,21,30,-.01]])
        selected = events[[0,1,2,3,6]]
        check_selection(events[::-1],selected)
        with self.assertRaisesRegex(ValueError,'admission mismatch'):
            check_selection(events,events[[0,1,2,3,5]])
        actual = evaluate(selected,0)['total']['base']
        with self.assertRaisesRegex(ValueError,'positive'):
            check_settlements(selected,dict(actual,positive=2),1.)
