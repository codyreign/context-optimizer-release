import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"benchmarks"))
import complex_packets as c
class ComplexFixtureTests(unittest.TestCase):
    def test_known_oracles(self):
        self.assertEqual(c.critical_path({"A":2,"B":3,"C":5},{"A":[],"B":[],"C":["A","B"]}),"8|B>C")
        self.assertEqual(c.weighted_jobs([("A",0,2,3),("B",1,4,8),("C",2,5,6)]),"9|A,C")
        self.assertEqual(c.simulate([2,3],3,1,5),"3|5|0")
    def test_generation_and_objective_grading(self):
        packets,key=c.prepare(61027)
        self.assertEqual(len(packets),24)
        self.assertEqual(len(key),24)
        self.assertEqual(len({v["case"] for v in key.values()}),12)
        self.assertEqual(sum(v["emitted_refs"]>0 for v in key.values() if v["arm"]=="candidate"),11)
        replies={i:{"answer":v["expected"]} for i,v in key.items()} # scoring oracle, not model
        score=c.grade(packets,key,replies)["summary"]
        self.assertEqual((score["baseline_correct"],score["candidate_correct"]),(12,12))
        target=next(i for i,v in key.items() if v["arm"]=="candidate")
        replies[target]={"answer":"WRONG"}
        self.assertEqual(c.grade(packets,key,replies)["summary"]["candidate_only_regressions"],1)
if __name__=="__main__":unittest.main()
