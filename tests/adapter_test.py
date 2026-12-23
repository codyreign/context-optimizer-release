"""Offline tests of the Python host adapter using a synthetic exact counter."""
import copy
import hashlib
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("adapter",ROOT/"adapters"/"python"/"context_optimizer.py")
adapter=importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
EXE=ROOT/"target"/"release"/("context-optimizer.exe" if os.name=="nt" else "context-optimizer")


def count_fixture(v):
    # Exact byte count for a synthetic transport, not real model tokens.
    return len(json.dumps(v, ensure_ascii=False).encode("utf-8"))


class TestAdapter(unittest.TestCase):
    def setUp(self):
        body="Repeated observation. Ω\r\n"*100
        self.req={"messages":[{"id":"u","role":"user","content":"Protected task"},
            *[{"id":f"r{i}","role":"tool","tool_call_id":f"c{i}","source":"fixture",
               "protected":False,"content":body} for i in range(2)]]}
        self.ids=["r0","r1"]
    def test_default_passthrough(self):
        self.assertEqual(adapter.prepare(EXE,self.req,self.ids)["request"],self.req)
        self.assertEqual(adapter.prepare(EXE,self.req,self.ids,count_fixture)["request"],self.req)
    def test_validated_synthetic_counter(self):
        result=adapter.prepare(EXE,self.req,self.ids,count_fixture,validated_profile=True)
        self.assertEqual(result["metrics"]["reason"],"host_counter_accepted")
        self.assertGreater(result["metrics"]["tokens_saved"],0)
        self.assertFalse(result["metrics"]["semantic_quality_verified"])
        self.assertEqual(result["request"]["messages"][0],self.req["messages"][0])
    def test_counter_regression_and_errors(self):
        for count in [lambda _: 100, lambda _: -1, lambda _: "bad", lambda _: 1/0]:
            result=adapter.prepare(EXE,self.req,self.ids,count,validated_profile=True)
            self.assertEqual(result["request"],self.req)
    def test_missing_executable(self):
        self.assertEqual(adapter.prepare(EXE.with_name("missing"),self.req,self.ids,count_fixture,validated_profile=True)["request"],self.req)



class TestLineDelta(unittest.TestCase):
    def setUp(self):
        trace = ROOT / ".local" / "real-line-delta-20261222"
        if not trace.is_dir():
            self.skipTest("local captured build evidence unavailable")
        self.req = {"messages": [{"id": "u", "role": "user", "content": "Verify build results"}]}
        self.ids = []
        for i, name in enumerate(("01-before-delta-test", "02-red-delta-test",
                                  "03-implementation-test", "04-lint", "05-release-build")):
            meta = json.loads((trace / (name + ".json")).read_text(encoding="utf-8"))
            raw = (trace / (name + ".raw")).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["sha256"])
            self.assertEqual(raw, meta["content"].encode("utf-8"))
            rid = f"r{i}"
            protected = meta["returncode"] != 0
            self.req["messages"].append({"id": rid, "role": "tool", "source": meta["command"],
                "tool_call_id": f"call-{rid}", "protected": protected, "content": meta["content"]})
            self.req["messages"].append({"id": f"s{i}", "role": "tool", "source": "verified_status",
                "tool_call_id": f"call-s{i}", "protected": True,
                "content": f"{name} exit={meta['returncode']} raw_sha256={meta['sha256']}"})
            if not protected:
                self.ids.append(rid)

    def test_opt_in_real_trace(self):
        original = copy.deepcopy(self.req)
        ids = self.ids[:]
        default = adapter.prepare(EXE, self.req, self.ids, count_fixture, validated_profile=True)
        self.assertEqual(default["request"], original)
        self.assertEqual(default["metrics"]["strategy"], "exact")
        self.assertEqual(default["metrics"]["reason"], "no_eligible_duplicate")
        explicit = adapter.prepare(EXE, self.req, self.ids, count_fixture,
                                   validated_profile=True, strategy="exact")
        self.assertEqual(default, explicit)

        seen = []
        def recording_counter(value):
            seen.append(copy.deepcopy(value))
            n = count_fixture(value)
            value["messages"].clear()  # Callback cannot mutate retained requests.
            return n
        result = adapter.prepare(EXE, self.req, self.ids, recording_counter,
                                 validated_profile=True, strategy="line_delta")
        self.assertEqual(result["metrics"]["reason"], "host_counter_accepted")
        self.assertEqual(result["metrics"]["strategy"], "line_delta")
        self.assertTrue(result["metrics"]["token_count_verified_by_host"])
        self.assertFalse(result["metrics"]["semantic_quality_verified"])
        self.assertGreater(result["metrics"]["tokens_saved"], 0)
        self.assertEqual(seen, [original, result["request"]])
        self.assertEqual(result["metrics"]["tokens_saved"], count_fixture(original)-count_fixture(result["request"]))
        self.assertTrue(any(r["kind"] == "line_delta" for r in result["references"]))
        restored = adapter._invoke(EXE, "restore", result)
        self.assertEqual(restored["request"], original)
        for before, after in zip(original["messages"], result["request"]["messages"]):
            if before.get("protected", True):
                self.assertEqual(before, after)
        self.assertEqual(self.req, original)
        self.assertEqual(self.ids, ids)

    def test_invalid_strategy_and_unvalidated_profile(self):
        with patch.object(adapter, "_invoke", side_effect=AssertionError("must not invoke")) as call:
            for kwargs in ({"strategy":"typo","validated_profile":True},
                           {"strategy":[],"validated_profile":True},
                           {"strategy":"line_delta"},
                           {"strategy":"line_delta","validated_profile":1}):
                result = adapter.prepare(EXE,self.req,self.ids,count_fixture,**kwargs)
                self.assertEqual(result["request"],self.req)
                self.assertEqual(result["references"],[])
                self.assertFalse(result["metrics"]["semantic_quality_verified"])
            result = adapter.prepare(EXE,self.req,self.ids,validated_profile=True,strategy="line_delta")
            self.assertEqual(result["request"],self.req)
            call.assert_not_called()

    def test_counter_rejections(self):
        counters = [lambda _: 0, lambda _: -1, lambda _: True, lambda _: "bad",
                    lambda _: 1/0, lambda v: 100000 if v != self.req else 1]
        for counter in counters:
            result = adapter.prepare(EXE,self.req,self.ids,counter,
                                     validated_profile=True,strategy="line_delta")
            self.assertEqual(result["request"],self.req)
            self.assertEqual(result["references"],[])
            self.assertEqual(result["metrics"]["strategy"],"line_delta")
            self.assertIn(result["metrics"]["reason"],("optimizer_or_counter_failed","no_verified_savings"))

    def test_restore_mismatch_rejects_before_counting(self):
        plan = adapter._invoke(EXE, "preview-delta", {"request":self.req,"replayable_ids":self.ids})
        wrong = copy.deepcopy(self.req)
        wrong["messages"][1]["protected"] = 0  # False and 0 compare equal in Python.
        with patch.object(adapter,"_invoke",side_effect=[plan,{"request":wrong}]):
            counter = unittest.mock.Mock(side_effect=AssertionError("must not count"))
            result = adapter.prepare(EXE,self.req,self.ids,counter,
                                     validated_profile=True,strategy="line_delta")
            self.assertEqual(result["request"],self.req)
            self.assertEqual(result["references"],[])
            self.assertEqual(result["metrics"]["reason"],"optimizer_or_counter_failed")
            counter.assert_not_called()

