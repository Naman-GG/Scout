import httpx
from scout.quota import GroqQuota, seconds


def test_quota_snapshot_and_reset(monkeypatch):
    quota = GroqQuota()
    assert quota.read() == {}
    monkeypatch.setattr("scout.quota.monotonic", lambda: 100)
    quota.observe(httpx.Response(200, headers={
        "x-ratelimit-limit-tokens": "8000", "x-ratelimit-remaining-tokens": "2200",
        "x-ratelimit-reset-tokens": "25.5s", "authorization": "private",
        "x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "12",
    }))
    snapshot = quota.read()
    assert snapshot["tokens"] == {"limit": 8000, "left": 2200, "reset": 25.5}
    assert snapshot["requests"]["left"] == 12
    assert "private" not in str(snapshot)
    assert seconds("2m59.56s") == 179.56
    quota.observe(httpx.Response(429, headers={"retry-after": "12"}))
    monkeypatch.setattr("scout.quota.monotonic", lambda: 104)
    assert quota.read()["retry_in"] == 8
    quota.observe(httpx.Response(200))
    assert not quota.read()["limited"]
