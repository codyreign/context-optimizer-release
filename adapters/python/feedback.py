"""Local opt-in aggregate feedback; records counters only, never transcripts."""
from dataclasses import dataclass
import math

def _nonneg(value):
    return type(value) is int and value >= 0

@dataclass
class Ledger:
    requests: int = 0
    fallback_requests: int = 0
    token_measured_requests: int = 0
    baseline_tokens: int = 0
    emitted_tokens: int = 0
    retrieval_tokens: int = 0
    baseline_bytes: int = 0
    emitted_bytes: int = 0
    byte_measured_requests: int = 0
    unmeasured_request_retrieval_tokens: int = 0

    def record(self, metrics: dict, retrieval_tokens: int = 0) -> None:
        if not _nonneg(retrieval_tokens):
            raise ValueError("retrieval overhead must be a nonnegative integer")
        if not isinstance(metrics, dict):
            raise TypeError("metrics must be a dictionary")

        # Inspect all fields before mutating counters. Missing or untrusted
        # token counts remain unmeasured, even when retrieval cost is known.
        fallback = metrics.get("reason") not in {"host_counter_accepted","exact_counter_verified","byte_preview_only"}
        baseline_bytes, emitted_bytes = metrics.get("baseline_bytes"), metrics.get("emitted_bytes")
        bytes_measured = _nonneg(baseline_bytes) and _nonneg(emitted_bytes)
        baseline_tokens, emitted_tokens = metrics.get("baseline_tokens"), metrics.get("emitted_tokens")
        tokens_measured = (metrics.get("token_count_verified_by_host") is True
                           and _nonneg(baseline_tokens) and _nonneg(emitted_tokens))

        self.requests += 1
        if fallback:
            self.fallback_requests += 1
        if bytes_measured:
            self.byte_measured_requests += 1
            self.baseline_bytes += baseline_bytes
            self.emitted_bytes += emitted_bytes
        if tokens_measured:
            self.token_measured_requests += 1
            self.baseline_tokens += baseline_tokens
            self.emitted_tokens += emitted_tokens
            self.retrieval_tokens += retrieval_tokens
        else:
            self.unmeasured_request_retrieval_tokens += retrieval_tokens

    def report(self) -> dict:
        net=self.baseline_tokens-self.emitted_tokens-self.retrieval_tokens
        return {"requests":self.requests,"fallback_requests":self.fallback_requests,
                "token_measured_requests":self.token_measured_requests,
                "unmeasured_requests":self.requests-self.token_measured_requests,
                "baseline_tokens":self.baseline_tokens if self.token_measured_requests else None,
                "emitted_tokens":self.emitted_tokens if self.token_measured_requests else None,
                "retrieval_tokens":self.retrieval_tokens if self.token_measured_requests else None,
                "known_retrieval_tokens_total":self.retrieval_tokens+self.unmeasured_request_retrieval_tokens,
                "unmeasured_request_retrieval_tokens":self.unmeasured_request_retrieval_tokens,
                "net_measured_tokens_saved":net if self.token_measured_requests else None,
                "net_measured_savings_pct":round(100*net/self.baseline_tokens,2) if self.baseline_tokens else None,
                "byte_measured_requests":self.byte_measured_requests,
                "serialized_bytes_saved":self.baseline_bytes-self.emitted_bytes if self.byte_measured_requests else None,
                "scope":"Host-measured input projections, not billing or model-quality proof"}

    def display(self) -> str:
        r=self.report()
        if r["net_measured_savings_pct"] is None:
            return f"Requests: {self.requests} | token savings unavailable | byte savings: {r['serialized_bytes_saved']}"
        pct=r["net_measured_savings_pct"]
        n=max(0,min(20,math.floor(pct/5)))
        bar="█"*n+"░"*(20-n)
        return f"{bar} {pct:.2f}% net measured input savings | {self.token_measured_requests}/{self.requests} measured | {self.fallback_requests} fallbacks"
