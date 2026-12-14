import json

import httpx
from langchain_groq import ChatGroq
from langgraph.types import Command

from scout.graph import build_graph
from scout.usage import observe_usage

CONFIG = {"configurable": {"thread_id": "test-run"}}


def workflow(monkeypatch, ambiguous=False, thin=False, vague=False, discovery=lambda *args: ([], []),
             approval=False, store=None, mutate=None):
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
                if data["request"] == "SDE3 in Hyderabad":
                    answer.update(role="Software Engineer", location="Hyderabad")
                if data["request"] == "Engineer, Texas":
                    if data["history"]:
                        answer.update(role="Software Engineer", location="Austin", country="us",
                                      details="Mid-level, any work mode", questions=[])
                    else:
                        answer.update(role="Engineer", location="Texas", country="us", questions=[])
            elif "skill_ads" in data:
                answer = {"rows": [{"index": ad["index"], "skills": ["SQL"]} for ad in data["skill_ads"]]}
            elif "ads" in data:
                answer = {"indices": [0], "uncertain": []}
            else:
                answer = dict(titles=["Data Analyst", "BI Analyst", "Analytics Analyst"], days=30,
                              target=30 if thin else 1)
            message["content"] = json.dumps(answer)
        if mutate:
            mutate(body, data, message)
        return httpx.Response(200, json={"id": "mock", "object": "chat.completion",
            "model": "openai/gpt-oss-120b", "created": 1,
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}]})

    def adzuna(url, params, timeout):
        calls.append(params["what"])
        row = {"id": "1", "title": "Data Analyst", "company": {"display_name": "Example"},
               "location": {"display_name": "Bangalore"}, "description": "SQL required"}
        if params["where"] == "Austin":
            row.update(title="Mid-level Software Engineer", location={"display_name": "Austin"})
        return httpx.Response(200, json={"results": [row, dict(row, id="2")]})

    monkeypatch.setattr(httpx, "get", adzuna)
    model = ChatGroq(model="openai/gpt-oss-120b", api_key="fixture",
                     http_client=httpx.Client(transport=httpx.MockTransport(groq), event_hooks={"response": [observe_usage]}))
    return build_graph(model, discovery=discovery, require_approval=approval, store=store), calls


def test_clear(monkeypatch):
    graph, calls = workflow(monkeypatch)
    result = graph.invoke({"original": "Data Analyst, Bangalore"}, CONFIG)
    assert calls == ["Data Analyst"]
    assert len(result["postings"]) == 1
    assert result["relevance_counts"] == {"confirmed": 1, "probable": 0, "rejected": 0}
    assert result["relevance_confidence_cap"] == "High"
    assert list(result["analysis"].evidence) == ["in/1"]
    assert result["analysis"].evidence["in/1"].duplicates[0].id == "in/2"
    assert result["analysis"].demand.relevant_postings == 1
    assert result["analysis"].demand.top_employers == {"Example": 1}
    assert result["analysis"].compensation.median is None
    assert result["analysis"].skills.counts == {"SQL": 1}
    assert graph.get_state(CONFIG).values["analysis"] == result["analysis"]
    assert not result["warnings"]
    brief = result["brief"]
    assert brief.run_notes.clarifications == []
    assert brief.recommendations.salary_band is None
    assert brief.recommendations.top_skills == ["SQL"]
    assert graph.get_state(CONFIG).values["brief"] == brief
    payload = json.loads(brief.model_dump_json())
    assert all(item["supporting_count"] == len(item["posting_ids"]) for item in payload["insights"])
    assert all(f"## {section}" in brief.to_markdown() for section in
               ("Summary", "Insights", "Recommendations", "Hiring outlook", "Run notes"))


def test_search_scope_and_alternatives():
    from scout.graph import Request, search_titles

    request = Request(role="Data Analyst", location="Bangalore", country="in", details="", questions=[])
    proposals = ["Data Engineer", "Business Analyst", "Data Analyst Bangalore",
                 "Remote BI Analyst", "BI Analyst", "bi analyst", "Data Analyst Reporting"]
    assert search_titles(request, proposals) == ["Data Analyst", "BI Analyst"]


def test_level_first_then_broader_titles():
    from scout.graph import Request, search_titles

    request = Request(role="Software Engineer", location="Austin", country="us",
                      details="Mid-level, any work mode", questions=[])
    assert search_titles(request, ["Software Engineer", "Software Developer"]) == [
        "Mid Level Software Engineer", "Software Engineer", "Software Developer"
    ]


