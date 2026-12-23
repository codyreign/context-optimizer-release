import importlib.util
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("feedback",ROOT/"adapters"/"python"/"feedback.py")
feedback=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=feedback
spec.loader.exec_module(feedback)

class FeedbackTests(unittest.TestCase):
    def test_unmeasured_not_claimed(self):
        l=feedback.Ledger(); l.record({"reason":"byte_preview_only","baseline_bytes":100,"emitted_bytes":50,"baseline_tokens":100,"emitted_tokens":50})
        self.assertIsNone(l.report()["net_measured_tokens_saved"])
        self.assertEqual(l.report()["serialized_bytes_saved"],50)
    def test_net_with_overhead_can_be_negative(self):
        l=feedback.Ledger(); l.record({"reason":"host_counter_accepted","token_count_verified_by_host":True,"baseline_tokens":100,"emitted_tokens":60},50)
        self.assertEqual(l.report()["net_measured_tokens_saved"],-10)
        self.assertIn("-10.00%",l.display())
    def test_aggregation_and_fallback(self):
        l=feedback.Ledger(); l.record({"reason":"host_counter_accepted","token_count_verified_by_host":True,"baseline_tokens":100,"emitted_tokens":30},10)
        l.record({"reason":"missing_counter"})
        r=l.report(); self.assertEqual(r["net_measured_tokens_saved"],60)
        self.assertEqual(r["unmeasured_requests"],1); self.assertEqual(r["fallback_requests"],1)
    def test_mixed_known_retrieval_overhead(self):
        l=feedback.Ledger()
        l.record({"reason":"host_counter_accepted","token_count_verified_by_host":True,"baseline_tokens":100,"emitted_tokens":30},10)
        l.record({"reason":"byte_preview_only","baseline_bytes":50,"emitted_bytes":25,"baseline_tokens":100,"emitted_tokens":5},7)
        l.record({"token_count_verified_by_host":True,"baseline_tokens":100},3)
        l.record({"reason":"exact_counter_verified","token_count_verified_by_host":True,"baseline_tokens":40,"emitted_tokens":20},2)
        r=l.report()
        self.assertEqual(r["known_retrieval_tokens_total"],22)
        self.assertEqual(r["unmeasured_request_retrieval_tokens"],10)
        self.assertEqual(r["retrieval_tokens"],12)
        self.assertEqual(r["net_measured_tokens_saved"],78)
        self.assertEqual(r["baseline_tokens"],140)
        self.assertEqual(r["emitted_tokens"],50)
        self.assertEqual(r["token_measured_requests"],2)
        self.assertEqual(r["unmeasured_requests"],2)
        self.assertEqual(r["serialized_bytes_saved"],25)
    def test_unmeasured_overhead_without_provider_usage(self):
        l=feedback.Ledger()
        self.assertEqual(l.report()["known_retrieval_tokens_total"],0)
        l.record({},12)
        l.record({"token_count_verified_by_host":True,"baseline_tokens":True,"emitted_tokens":1},4)
        r=l.report()
        self.assertEqual(r["known_retrieval_tokens_total"],16)
        self.assertEqual(r["unmeasured_request_retrieval_tokens"],16)
        for key in ("baseline_tokens","emitted_tokens","retrieval_tokens","net_measured_tokens_saved","net_measured_savings_pct"):
            self.assertIsNone(r[key],key)
    def test_invalid_inputs_atomic_with_existing_ledger(self):
        l=feedback.Ledger()
        l.record({"token_count_verified_by_host":True,"baseline_tokens":80,"emitted_tokens":20},10)
        l.record({},2)
        snapshot=vars(l).copy()
        for overhead in (-1,True,1.0,"5",None):
            with self.subTest(overhead=overhead):
                with self.assertRaises(ValueError): l.record({"baseline_bytes":10,"emitted_bytes":1},overhead)
                self.assertEqual(vars(l),snapshot)
        for metrics in (None,[],"wrong",42):
            with self.subTest(metrics=metrics):
                with self.assertRaises(TypeError): l.record(metrics,8)
                self.assertEqual(vars(l),snapshot)
        with self.assertRaises(TypeError): l.record({"reason":[]},8)
        self.assertEqual(vars(l),snapshot)
    def test_invalid_overhead_does_not_mutate(self):
        l=feedback.Ledger()
        with self.assertRaises(ValueError): l.record({},-1)
        self.assertEqual(l.requests,0)

if __name__=="__main__":
    unittest.main()
