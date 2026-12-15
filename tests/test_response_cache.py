import json

import redis

from app.infrastructure import response_cache


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expirations = {}

    def get(self, key):
        return self.values.get(key)

    def setex(self, key, ttl, value):
        self.values[key] = value
        self.expirations[key] = ttl

    def incr(self, key):
        self.values[key] = str(int(self.values.get(key, "0")) + 1)

    def close(self):
        pass


def test_cache_key_isolated_by_user_and_parameters(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(response_cache, "get_redis_client", lambda: client)

    first = response_cache.make_cache_key("posts", 7, {"status": "draft"})
    same = response_cache.make_cache_key("posts", 7, {"status": "draft"})
    other_user = response_cache.make_cache_key("posts", 8, {"status": "draft"})
    other_filter = response_cache.make_cache_key("posts", 7, {"status": "posted"})

    assert first == same
    assert first != other_user
    assert first != other_filter


def test_response_cache_round_trip_and_ttl(monkeypatch, caplog):
    caplog.set_level("INFO", logger=response_cache.__name__)
    client = FakeRedis()
    monkeypatch.setattr(response_cache, "get_redis_client", lambda: client)
    key = response_cache.make_cache_key("calendar", 7, {"month": "2026-12"})
    response = {"month": "2026-12", "calendar": {}, "total": 0}

    response_cache.set_cached_response(key, response, 15)

    assert response_cache.get_cached_response(key) == json.loads(json.dumps(response))
    assert client.expirations[key] == 15
    assert "API response cache HIT" in caplog.text


def test_missing_response_logs_cache_miss(monkeypatch, caplog):
    caplog.set_level("INFO", logger=response_cache.__name__)
    client = FakeRedis()
    monkeypatch.setattr(response_cache, "get_redis_client", lambda: client)

    assert response_cache.get_cached_response("missing-key") is None
    assert "API response cache MISS" in caplog.text


def test_invalidation_moves_requests_to_new_cache_generation(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(response_cache, "get_redis_client", lambda: client)
    before = response_cache.make_cache_key("posts", 7, {"status": None})

    response_cache.invalidate_response_cache("posts", 7)

    after = response_cache.make_cache_key("posts", 7, {"status": None})
    assert before != after


def test_redis_read_and_write_failures_are_best_effort(monkeypatch):
    class UnavailableRedis:
        def get(self, key):
            raise redis.RedisError("unavailable")

        def setex(self, key, ttl, value):
            raise redis.RedisError("unavailable")

        def close(self):
            pass

    monkeypatch.setattr(response_cache, "get_redis_client", UnavailableRedis)

    assert response_cache.get_cached_response("cache-key") is None
    response_cache.set_cached_response("cache-key", {"ok": True}, 10)