def test_generic_role_pauses_even_when_model_skips_questions(monkeypatch):
    graph, calls = workflow(monkeypatch)
    result = graph.invoke({"original": "Engineer, Texas"}, CONFIG)
    assert "discipline" in result["__interrupt__"][0].value[0]
    assert not calls


def test_texas_brief_resumes_after_clarification(monkeypatch):
    graph, calls = workflow(monkeypatch)
    paused = graph.invoke({"original": "Engineer, Texas"}, CONFIG)
    questions = list(paused["__interrupt__"][0].value)
    assert len(questions) == 2 and not calls and "brief" not in paused
    answer = "Mid-level software engineer in Austin, Texas, USA. Any work mode."
    final = graph.invoke(Command(resume=answer), CONFIG)
    brief = final["brief"]
    assert brief.location == "Austin"
    assert brief.role == "Software Engineer"
    notes = brief.model_dump(mode="json")["run_notes"]
    assert notes["clarifications"] == [{"questions": questions, "answer": answer}]
    assert all(question in brief.to_markdown() for question in questions)
    assert answer in brief.to_markdown()


def test_resume_and_broaden(monkeypatch):
    graph, calls = workflow(monkeypatch, ambiguous=True, thin=True)
    result = graph.invoke({"original": "Analyst, Bangalore"}, CONFIG)
    assert result["__interrupt__"] and not calls
    result = graph.invoke(Command(resume="Data Analyst"), CONFIG)
    assert result["history"][0]["answer"] == "Data Analyst"
    assert result["original"] == "Analyst, Bangalore"
    assert len(calls) == 3 and len(result["postings"]) == 1
    assert result["warnings"]
    brief = result["brief"]
    assert brief.run_notes.clarifications[0].answer == "Data Analyst"
    assert brief.run_notes.clarifications[0].questions == ["Which discipline?"]
    assert brief.run_notes.search_attempts == 3
    assert "Below the search target" in brief.to_markdown()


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


def test_title_conflicts_respect_request():
    from scout.graph import Request, title_conflicts

    request = Request(role="Software Engineer", details="Mid-level", location="Austin",
                      country="us", questions=[])
    assert title_conflicts(request, "Full Stack Software Developer - AI Trainer")
    assert title_conflicts(request, "Sr. Software Engineer")
    assert not title_conflicts(request, "Software Engineer II - AI Platform")
    assert not title_conflicts(request, "Software Engineer")
    request.details = ""
    assert not title_conflicts(request, "Senior Software Engineer")
    request.role = "AI Trainer"
    assert not title_conflicts(request, "Software Engineer - AI Trainer")


def engineering_ad(posting_id, title):
    return dict(id=posting_id, title=title, company="Example", location="Austin",
                description="Build APIs", url="", created=None, salary_min=None,
                salary_max=None, salary_is_predicted=None)


def test_probable_counts_toward_target_and_conflict_is_rejected(monkeypatch):
    from scout.graph import Request, SearchPlan

    graph, calls = workflow(monkeypatch)
    request = Request(role="Software Engineer", location="Austin", country="us",
                      details="Mid-level", questions=[])
    state = dict(request=request, plan=SearchPlan(titles=["Software Engineer"], days=30, target=1),
                 candidates=[engineering_ad("us/1", "Software Engineer II"),
                             engineering_ad("us/2", "Senior Software Engineer")],
                 searches=[{}])
    config = graph.update_state(CONFIG, state, as_node="search")
    result = graph.invoke(None, config)
    assert result["postings"] == [dict(state["candidates"][0], relevance="probable")]
    assert result["relevance_counts"] == {"confirmed": 0, "probable": 1, "rejected": 1}
    assert result["relevance_confidence_cap"] == "Low"
    assert list(result["analysis"].evidence) == ["us/1"]
    assert result["warnings"] and not calls


