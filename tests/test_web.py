from langgraph.types import Command

from scout.web import Run
from test_graph import workflow


def test_web_run_resumes_same_graph_and_exports_brief(monkeypatch):
    run = Run()
    run.graph, calls = workflow(monkeypatch)
    run.process({"original": "Engineer, Texas"})
    assert run.status["state"] == "paused"
    assert len(run.status["questions"]) == 2
    assert not calls
    answer = "Mid-level software engineer, Austin, Texas"
    run.process(Command(resume=answer))
    assert run.status["state"] == "done"
    assert run.status["brief"]["location"] == "Austin"
    assert answer in run.status["markdown"]
    assert run.graph is None
