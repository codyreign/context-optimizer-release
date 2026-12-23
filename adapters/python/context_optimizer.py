"""Explicit host-side adapter for the local research CLI.

This does NOT hook or modify agents. A host must supply authoritative eligibility,
a verified actual-request token counter, and an independently validated profile.
Never send CLI preview output directly to a model without those gates.
"""
from __future__ import annotations
import copy
import json
import subprocess
from pathlib import Path
from typing import Callable, Any

MAX_INPUT = 16 * 1024 * 1024


def _invoke(executable: Path, command: str, payload: Any) -> dict:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_INPUT:
        raise ValueError("input limit")
    result = subprocess.run([str(executable.resolve(strict=True)), command], input=raw,
                            capture_output=True, timeout=30, check=True)
    response = json.loads(result.stdout)
    if not isinstance(response, dict):
        raise ValueError("invalid response")
    return response


def _no_possible_pair(request: dict, replayable_ids: list[str], strategy: str) -> bool:
    """Negative-only proof for normalized JSON. False means inspect with the CLI.

    Use a superset of Rust eligibility. Protected, short and unknown-metadata
    observations may cause extra work, never a skip of a potential reduction.
    Invalid or ambiguous shapes retain CLI handling.
    """
    if strategy not in ("exact", "line_delta"):
        return False
    if (type(request) is not dict or type(request.get("messages")) is not list
            or type(replayable_ids) is not list
            or any(type(i) is not str for i in replayable_ids)):
        return False
    records = request["messages"]
    if len(records) > 16_384:
        return False
    import re
    def valid_id(value):
        return type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None

    ids, calls, seen = set(), set(), set()
    allowed = set(replayable_ids)
    try:
        for record in records:
            if type(record) is not dict or not valid_id(record.get("id")) or record["id"] in ids:
                return False
            ids.add(record["id"])
            if record.get("role") != "tool":
                continue
            if not valid_id(record.get("tool_call_id")) or record["tool_call_id"] in calls:
                return False
            calls.add(record["tool_call_id"])
            if record["id"] not in allowed:
                continue
            source, body = record.get("source"), record.get("content")
            if type(source) is not str or type(body) is not str:
                continue
            key = (source, body) if strategy == "exact" else source
            if key in seen:
                return False
            seen.add(key)
        # Preserve encoding and size failure handling; not provider accounting.
        raw = json.dumps({"request": request, "replayable_ids": replayable_ids},
                         ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        return len(raw) <= MAX_INPUT
    except (TypeError, ValueError, UnicodeError):
        return False


def prepare(executable: Path, request: dict, replayable_ids: list[str],
            count_exact: Callable[[dict], int] | None = None,
            *, validated_profile: bool = False, strategy: str = "exact",
            negative_preflight: bool = False) -> dict:
    """Return a candidate only if a trusted host explicitly permits the profile
    and can count the actual full provider request. The callback MUST measure
    the true model-specific serialized payload; approximate estimates are not valid.
    The default "exact" only proposes duplicate observations; explicit "line_delta"
    also permits reversible line references. Validate the chosen strategy separately.
    No model network requests are made by this adapter itself.
    """
    original = copy.deepcopy(request)
    result = {"request": original, "references": [],
              "metrics": {"reason": "unvalidated_profile_or_missing_counter",
                          "tokens_saved": None, "semantic_quality_verified": False,
                          "strategy": strategy if type(strategy) is str and strategy in ("exact", "line_delta") else None}}
    if result["metrics"]["strategy"] is None:
        result["metrics"]["reason"] = "unknown_strategy"
        return result
    if validated_profile is not True or count_exact is None:
        return result
    try:
        # Explicit lab option. No optimizer output or token count is claimed.
        if (negative_preflight is True and executable.is_file()
                and _no_possible_pair(original, replayable_ids, strategy)):
            result["metrics"]["reason"] = "preflight_no_possible_pair"
            return result
        command = "preview-delta" if strategy == "line_delta" else "preview"
        plan = _invoke(executable, command, {"request": original, "replayable_ids": replayable_ids})
        candidate = plan["request"]
        references = plan["references"]
        if not references:
            result["metrics"]["reason"] = ("no_eligible_duplicate" if strategy == "exact"
                                          else "no_eligible_reduction")
            return result
        restored = _invoke(executable, "restore", {"request": candidate, "references": references})
        if json.dumps(restored["request"], sort_keys=True, ensure_ascii=False) != json.dumps(original, sort_keys=True, ensure_ascii=False):
            raise ValueError("recovery mismatch")
        baseline, projected = count_exact(copy.deepcopy(original)), count_exact(copy.deepcopy(candidate))
        if type(baseline) is not int or type(projected) is not int or min(baseline, projected) < 0:
            raise ValueError("invalid exact counters")
        if projected >= baseline:
            result["metrics"].update(reason="no_verified_savings", baseline_tokens=baseline,
                                     emitted_tokens=baseline, tokens_saved=0)
            return result
        result = {"request": candidate, "references": references,
                  "metrics": dict(plan["metrics"], reason="host_counter_accepted", strategy=strategy,
                                  baseline_tokens=baseline, emitted_tokens=projected,
                                  tokens_saved=baseline-projected,
                                  token_count_verified_by_host=True)}
        return result
    except Exception:
        # Fail back to the exact original normalized request. Never copy exception
        # text or potentially sensitive payloads into metrics.
        result["metrics"]["reason"] = "optimizer_or_counter_failed"
        return result
