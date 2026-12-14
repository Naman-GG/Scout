"""Process-wide snapshots of the Groq organisation's rate-limit headers."""
import math
import re
from threading import Lock
from time import monotonic


def seconds(value):
    """Groq uses seconds for Retry-After and durations such as 1m2.5s for resets."""
    if not value:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    units = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|[smhd])", value)
    if "".join(n + unit for n, unit in parts) != value:
        return None
    return sum(float(n) * units[unit] for n, unit in parts)


class GroqQuota:
    def __init__(self):
        self.lock = Lock()
        self.latest = {}

    def observe(self, response):
        if response.status_code != 429 and not response.is_success:
            return
        headers = response.headers
        limited = response.status_code == 429
        snapshot = {"limited": limited, "retry": seconds(headers.get("retry-after")) if limited else None}
        for key in ("tokens", "requests"):
            maximum = headers.get(f"x-ratelimit-limit-{key}", "")
            left = headers.get(f"x-ratelimit-remaining-{key}", "")
            if maximum.isdecimal() and left.isdecimal() and int(maximum) > 0:
                reset = seconds(headers.get(f"x-ratelimit-reset-{key}"))
                snapshot[key] = {"limit": int(maximum), "left": int(left), "reset": reset}
        with self.lock:
            self.latest = dict(snapshot, observed=monotonic())

    def read(self):
        with self.lock:
            if not self.latest:
                return {}
            data = self.latest.copy()
        age = monotonic() - data.pop("observed")
        data["age"] = int(age)
        retry = data.pop("retry")
        if retry is not None:
            data["retry_in"] = max(0, math.ceil(retry - age))
        return data
