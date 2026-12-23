import hashlib,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"adapters/python"))
from text_evidence import TextEvidence,TextEvidenceUnavailable
class TextEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.raw=b"start\r\nerror[E1]: broken\n  --> src/a.rs:8\r\nhelp: fix it\nwarning: next\nerror: second\nfinished\nlast"
        self.e=TextEvidence("log1",self.raw,authorized=True)
    def test_exact_windows_merged_pages_and_recall(self):
        q={"op":"search","patterns":[{"mode":"prefix","text":"error"}],"before":1,"after":2,"limit":1}
        a=self.e.query(q)
        self.assertEqual(a["result"]["matched_lines"],2)
        self.assertEqual(a["result"]["anchors"],[2])
        self.assertEqual(a["result"]["windows"],[{"first":1,"last":4,"text":"start\r\nerror[E1]: broken\n  --> src/a.rs:8\r\nhelp: fix it\n"}])
        self.assertEqual(a["result"]["next_offset"],1)
        self.assertTrue(self.e.verify(a))
        q["offset"]=1;b=self.e.query(q);self.assertEqual(b["result"]["anchors"],[6])
        q["offset"]=0;q["limit"]=10;q["after"]=4
        merged=self.e.query(q);self.assertEqual(len(merged["result"]["windows"]),1)
        self.assertEqual(merged["result"]["windows"][0]["text"],self.raw.decode())
        self.assertEqual(self.e.recall(hashlib.sha256(self.raw).hexdigest()),self.raw)
        a["result"]["windows"][0]["text"]="tampered"
        self.assertFalse(self.e.verify(a))
    def test_literal_case_sensitive_and_bounds(self):
        result=self.e.query({"op":"search","patterns":[{"mode":"contains","text":"ERROR"}],"case_sensitive":False})
        self.assertEqual(result["result"]["anchors"],[2,6])
        self.assertEqual(self.e.query({"op":"search","patterns":[{"mode":"contains","text":"error.*"}]})["result"]["anchors"],[])
        self.assertEqual(self.e.query({"op":"range","first":8,"last":8})["result"]["text"],"last")
        for q in ({"op":"range","first":0,"last":1},{"op":"search","patterns":[{"mode":"regex","text":".*"}]},{"op":"search","patterns":[{"mode":"contains","text":""}]},{"op":"exec"}):
            with self.assertRaises(TextEvidenceUnavailable):self.e.query(q)
        with self.assertRaises(TextEvidenceUnavailable):self.e.query({"op":"range","first":1,"last":3},max_output_bytes=5)
        with self.assertRaises(TextEvidenceUnavailable):self.e.recall("0"*64)
        with self.assertRaises(TextEvidenceUnavailable):TextEvidence("invalid",b"bad\xff",authorized=True)
        with self.assertRaises(TextEvidenceUnavailable):TextEvidence("invalid",self.raw,authorized=False)
if __name__=="__main__":unittest.main()
