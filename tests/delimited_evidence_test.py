import hashlib,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"adapters/python"))
from delimited_evidence import DelimitedEvidence,DelimitedUnavailable

class DelimitedTests(unittest.TestCase):
    def setUp(self):
        self.raw=b'US\tmp3\tAlpha\nCA\taac\tBeta\nUS\t\tGamma\nUS\tmp3\tDelta\r\n'
        self.v=DelimitedEvidence("stations",self.raw,columns=["region","format","name"],dialect="literal_tsv",authorized=True)
    def test_exact_counts_pages_and_recall(self):
        q={"op":"group_count","by":["region"],"where":[{"field":"format","op":"nonempty"}],"limit":1}
        first=self.v.query(q);self.assertEqual(first["result"]["matched_rows"],3)
        self.assertEqual(first["result"]["groups"],[{"values":["US"],"count":2}])
        self.assertEqual(first["result"]["next_offset"],1)
        self.assertTrue(self.v.verify(first))
        q["offset"]=1;self.assertEqual(self.v.query(q)["result"]["groups"],[{"values":["CA"],"count":1}])
        selected=self.v.query({"op":"select","fields":["name"],"where":[{"field":"region","op":"eq","value":"US"}],"limit":2})
        self.assertEqual(selected["result"]["rows"],[{"index":0,"values":["Alpha"]},{"index":2,"values":["Gamma"]}])
        self.assertEqual(selected["result"]["next_offset"],2)
        self.assertEqual(self.v.recall(hashlib.sha256(self.raw).hexdigest()),self.raw)
        selected["result"]["rows"][0]["values"][0]="tampered"
        self.assertFalse(self.v.verify(selected))
    def test_exact_csv_quoted_cells_and_shape_fail_closed(self):
        raw=b'name,count\n"line 1\nline 2",007\n"comma, value",0\n'
        v=DelimitedEvidence("csv",raw,columns=["name","count"],dialect="csv",has_header=True,authorized=True)
        self.assertEqual(v.query({"op":"select","fields":["name","count"]})["result"]["rows"],[{"index":0,"values":["line 1\nline 2","007"]},{"index":1,"values":["comma, value","0"]}])
        for raw,cols in [(b'a\tb\textra\n',["a","b"]),(b'a\tb\n',["a","a"]),(b'bad\xff\tdata',["a","b"])]:
            with self.assertRaises(DelimitedUnavailable):DelimitedEvidence("bad",raw,columns=cols,dialect="literal_tsv",authorized=True)
        with self.assertRaises(DelimitedUnavailable):DelimitedEvidence("bad",b'a,b\n"bad,1',columns=["a","b"],dialect="csv",has_header=True,authorized=True)
    def test_unknown_fields_and_authority(self):
        for q in [{"op":"count","where":[{"field":"not_known","op":"empty"}]},{"op":"select","fields":["region"],"limit":0},{"op":"exec","expression":"print(1)"},{"op":"group_count","by":["region","region"]}]:
            with self.assertRaises(DelimitedUnavailable):self.v.query(q)
        with self.assertRaises(DelimitedUnavailable):DelimitedEvidence("bad",self.raw,columns=["region","format","name"],dialect="literal_tsv",authorized=False)
        with self.assertRaises(DelimitedUnavailable):self.v.recall("0"*64)
    def test_whitespace_and_output_bounds(self):
        v=DelimitedEvidence("rows",b"a\t \nb\t\n",columns=["id","field"],dialect="literal_tsv",authorized=True)
        self.assertEqual(v.query({"op":"count","where":[{"field":"field","op":"nonempty"}]})["result"]["matched_rows"],1)
        self.assertEqual(v.query({"op":"count","where":[{"field":"field","op":"empty"}]})["result"]["matched_rows"],1)
        with self.assertRaises(DelimitedUnavailable):v.query({"op":"select","fields":["field"]},max_output_bytes=1)
        with self.assertRaises(DelimitedUnavailable):v.query({"op":"count","where":[{"field":"field","op":"eq","value":"\ud800"}]})
        with self.assertRaises(DelimitedUnavailable):DelimitedEvidence("rows",b"wrong\n",columns=["field"],dialect="literal_tsv",has_header=True,authorized=True)
    def test_batch_dependent_binding_and_exact_expansion(self):
        q=[{"op":"group_count","by":["region"],"where":[{"field":"format","op":"nonempty"}],"limit":1},
           {"op":"select","fields":["name"],"where":[{"field":"region","op":"eq","value_from":{"step":0,"group":0,"field":"region"}}],"limit":2},
           {"op":"count","where":[{"field":"format","op":"empty"}]}]
        grouped=self.v.query_program(q)
        self.assertTrue(self.v.verify_program(q,grouped))
        expanded=self.v.expand_program(q,grouped)
        self.assertEqual(expanded[0],self.v.query(q[0]))
        self.assertEqual(expanded[1],self.v.query({"op":"select","fields":["name"],"where":[{"field":"region","op":"eq","value":"US"}],"limit":2}))
        self.assertEqual(expanded[2],self.v.query(q[2]))
        bad=__import__("copy").deepcopy(grouped);bad["steps"][0]["result"]["groups"][0]["count"]=999
        self.assertFalse(self.v.verify_program(q,bad))
        with self.assertRaises(DelimitedUnavailable):self.v.expand_program(q,bad)
        with self.assertRaises(DelimitedUnavailable):self.v.query_program(q,max_output_bytes=10)
        for source in [{"step":1,"group":0,"field":"region"},{"step":0,"group":100,"field":"region"},{"step":0,"group":0,"field":"name"}]:
            invalid=__import__("copy").deepcopy(q);invalid[1]["where"][0]["value_from"]=source
            with self.assertRaises(DelimitedUnavailable):self.v.query_program(invalid)
if __name__=="__main__":unittest.main()
