import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"benchmarks"))
import paired_packets as p

class TestPackets(unittest.TestCase):
    def test_all_cases_reproducible_separate_key(self):
        a,k=p.prepare(86327,10)
        b,l=p.prepare(86327,10)
        self.assertEqual((a,k),(b,l))
        self.assertEqual(len(a),20)
        self.assertTrue(all(set(x)=={"packet_id","prompt"} for x in a))
        self.assertTrue(any(x["emitted_refs"]>0 for x in k.values()))
        self.assertTrue(all(x["emitted_refs"]==0 for x in k.values() if x["arm"]=="baseline"))
        r={pid:{"answer":v["expected"]} for pid,v in k.items()}  # scorer dry run, NOT a model
        s=p.grade(a,k,r)["summary"]
        self.assertEqual(s["complete_pairs"],10)
        self.assertEqual(s["baseline_correct"],10)
        self.assertEqual(s["candidate_correct"],10)
        self.assertIsNone(s["prompt_token_totals"])
        self.assertEqual(s["promotion"],"HOLD")
    def test_missing_wrong_and_tampered(self):
        a,k=p.prepare(86328,2)
        x=next(pid for pid,v in k.items() if v["arm"]=="candidate" and v["pair"]==0)
        r={pid:{"answer":v["expected"],"prompt_tokens":500 if v["arm"]=="baseline" else 200} for pid,v in k.items()}
        r[x]["answer"]="WRONG"
        s=p.grade(a,k,r)["summary"]
        self.assertEqual(s["candidate_only_regressions"],1)
        self.assertEqual(s["prompt_token_savings_pct"],60.0)
        del r[x]
        self.assertEqual(p.grade(a,k,r)["summary"]["complete_pairs"],1)
        a[0]["prompt"]+="tampered"
        with self.assertRaises(ValueError):p.grade(a,k,r)
if __name__=="__main__":unittest.main()