class TestNegativePreflight(unittest.TestCase):
    def test_proved_no_pair_only_opt_in(self):
        req = {"messages": [
            {"id": "u", "role": "user", "content": "Keep all constraints"},
            {"id": "a", "role": "tool", "tool_call_id": "ca", "source": "one",
             "protected": False, "content": "first\n" * 300},
            {"id": "b", "role": "tool", "tool_call_id": "cb", "source": "two",
             "protected": False, "content": "second\n" * 300}]}
        for strategy in ("exact", "line_delta"):
            with patch.object(adapter, "_invoke", side_effect=AssertionError("must not invoke")) as call:
                got = adapter.prepare(EXE, req, ["a", "b"], count_fixture,
                                      validated_profile=True, strategy=strategy,
                                      negative_preflight=True)
                self.assertEqual(got["request"], req)
                self.assertEqual(got["references"], [])
                self.assertEqual(got["metrics"]["reason"], "preflight_no_possible_pair")
                self.assertIsNone(got["metrics"]["tokens_saved"])
                self.assertFalse(got["metrics"]["semantic_quality_verified"])
                call.assert_not_called()

    def test_possible_pair_delegated_and_default_unchanged(self):
        req = {"messages": [
            {"id": "a", "role": "tool", "tool_call_id": "ca", "source": "one",
             "protected": False, "content": "same\n" * 300},
            {"id": "b", "role": "tool", "tool_call_id": "cb", "source": "one",
             "protected": False, "content": "same\n" * 300}]}
        for strategy in ("exact", "line_delta"):
            args = (EXE, req, ["a", "b"], count_fixture)
            expected = adapter.prepare(*args, validated_profile=True, strategy=strategy)
            self.assertTrue(expected["references"])
            actual = adapter.prepare(*args, validated_profile=True, strategy=strategy,
                                     negative_preflight=True)
            self.assertEqual(expected, actual)
        req["messages"][1]["content"] = "different\n" * 300
        self.assertTrue(adapter._no_possible_pair(req, ["a", "b"], "exact"))
        self.assertFalse(adapter._no_possible_pair(req, ["a", "b"], "line_delta"))
        self.assertEqual(adapter.prepare(EXE, req, ["a", "b"], count_fixture,
                         validated_profile=True)["metrics"]["reason"], "no_eligible_duplicate")

    def test_ambiguous_inputs_delegate(self):
        record = {"id": "a", "role": "tool", "tool_call_id": "c",
                  "source": "x", "protected": False, "content": "ordinary"}
        for req, allow in [
            ({}, []), ({"messages": [None]}, []),
            ({"messages": [dict(record), dict(record)]}, ["a"]),
            ({"messages": [record, dict(record, id="b")]}, ["a", "b"]),
            ({"messages": [dict(record, id="invalid!")]}, []),
            ({"messages": [record]}, [1]),
            ({"messages": [dict(record, content="\ud800")]}, ["a"]),
            ({"messages": [dict(record, content="a" * (adapter.MAX_INPUT+1))]}, ["a"])]:
            self.assertFalse(adapter._no_possible_pair(req, allow, "exact"))

    def test_profile_gate_still_precedes_preflight(self):
        with patch.object(adapter, "_no_possible_pair", side_effect=AssertionError("no preflight")) as probe:
            got = adapter.prepare(EXE, {"messages": []}, [], count_fixture,
                                  negative_preflight=True)
            self.assertEqual(got["metrics"]["reason"], "unvalidated_profile_or_missing_counter")
            probe.assert_not_called()


if __name__=="__main__":
    unittest.main()
