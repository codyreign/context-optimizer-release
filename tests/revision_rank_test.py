import copy,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"adapters/python"))
from revision_text import RevisionTextLedger
from text_evidence import TextEvidenceUnavailable
class RankTests(unittest.TestCase):
    def test_rank_is_scope_bound_and_exact(self):
        a,b="a"*40,"b"*40
        l=RevisionTextLedger("doc",{a:{"raw":b"raster pending\nolder historical raster pending\n","applicable_last_line":1},b:{"raw":b"raster output passed\r\nqualification remains\r\nraster pending historical\r\n","applicable_last_line":2}},current_revision=b,authorized=True)
        q={"revision":b,"view":"current","query":"raster pending","limit":3};r=l.rank(q)
        self.assertEqual(r["result"],[{"revision":b,"line":1,"text":"raster output passed\r\n"}]);self.assertTrue(l.verify_rank(r))
        self.assertEqual(l.rank({**q,"revision":a,"view":"historical"})["result"][0]["line"],1)
        self.assertEqual(l.rank({**q,"view":"historical"})["result"][0]["line"],3)
        self.assertEqual(l.rank({**q,"query":"unmatched"})["result"],[])
        for bad in ({**q,"revision":a},{**q,"limit":0},{**q,"query":"the and"},{**q,"query":"x"*1025}):
            with self.assertRaises(TextEvidenceUnavailable):l.rank(bad)
        tampered=copy.deepcopy(r);tampered["result"][0]["text"]="changed";self.assertFalse(l.verify_rank(tampered))
        with self.assertRaises(TextEvidenceUnavailable):l.rank(q,max_output_bytes=1)
if __name__=="__main__":unittest.main()
