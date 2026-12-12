import json

import httpx
from langchain_groq import ChatGroq
from langgraph.types import Command

from scout.graph import build_graph

CONFIG = {"configurable": {"thread_id": "test-run"}}


def workflow(monkeypatch, ambiguous=False, thin=False, vague=False):
    monkeypatch.setenv("ADZUNA_APP_ID", "fixture")
    monkeypatch.setenv("ADZUNA_APP_KEY", "fixture")
    calls = []

    def groq(request):
        body = json.loads(request.content)
        data = json.loads(body["messages"][-1]["content"])
        message = {"role": "assistant"}
        if "tools" in body:
            query = data["plan"]["titles"][len(data["previous"])]
            args = dict(query=query, country="in", location="Bangalore", days=30)
            message["tool_calls"] = [{"id": "call", "type": "function", "function": {
                "name": "search_jobs", "arguments": json.dumps(args)}}]
        else:
            if "history" in data:
                ask = vague or (ambiguous and not data["history"])
                answer = dict(role="Data Analyst", location="Bangalore", country="in",
                              details="", questions=["Which discipline?"] if ask else [])
                if data["request"] == "Engineer, Texas" and not data["history"]:
                    answer.update(role="Engineer", location="Texas", country="us", questions=[])
            elif "ads" in data:
                answer = {"indices": [0]}
            else:
                answer = dict(titles=["Data Analyst", "BI Analyst", "Analytics Analyst"], days=30,
                              target=30 if thin else 1)
            message["content"] = json.dumps(answer)
        return httpx.Response(200, json={"id": "mock", "object": "chat.completion",
            "model": "openai/gpt-oss-120b", "created": 1,
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}]})

    def adzuna(url, params, timeout):
        calls.append(params["what"])
        row = {"id": "1", "title": "Data Analyst", "company": {"display_name": "Example"},
               "location": {"display_name": "Bangalore"}, "description": "SQL required"}
        return httpx.Response(200, json={"results": [row, dict(row, id="2")]})

    monkeypatch.setattr(httpx, "get", adzuna)
    model = ChatGroq(model="openai/gpt-oss-120b", api_key="fixture",
                     http_client=httpx.Client(transport=httpx.MockTransport(groq)))
    return build_graph(model), calls


def test_clear(monkeypatch):
    graph, calls = workflow(monkeypatch)
    result = graph.invoke({"original": "Data Analyst, Bangalore"}, CONFIG)
    assert calls == ["Data Analyst"]
    assert len(result["postings"]) == 1
    assert not result["warnings"]


def test_generic_role_pauses_even_when_model_skips_questions(monkeypatch):
    graph, calls = workflow(monkeypatch)
    result = graph.invoke({"original": "Engineer, Texas"}, CONFIG)
    assert "discipline" in result["__interrupt__"][0].value[0]
    assert not calls


def test_resume_and_broaden(monkeypatch):
    graph, calls = workflow(monkeypatch, ambiguous=True, thin=True)
    result = graph.invoke({"original": "Analyst, Bangalore"}, CONFIG)
    assert result["__interrupt__"] and not calls
    result = graph.invoke(Command(resume="Data Analyst"), CONFIG)
    assert result["history"][0]["answer"] == "Data Analyst"
    assert result["original"] == "Analyst, Bangalore"
    assert len(calls) == 3 and len(result["postings"]) == 1
    assert result["warnings"]


def test_unresolved(monkeypatch):
    graph, calls = workflow(monkeypatch, vague=True)
    graph.invoke({"original": "Engineer"}, CONFIG)
    graph.invoke(Command(resume="anything"), CONFIG)
    result = graph.invoke(Command(resume="unsure"), CONFIG)
    assert result["warnings"] and not calls


def test_partial_failure_preserves_results(monkeypatch):
    graph, calls = workflow(monkeypatch, thin=True)
    first_page = httpx.get

    def fail_expansion(*args, **kwargs):
        if calls:
            return httpx.Response(429, headers={"Retry-After": "60"})
        return first_page(*args, **kwargs)

    monkeypatch.setattr(httpx, "get", fail_expansion)
    result = graph.invoke({"original": "Data Analyst, Bangalore"}, CONFIG)
    assert len(result["postings"]) == 1
    assert "longer wait" in result["warnings"][0]


def test_rate_limit_recovery(monkeypatch):
    graph, _ = workflow(monkeypatch)
    first_page = httpx.get
    waits = []

    def retry_once(*args, **kwargs):
        if not waits:
            return httpx.Response(429, headers={"Retry-After": "4"})
        return first_page(*args, **kwargs)

    monkeypatch.setattr(httpx, "get", retry_once)
    monkeypatch.setattr("scout.jobs.time.sleep", waits.append)
    result = graph.invoke({"original": "Data Analyst, Bangalore"}, CONFIG)
    assert waits == [4]
    assert len(result["postings"]) == 1
