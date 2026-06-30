from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class WallboardStatusCacheEntry:
    payload: bytes
    etag: str
    created_monotonic: float


_CACHE_MAX_ENTRIES = 256
_cache_lock = threading.RLock()
_cache: "OrderedDict[str, WallboardStatusCacheEntry]" = OrderedDict()

_metrics_lock = threading.RLock()
_metrics: dict[str, Any] = {
    "requests_total": 0,
    "requests_active": 0,
    "requests_active_peak": 0,
    "requests_failed": 0,
    "cache_hits": 0,
    "cache_misses": 0,
    "not_modified": 0,
    "slow_requests": 0,
    "duration_total_ms": 0.0,
    "duration_last_ms": 0.0,
    "duration_max_ms": 0.0,
    "payload_last_bytes": 0,
    "payload_max_bytes": 0,
    "last_success_at": "",
    "last_failure_at": "",
    "last_error": "",
}


def _timestamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def canonical_status_cache_key(user_id: int, args: Any) -> str:
    """Gera uma chave estável sem misturar dados de usuários diferentes."""
    pairs: list[tuple[str, str]] = []
    for key in sorted(args.keys(), key=str.casefold):
        values = [str(value or "") for value in args.getlist(key)]
        for value in sorted(values, key=str.casefold):
            pairs.append((str(key), value))
    raw = json.dumps(
        {"user_id": int(user_id), "args": pairs},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def encode_status_payload(items: Iterable[dict[str, Any]]) -> tuple[bytes, str]:
    payload = json.dumps(
        list(items),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    etag = hashlib.sha256(payload).hexdigest()
    return payload, etag


def get_cached_status(key: str, ttl_seconds: float) -> WallboardStatusCacheEntry | None:
    ttl = max(0.0, float(ttl_seconds or 0.0))
    if ttl <= 0:
        return None

    now = time.monotonic()
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        if now - entry.created_monotonic > ttl:
            _cache.pop(key, None)
            return None
        _cache.move_to_end(key)
        return entry


def store_cached_status(key: str, payload: bytes, etag: str) -> WallboardStatusCacheEntry:
    entry = WallboardStatusCacheEntry(
        payload=payload,
        etag=etag,
        created_monotonic=time.monotonic(),
    )
    with _cache_lock:
        _cache[key] = entry
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)
    return entry


def begin_status_request() -> float:
    with _metrics_lock:
        _metrics["requests_total"] += 1
        _metrics["requests_active"] += 1
        _metrics["requests_active_peak"] = max(
            int(_metrics["requests_active_peak"]),
            int(_metrics["requests_active"]),
        )
    return time.perf_counter()


def finish_status_request(
    started_at: float,
    *,
    success: bool,
    cache_hit: bool = False,
    not_modified: bool = False,
    payload_bytes: int = 0,
    slow_threshold_ms: int = 1000,
    error: str = "",
) -> float:
    duration_ms = max(0.0, (time.perf_counter() - started_at) * 1000.0)
    with _metrics_lock:
        _metrics["requests_active"] = max(0, int(_metrics["requests_active"]) - 1)
        _metrics["duration_total_ms"] = float(_metrics["duration_total_ms"]) + duration_ms
        _metrics["duration_last_ms"] = round(duration_ms, 2)
        _metrics["duration_max_ms"] = round(max(float(_metrics["duration_max_ms"]), duration_ms), 2)
        _metrics["payload_last_bytes"] = max(0, int(payload_bytes or 0))
        _metrics["payload_max_bytes"] = max(
            int(_metrics["payload_max_bytes"]),
            max(0, int(payload_bytes or 0)),
        )
        if cache_hit:
            _metrics["cache_hits"] += 1
        else:
            _metrics["cache_misses"] += 1
        if not_modified:
            _metrics["not_modified"] += 1
        if duration_ms >= max(1, int(slow_threshold_ms or 1000)):
            _metrics["slow_requests"] += 1
        if success:
            _metrics["last_success_at"] = _timestamp()
        else:
            _metrics["requests_failed"] += 1
            _metrics["last_failure_at"] = _timestamp()
            _metrics["last_error"] = str(error or "Falha não especificada")[:500]
    return duration_ms


def get_wallboard_status_metrics() -> dict[str, Any]:
    with _metrics_lock:
        snapshot = dict(_metrics)
    completed = max(0, int(snapshot["requests_total"]) - int(snapshot["requests_active"]))
    snapshot["duration_average_ms"] = round(
        float(snapshot["duration_total_ms"]) / completed,
        2,
    ) if completed else 0.0
    snapshot["cache_entries"] = 0
    with _cache_lock:
        snapshot["cache_entries"] = len(_cache)
    return snapshot