import json
from threading import Barrier, Lock

import httpx
import pytest
from groq import RateLimitError
from langgraph.types import Command

from scout.graph import Request, SearchPlan, build_graph
from scout.preferences import currency_preference, open_store
from scout.quota import GroqQuota
from scout.recovery import InvalidModelOutput, generate
from scout.skills import SkillBatch, analyze_skills
from scout.usage import TokenUsage
from test_graph import CONFIG, workflow
from test_market import posting


def test_corrections_do_not_repeat_tool_side_effects(monkeypatch):
    attempts = {}

    def malformed_once(body, data, message):
        stage = next((key for key in ("history", "available", "ads", "skill_ads") if key in data), "plan")
        attempts[stage] = attempts.get(stage, 0) + 1
        if attempts[stage] == 2:
            assert "Correction 1" in body["messages"][0]["content"]
            return
        if stage == "available":
            message["tool_calls"] = []
        else:
            message["content"] = {
                "history": "{", "plan": '{}', "ads": '{"indices":[99],"uncertain":[]}',
                "skill_ads": '{"rows":[]}',
            }[stage]

    graph, calls = workflow(monkeypatch, mutate=malformed_once)
    usage = TokenUsage()
    with usage.track():
        result = graph.invoke({"original": "Data Analyst, Bangalore"}, CONFIG)
    assert len(attempts) == 5 and set(attempts.values()) == {2}
    assert calls == ["Data Analyst"]
    assert result["analysis"].skills.counts == {"SQL": 1}
    assert usage.snapshot()["totals"]["calls"] == 10


def test_critical_failure_is_bounded(monkeypatch):
    attempts = []

    def broken(body, data, message):
        attempts.append(body)
        message["content"] = "not valid"

    graph, calls = workflow(monkeypatch, mutate=broken)
    with pytest.raises(InvalidModelOutput, match="three attempts"):
        graph.invoke({"original": "Data Analyst, Bangalore"}, CONFIG)
    assert len(attempts) == 3 and not calls


def test_no_format_retries_on_rate_limits():
    class Limited:
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            response = httpx.Response(429, request=httpx.Request("POST", "https://example.org"))
            raise RateLimitError("quota", response=response, body={})

    model = Limited()
    with pytest.raises(RateLimitError):
        generate(model, [("system", "Respond")])
    assert model.calls == 1


def test_parallel_graph_merges_once_and_preserves_order():
    gate = Barrier(2, timeout=5)
    lock = Lock()

    class Model:
        active = peak = calls = 0

        def with_structured_output(self, *args, **kwargs):
            return self

        def invoke(self, messages):
            with lock:
                self.calls += 1
                self.active += 1
                self.peak = max(self.peak, self.active)
                wait = self.calls <= 2
            try:
                if wait:
                    gate.wait()
                rows = json.loads(messages[-1][1])["skill_ads"]
                if "broken" in rows[0]["text"]:
                    return SkillBatch(rows=[])
                return SkillBatch(rows=[dict(index=r["index"], skills=["SQL"]) for r in reversed(rows)])
            finally:
                with lock:
                    self.active -= 1

    model = Model()
    posts = [posting(i, "Experience with SQL" + (" broken" if i == 48 else "")) for i in range(205)]
    graph = build_graph(model)
    state = dict(request=Request(role="Developer", location="Austin", country="us", details="", questions=[]),
                 plan=SearchPlan(titles=["Developer"], days=30, target=205),
                 postings=posts, screened=205, searches=[{}], relevance_counts={"confirmed": 205})
    graph.update_state(CONFIG, state, as_node="enrich")
    result = graph.invoke(None, CONFIG)
    assert model.peak == 2
    assert len(result["skill_parts"]) == 5
    summary = result["analysis"].skills
    assert summary.analyzed == 193
    assert summary.failed_ids == [f"us/{i}" for i in range(48, 60)]
    assert summary.percentages == {"SQL": 100}
    assert result["brief"].run_notes.postings_analysed == 205
    assert result["analysis"] == analyze_skills(result["analysis"], posts, model)


def test_preferences_across_restarts_threads_and_clarification(monkeypatch, tmp_path):
    monkeypatch.setenv("SCOUT_DATA_DIR", str(tmp_path))
    with open_store() as store:
        currency_preference(store, "web-a", "EUR")
    with open_store() as store:
        graph, _ = workflow(monkeypatch, store=store, approval=True)
        config = {"configurable": {"thread_id": "first", "profile": "web-a"}}
        graph.invoke({"original": "Engineer, Texas"}, config)
        paused = graph.invoke(Command(resume="Software engineer, Austin"), config)
        assert "EUR" in paused["__interrupt__"][0].value["details"]
        result = graph.invoke(Command(resume="approve"), config)
        assert result["analysis"].compensation.currency == "EUR"

        def run(thread, profile, mutate=None):
            graph, _ = workflow(monkeypatch, store=store, mutate=mutate)
            config = {"configurable": {"thread_id": thread, "profile": profile}}
            return graph.invoke({"original": "Data Analyst, Bangalore"}, config)["analysis"].compensation.currency

        def explicit(body, data, message):
            if "history" in data:
                message["content"] = json.dumps(dict(json.loads(message["content"]), details="Pay in USD"))

        assert run("second", "web-a", explicit) == "USD"
        assert run("third", "web-a") == "EUR"
        assert run("fourth", "web-b") == "INR"
        currency_preference(store, "web-a", "auto")
        assert run("fifth", "web-a") == "INR"


def test_budget_reservations_do_not_reuse_same_tokens(monkeypatch):
    now = [0]
    monkeypatch.setattr("scout.quota.monotonic", lambda: now[0])
    monkeypatch.setattr("scout.quota.sleep", lambda delay: now.__setitem__(0, now[0] + delay))
    quota = GroqQuota()
    response = httpx.Response(200, headers={"x-ratelimit-limit-tokens": "6000",
                                           "x-ratelimit-remaining-tokens": "1000"})
    quota.observe(response)
    request = httpx.Request("POST", "https://example.org", content=b"x" * 1464)
    quota.pace(request)
    assert now[0] == 0
    quota.observe(response)
    quota.pace(request)
    assert now[0] == 10


@pytest.mark.parametrize("code", ["json_validate_failed", "tool_use_failed", "invalid_request_error"])
def test_groq_400_only_retries_generated_output_errors(code):
    from groq import BadRequestError

    class Rejected:
        calls = 0

        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                response = httpx.Response(400, request=httpx.Request("POST", "https://example.org"))
                raise BadRequestError("invalid", response=response, body={"error": {"code": code}})
            return "valid"

    model = Rejected()
    if code == "invalid_request_error":
        with pytest.raises(BadRequestError):
            generate(model, [("system", "Respond")])
        assert model.calls == 1
    else:
        assert generate(model, [("system", "Respond")]) == "valid"
        assert model.calls == 2
