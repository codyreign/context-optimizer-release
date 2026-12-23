import unittest,sys,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"adapters"/"python"))
from evidence_view import EvidenceView, ViewUnavailable

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.raw=b'{"meta":{"x/y":4,"a~b":5},"rows":[{"id":"a","deps":["x","z"],"active":true},{"id":"b","deps":["z"],"active":1},{"id":"c","deps":[],"active":false}]}'
        self.view=EvidenceView("source1",self.raw)
    def test_explicit_pointer_and_exact_selection(self):
        spec=[{"op":"at","path":"/meta/x~1y"},{"op":"at","path":"/meta/a~0b"},{"op":"count","path":"/rows"},{"op":"select","path":"/rows","where":[{"path":"/deps","op":"contains","value":"z"}]}]
        result=self.view.query(spec)
        self.assertEqual([r["value"] for r in result["results"][:3]],[4,5,3])
        self.assertEqual([x["path"] for x in result["results"][3]["matches"]],["/rows/0","/rows/1"])
        self.assertTrue(self.view.verify(result))
        self.assertEqual(self.view.recall(result["source_sha256"]),self.raw)
        with self.assertRaises(ViewUnavailable):self.view.recall("0"*64)
    def test_json_typed_equality_and_no_matches(self):
        s=[{"op":"select","path":"/rows","where":[{"path":"/active","op":"eq","value":True}]}]
        self.assertEqual(self.view.query(s)["results"][0]["matched_count"],1)
        s[0]["where"][0]["value"]="not present"
        self.assertEqual(self.view.query(s)["results"][0]["matches"],[])
    def test_abstain_on_bad_shapes_limits_and_missing_fields(self):
        for s in [
            [{"op":"at","path":"/rows/01"}],
            [{"op":"at","path":"/meta/x~2y"}],
            [{"op":"select","path":"/rows","where":[{"path":"/missing","op":"eq","value":1}]}],
            [{"op":"select","path":"/rows","where":[{"path":"/id","op":"eval","value":"a"}]}],
            [{"op":"count","path":"/meta"}],
            [{"op":"at","path":"","foreign_source":"anything"}]
        ]:
            with self.assertRaises(ViewUnavailable):self.view.query(s)
        with self.assertRaises(ViewUnavailable):self.view.query([{"op":"select","path":"/rows","where":[]}],max_matches=2)
        with self.assertRaises(ViewUnavailable):self.view.query([{"op":"at","path":""}],max_output_bytes=32)
    def test_tamper_and_exact_immutable_bytes(self):
        s=[{"op":"at","path":"/rows/0"}];r=self.view.query(s)
        r["results"][0]["value"]["id"]="modified"
        self.assertFalse(self.view.verify(r))
        self.assertEqual(self.view.query(s)["results"][0]["value"]["id"],"a")
    def test_unsupported_source_abstains(self):
        for raw in [b'{"x":1,"x":2}',b'{"x":1.3}',b'{"__ctx_table_v1__":[]}',b'{"x":"\\ud800"}']:
            with self.assertRaises(ViewUnavailable):EvidenceView("bad",raw)
        with self.assertRaises(ViewUnavailable):EvidenceView("../escape",b'{}')
if __name__=="__main__":unittest.main()
