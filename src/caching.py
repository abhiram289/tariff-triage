"""
Caching and Rate Limiting Subsystem (Requirement D7).
Supports Redis distributed store with graceful in-memory fallback.
Caches repeated queries and complete runs to minimize LLM spend and reduce p95 latency.
"""

import time
import json
import hashlib
from typing import Optional, Dict, Any, Tuple
import redis

from src.config import settings
from src.observability.logging import logger


class CacheManager:
    """Manages caching of retrieval results and complete triage runs."""

    def __init__(self, redis_url: str = settings.REDIS_URL):
        self.redis_client = None
        self.in_memory_cache: Dict[str, Tuple[float, Any]] = {}
        try:
            r = redis.from_url(redis_url, socket_connect_timeout=1.0)
            r.ping()
            self.redis_client = r
            logger.info("Connected to Redis cache backend.")
        except Exception:
            logger.info("Redis not reachable. Using fast in-memory LRU cache fallback.")

    @staticmethod
    def compute_hash(payload: Dict[str, Any]) -> str:
        """Computes deterministic MD5 hash for a request payload."""
        sorted_keys = json.dumps(payload, sort_keys=True)
        return hashlib.md5(sorted_keys.encode("utf-8")).hexdigest()

    def get_run(self, dispute_hash: str) -> Optional[Dict[str, Any]]:
        """Retrieves cached triage run if present and fresh."""
        cache_key = f"triage:run:{dispute_hash}"
        if self.redis_client:
            try:
                val = self.redis_client.get(cache_key)
                if val:
                    return json.loads(val.decode("utf-8"))
            except Exception:
                pass

        if cache_key in self.in_memory_cache:
            expiry, data = self.in_memory_cache[cache_key]
            if time.time() < expiry:
                return data
            del self.in_memory_cache[cache_key]
        return None

    def set_run(self, dispute_hash: str, run_data: Dict[str, Any], ttl_seconds: int = 3600):
        """Persists triage run in cache."""
        cache_key = f"triage:run:{dispute_hash}"
        if self.redis_client:
            try:
                self.redis_client.setex(cache_key, ttl_seconds, json.dumps(run_data))
                return
            except Exception:
                pass

        self.in_memory_cache[cache_key] = (time.time() + ttl_seconds, run_data)

    def get_retrieval(self, query: str) -> Optional[list]:
        """Retrieves cached corpus passages."""
        q_hash = hashlib.md5(query.strip().lower().encode("utf-8")).hexdigest()
        cache_key = f"triage:retrieval:{q_hash}"
        if self.redis_client:
            try:
                val = self.redis_client.get(cache_key)
                if val:
                    return json.loads(val.decode("utf-8"))
            except Exception:
                pass

        if cache_key in self.in_memory_cache:
            expiry, data = self.in_memory_cache[cache_key]
            if time.time() < expiry:
                return data
            del self.in_memory_cache[cache_key]
        return None

    def set_retrieval(self, query: str, passages: list, ttl_seconds: int = 86400):
        """Caches corpus passages."""
        q_hash = hashlib.md5(query.strip().lower().encode("utf-8")).hexdigest()
        cache_key = f"triage:retrieval:{q_hash}"
        if self.redis_client:
            try:
                self.redis_client.setex(cache_key, ttl_seconds, json.dumps(passages))
                return
            except Exception:
                pass

        self.in_memory_cache[cache_key] = (time.time() + ttl_seconds, passages)


class RateLimiter:
    """Token bucket / sliding window rate limiter per client IP."""

    def __init__(self, requests_per_minute: int = settings.RATE_LIMIT_PER_MINUTE):
        self.rate_limit = requests_per_minute
        self.client_windows: Dict[str, list[float]] = {}

    def is_allowed(self, client_ip: str) -> Tuple[bool, int]:
        """
        Checks whether client IP is within rate limits.
        Returns (is_allowed, retry_after_seconds).
        """
        now = time.time()
        window_start = now - 60.0

        if client_ip not in self.client_windows:
            self.client_windows[client_ip] = [now]
            return True, 0

        # Prune calls older than 60s
        timestamps = [ts for ts in self.client_windows[client_ip] if ts > window_start]
        self.client_windows[client_ip] = timestamps

        if len(timestamps) >= self.rate_limit:
            oldest = timestamps[0]
            retry_after = max(1, int(60.0 - (now - oldest)))
            return False, retry_after

        self.client_windows[client_ip].append(now)
        return True, 0


cache_manager = CacheManager()
rate_limiter = RateLimiter()
