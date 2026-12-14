"""Per-run accounting for synchronous, non-streaming Groq requests."""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock

import httpx
from langgraph.config import get_config


_active = ContextVar("scout_usage", default=None)


class TokenUsage:
    def __init__(self):
        self.nodes = {}
        self.lock = Lock()

    @contextmanager
    def track(self):
        token = _active.set(self)
        try:
            yield
        finally:
            _active.reset(token)

    def record(self, node, status, usage):
        with self.lock:
            row = self.nodes.setdefault(node, dict(calls=0, input=0, output=0, total=0,
                                                   limited=0, errors=0, missing=0))
            row["calls"] += 1
            if status == 429:
                row["limited"] += 1
            elif status >= 400:
                row["errors"] += 1
            if isinstance(usage, dict) and all(type(usage.get(k)) is int for k in
                                               ("prompt_tokens", "completion_tokens")):
                row["input"] += usage["prompt_tokens"]
                row["output"] += usage["completion_tokens"]
                row["total"] = row["input"] + row["output"]
            elif status < 400:
                row["missing"] += 1

    def snapshot(self):
        with self.lock:
            nodes = {name: row.copy() for name, row in self.nodes.items()}
        totals = {key: sum(row[key] for row in nodes.values())
                  for key in ("calls", "input", "output", "total", "limited", "errors", "missing")}
        return {"nodes": nodes, "totals": totals}


def observe_usage(response: httpx.Response):
    """Count each HTTP response, including retries hidden by the Groq SDK."""
    tracker = _active.get()
    if tracker is None or response.is_redirect:
        return
    try:
        node = get_config().get("metadata", {}).get("langgraph_node", "unknown")
    except RuntimeError:
        node = "unknown"
    usage = None
    if "application/json" in response.headers.get("content-type", ""):
        response.read()  # HTTPX caches the body for the SDK.
        try:
            body = response.json()
            if isinstance(body, dict):
                usage = body.get("usage")
        except ValueError:
            pass
    tracker.record(node, response.status_code, usage)
