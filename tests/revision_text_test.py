import copy,hashlib,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"adapters/python"))
from revision_text import RevisionTextLedger
from text_evidence import TextEvidenceUnavailable
class RevisionTextTests(unittest.TestCase):
    def test_current_history_recall_and_scope(self):
        a,b="a"*40,"b"*40;raw_a=b"pending\r\nold notes\r\n";raw_b=b"passed\nexception remains\npreviously pending\n"
        v={a:{"raw":raw_a,"applicable_last_line":1},b:{"raw":raw_b,"applicable_last_line":2}}
        l=RevisionTextLedger("doc",v,current_revision=b,authorized=True)
        q={"revision":b,"view":"current","first":1,"last":2};receipt=l.query(q)
        self.assertEqual(receipt["result"]["text"],"passed\nexception remains\n");self.assertTrue(l.verify(receipt))
        self.assertEqual(l.query({"revision":a,"view":"historical","first":1,"last":1})["result"]["text"],"pending\r\n")
        self.assertEqual(l.query({"revision":b,"view":"historical","first":3,"last":3})["result"]["text"],"previously pending\n")
        self.assertEqual(l.recall(a,hashlib.sha256(raw_a).hexdigest()),raw_a)
        self.assertEqual(l.recall(b,hashlib.sha256(raw_b).hexdigest()),raw_b)
        for bad in ({**q,"revision":a},{**q,"last":3},{**q,"view":"historical"},{**q,"revision":"unknown"},{**q,"first":True}):
            with self.assertRaises(TextEvidenceUnavailable):l.query(bad)
        with self.assertRaises(TextEvidenceUnavailable):l.query(q,max_output_bytes=4)
        tampered=copy.deepcopy(receipt);tampered["result"]["text"]="fake";self.assertFalse(l.verify(tampered))
        changed=RevisionTextLedger("doc",v,current_revision=a,authorized=True);self.assertFalse(changed.verify(receipt))
        with self.assertRaises(TextEvidenceUnavailable):RevisionTextLedger("doc",v,current_revision=b,authorized=False)
if __name__=="__main__":unittest.main()
