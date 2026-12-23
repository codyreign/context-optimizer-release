import sys,unittest,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"adapters"/"python"))
import table_projection as t
class TestTable(unittest.TestCase):
    def test_exact_raw_and_value_recovery(self):
        raw=json.dumps([{"task_id":i,"status_name":"ok","nested":{"value":i+1},"other":"a"} for i in range(8)],indent=2).encode()
        p=t.project(raw);self.assertTrue(p.folded)
        self.assertEqual(t.unfold(json.loads(p.visible)),json.loads(raw))
        self.assertEqual(p.recover(),raw)
    def test_ambiguous_json_and_marker_pass_through(self):
        for raw in [b'{"x":1,"x":2}',b'{"x":0.923}',b'{"__ctx_table_v1__":[]}']:
            p=t.project(raw);self.assertFalse(p.folded);self.assertEqual(p.recover(),raw)
    def test_tamper_rejected(self):
        raw=b'[{"long_named_key":123},{"long_named_key":234},{"long_named_key":345}]'
        p=t.project(raw);p.visible+=" "
        with self.assertRaises(ValueError):p.recover()
    def test_heterogeneous_recovery(self):
        raw=b'[{"x":1},{"y":2},{"x":3}]'
        p=t.project(raw);self.assertEqual(p.recover(),raw)
if __name__=="__main__":unittest.main()
