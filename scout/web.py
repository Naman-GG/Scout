"""Local browser interface. Run with python -m scout.web."""
import json
import os
import re
import secrets
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from time import monotonic

import httpx
from dotenv import load_dotenv
from groq import APIError
from langgraph.types import Command

from .graph import build_graph
from .jobs import SearchError
from .preferences import OPTIONS, currency_preference, open_store
from .recovery import InvalidModelOutput
from .quota import GroqQuota
from .usage import TokenUsage, observe_usage
from .__main__ import create_model

ROOT = Path(__file__).resolve().parent
STAGES = {
    "intake": "Understanding your request", "plan": "Planning the search",
    "search": "Fetching jobs", "broaden": "Broadening the search",
    "filter": "Checking relevance", "finish": "Reviewing matches",
    "enrich": "Matching employer descriptions", "prepare_evidence": "Preparing evidence",
    "demand": "Measuring demand", "compensation": "Comparing salaries",
    "skills": "Extracting skills", "merge_skills": "Combining skill evidence", "write_brief": "Writing the brief",
}
quota = GroqQuota()
groq_http = httpx.Client(event_hooks={"request": [quota.pace], "response": [quota.observe, observe_usage]})
runs = {}
lock = Lock()
starts = deque()


def start_allowed(history, now):
    """Called under the runs lock. Reserve a slot only for a new search."""
    while history and now - history[0] >= 3600:
        history.popleft()
    if len(history) >= 30 or (len(history) >= 5 and now - history[-5] < 60):
        return False
    history.append(now)
    return True


class Run:
    def __init__(self, store=None, profile=None):
        self.store = store
        self.usage = TokenUsage()
        self.key = secrets.token_urlsafe(24)
        self.config = {"configurable": {"thread_id": self.key, "profile": profile}}
        self.graph = None
        self.updated = monotonic()
        self.status = {"state": "running", "stage": "Starting Scout"}

    def process(self, value):
        with self.usage.track():
            self._process(value)

    def _process(self, value):
        try:
            if self.graph is None:
                self.graph = build_graph(create_model(http_client=groq_http), store=self.store)
            for event in self.graph.stream(value, self.config, stream_mode="tasks"):
                name = event.get("name")
                if "input" in event and name in STAGES:
                    self.status = {"state": "running", "stage": STAGES[name]}
            snapshot = self.graph.get_state(self.config)
            if snapshot.interrupts:
                prompt = snapshot.interrupts[0].value
                if isinstance(prompt, dict):
                    result = {"state": "review", **prompt}
                else:
                    result = {"state": "paused", "questions": prompt}
            elif snapshot.values.get("cancelled"):
                result = {"state": "cancelled"}
            elif brief := snapshot.values.get("brief"):
                result = {"state": "done", "brief": brief.model_dump(mode="json"),
                          "markdown": brief.to_markdown()}
            else:
                result = {"state": "error", "message": "Please specify a job title and city."}
        except (SearchError, InvalidModelOutput) as exc:
            result = {"state": "error", "message": str(exc)}
        except APIError as exc:
            result = {"state": "error", "message": f"Groq request failed ({getattr(exc, 'status_code', 'connection')}). Check quota and credentials."}
            if getattr(exc, "status_code", None) == 429:
                result["message"] = "Groq reached a rate limit. Check the quota bar before retrying."
        except Exception:
            result = {"state": "error", "message": "Scout could not complete this run. Try a more specific request or retry shortly."}
        if result["state"] not in ("paused", "review"):
            self.graph = None
        self.updated = monotonic()
        self.status = result


