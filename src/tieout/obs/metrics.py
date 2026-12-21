"""In-process request metrics for GET /metrics (BRIEF › API: cost / latency / cache).

Kept in memory per API process (reset on restart); a time-series store comes with the
full Compose stack if it is ever needed. Latency percentiles over the last 1,000 samples.
"""

from __future__ import annotations

import threading
from collections import Counter, defaultdict, deque
from typing import Any

WINDOW = 1000


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))], 4)


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests: Counter[str] = Counter()
        self.latency: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=WINDOW))
        self.ask: Counter[str] = Counter()
        self.ask_cost = 0.0
        self.ask_latency: deque[float] = deque(maxlen=WINDOW)

    def record_request(self, route: str, status: int, seconds: float) -> None:
        with self._lock:
            self.requests[f"{route} {status}"] += 1
            self.latency[route].append(seconds)

    def record_ask(self, *, outcome: str, cached: bool, cost_usd: float, seconds: float) -> None:
        """outcome: answered | abstained | refused | budget | error"""
        with self._lock:
            self.ask["total"] += 1
            self.ask[outcome] += 1
            self.ask["cache_hit" if cached else "cache_miss"] += 1
            self.ask_cost += cost_usd
            self.ask_latency.append(seconds)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            n = self.ask["total"]
            lat = list(self.ask_latency)
            return {
                "requests": dict(self.requests),
                "latency_p50_s": {r: _pct(list(v), 0.5) for r, v in self.latency.items()},
                "latency_p95_s": {r: _pct(list(v), 0.95) for r, v in self.latency.items()},
                "ask": {
                    "total": n,
                    "answered": self.ask["answered"],
                    "abstained": self.ask["abstained"],
                    "refused": self.ask["refused"],
                    "budget_stopped": self.ask["budget"],
                    "errors": self.ask["error"],
                    "abstention_rate": self.ask["abstained"] / n if n else None,
                    "refusal_rate": self.ask["refused"] / n if n else None,
                    "cache_hit_rate": self.ask["cache_hit"] / n if n else None,
                    "cost_usd_total": round(self.ask_cost, 6),
                    "cost_usd_per_question": round(self.ask_cost / n, 6) if n else None,
                    "latency_p50_s": _pct(lat, 0.5),
                    "latency_p95_s": _pct(lat, 0.95),
                },
            }


METRICS = Metrics()