def test_mixed_sample_preserves_earlier_matches(monkeypatch):
    from scout.graph import Request, SearchPlan

    graph, calls = workflow(monkeypatch)
    first = engineering_ad("us/1", "Mid-level Software Engineer")
    second = engineering_ad("us/2", "Software Engineer")
    state = dict(
        request=Request(role="Software Engineer", location="Austin", country="us",
                        details="Mid-level", questions=[]),
        plan=SearchPlan(titles=["Software Engineer"], days=30, target=2),
        candidates=[first, second], screened=1, searches=[{}, {}],
        postings=[dict(first, relevance="confirmed")],
    )
    config = graph.update_state(CONFIG, state, as_node="broaden")
    result = graph.invoke(None, config)
    assert result["relevance_counts"] == {"confirmed": 1, "probable": 1, "rejected": 0}
    assert result["relevance_confidence_cap"] == "Medium"
    assert not calls


def test_independent_source_survives_adzuna_failure(monkeypatch):
    from scout.jobs import Posting

    ad = Posting(id="in/ashby/headout/one", company="Headout", location="Bengaluru, India",
                 title="Data Analyst", description="SQL required", url="https://example.org/1",
                 salary_min=None, salary_max=None, salary_is_predicted=None, created=None)
    direct = {**ad.model_dump(), "provider": "ashby"}
    graph, _ = workflow(monkeypatch, discovery=lambda *args: ([direct], ["workable/euromonitor"]))
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: httpx.Response(403))
    result = graph.invoke({"original": "Data Analyst, Bangalore"}, CONFIG)
    assert result["postings"][0]["id"] == ad.id
    assert result["analysis"].skills.counts == {"SQL": 1}
    assert "403" in result["warnings"][0]
    assert "workable/euromonitor" in result["warnings"][1]


def test_cli_approve_edited_plan(monkeypatch):
    from scout.__main__ import read_plan

    answers = iter(["e", "Data Analyst|BI Analyst", "14", "", "a"])
    monkeypatch.setattr("builtins.input", lambda: next(answers))
    prompt = dict(role="Data Analyst", location="Bangalore", country="in", details="",
                  plan=dict(titles=["Data Analyst"], days=30, target=30))
    assert read_plan(prompt) == dict(titles=["Data Analyst", "BI Analyst"], days=14, target=30)


def test_sde3_intake_recovers_grade_the_model_dropped(monkeypatch):
    graph, calls = workflow(monkeypatch, approval=True)
    result = graph.invoke({"original": "SDE3 in Hyderabad"}, CONFIG)
    prompt = result["__interrupt__"][0].value
    assert prompt["role"] == "Software Engineer III"
    assert "SDE3" in prompt["details"]
    assert prompt["plan"]["titles"][:2] == ["Software Engineer III", "Software Engineer"]
    assert not calls


def test_sde_grade_survives_broader_queries():
    from scout.graph import Request, search_titles, title_conflicts
    from scout.seniority import canonical_role, requested_grade

    assert requested_grade("sde3 in Hyderabad") == 3
    assert requested_grade("SDE-III") == 3
    assert requested_grade("Software Development Engineer - 3") == 3
    assert requested_grade("Software Engineer 3 years experience") is None
    assert requested_grade("SDE3", [{"answer": "SDE2 instead"}]) == 2
    assert requested_grade("SDE3", [{"answer": "any level"}]) is None
    assert canonical_role("Backend SDE2", 2) == "Backend Software Engineer II"
    request = Request(role="Software Engineer III", details="SDE3", country="in",
                      location="Hyderabad", questions=[])
    assert search_titles(request, ["Software Developer"]) == [
        "Software Engineer III", "Software Engineer", "Software Developer"]
    for title in ["SDE-2", "Software Engineer I", "Manager, Software Engineering",
                  "Junior Software Engineer", "Director of Software Engineering", "Principal Software Engineer"]:
        assert title_conflicts(request, title)
    for title in ["Software Engineer", "Software Development Engineer III", "Senior Software Engineer"]:
        assert not title_conflicts(request, title)


def test_sde3_requires_explicit_grade_for_confirmation(monkeypatch):
    from scout.graph import Request, SearchPlan
    graph, _ = workflow(monkeypatch)
    for title, expected in [("Software Engineer III", "confirmed"), ("Senior Software Engineer", "probable")]:
        state = dict(request=Request(role="Software Engineer III", location="Austin", country="us",
                                     details="SDE3", questions=[]),
                     plan=SearchPlan(titles=["Software Engineer"], days=30, target=1),
                     candidates=[engineering_ad("us/1", title)], searches=[{}])
        config = graph.update_state({"configurable": {"thread_id": title}}, state, as_node="search")
        result = graph.invoke(None, config)
        assert result["postings"][0]["relevance"] == expected