def allowed_origin(host, origin, port):
    public_host = os.getenv("SCOUT_HOSTNAME") or os.getenv("RENDER_EXTERNAL_HOSTNAME")
    if public_host:
        return host == public_host and origin == f"https://{public_host}"
    return host in (f"127.0.0.1:{port}", f"localhost:{port}") and origin in (None, f"http://{host}")


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def reply(self, data, code=200, mime="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self.reply({"ok": True})
        if self.path == "/quota":
            return self.reply(quota.read())
        files = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
                 "/app.js": ("app.js", "text/javascript")}
        if self.path in files:
            name, mime = files[self.path]
            return self.reply((ROOT / "static" / name).read_bytes(), mime=mime)
        if self.path in ("/sample/bangalore", "/sample/texas"):
            folder = ROOT.parent / "samples" / self.path.split("/")[-1]
            return self.reply({"brief": json.loads((folder / "brief.json").read_text()),
                               "markdown": (folder / "brief.md").read_text()})
        self.send_error(404)

    def do_POST(self):
        host = self.headers.get("Host")
        if (not allowed_origin(host, self.headers.get("Origin"), self.server.server_port)
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16000:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict) or not isinstance(data.get("key", ""), str):
                raise ValueError
        except ValueError:
            return self.send_error(400)
        with lock:
            for key, old in list(runs.items()):
                if old.status["state"] != "running" and monotonic() - old.updated > 1800:
                    del runs[key]
            run = runs.get(data.get("key"))
            if self.path == "/status":
                if not run:
                    return self.reply({"state": "error", "message": "Session expired. Start a new brief."})
                status = run.status
                # Tabs opened before plan review treat any new state as a finished brief.
                if status["state"] == "review" and data.get("planReview") is not True:
                    return self.reply({"state": "error", "message": "Refresh this tab and retry to review your search plan."})
                return self.reply({**status, "token_usage": run.usage.snapshot()})
            text = data.get("text")
            if self.path == "/review" and run and run.status["state"] == "review":
                decision = data.get("decision")
                if decision not in ("approve", "cancel") and not isinstance(decision, dict):
                    return self.reply({"message": "Choose an action for the plan."}, 400)
                value = Command(resume=decision)
                run.status = {"state": "running", "stage": "Reviewing plan"}
            elif not isinstance(text, str) or not text.strip() or len(text) > 2000:
                return self.reply({"message": "Enter up to 2,000 characters."}, 400)
            elif self.path == "/start":
                if not all(os.getenv(k) for k in ("GROQ_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY")):
                    return self.reply({"message": "Add Groq and Adzuna keys to .env and restart Scout."}, 400)
                profile, choice = data.get("profile"), data.get("currency")
                if profile is not None:
                    if not isinstance(profile, str) or not re.fullmatch(r"[0-9a-f]{32}", profile):
                        return self.reply({"message": "Invalid browser profile."}, 400)
                    profile = "web-" + profile
                if choice not in [None, "auto", *OPTIONS]:
                    return self.reply({"message": "Invalid salary currency."}, 400)
                if not start_allowed(starts, monotonic()):
                    return self.reply({"message": "Live search limit reached (5 per minute, 30 per hour across the demo). Try a saved example or retry later."}, 429)
                if choice and profile:
                    saved = currency_preference(self.server.store, profile) or "auto"
                    if saved != choice:
                        currency_preference(self.server.store, profile, choice)
                run = Run(self.server.store, profile)
                runs[run.key] = run
                value = {"original": text.strip()}
            elif self.path == "/resume" and run and run.status["state"] == "paused":
                value = Command(resume=text.strip())
                run.status = {"state": "running", "stage": "Resuming your search"}
            else:
                return self.reply({"message": "Session unavailable. Start a new brief."}, 409)
            Thread(target=run.process, args=(value,), daemon=True).start()
        self.reply({"key": run.key})


if __name__ == "__main__":
    load_dotenv(ROOT.parent / ".env")
    host = "0.0.0.0" if os.getenv("PORT") else "127.0.0.1"
    port = int(os.getenv("PORT", "8765"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Scout is running at http://{host}:{port}", flush=True)
    with open_store() as server.store:
        server.serve_forever()
