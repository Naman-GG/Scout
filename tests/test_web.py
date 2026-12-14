from langgraph.types import Command

from scout.web import Run
from test_graph import workflow


def test_web_run_resumes_same_graph_and_exports_brief(monkeypatch):
    run = Run()
    run.graph, calls = workflow(monkeypatch, approval=True)
    run.process({"original": "Engineer, Texas"})
    assert run.status["state"] == "paused"
    assert len(run.status["questions"]) == 2
    assert not calls
    answer = "Mid-level software engineer, Austin, Texas"
    run.process(Command(resume=answer))
    assert run.status["state"] == "review"
    assert run.status["location"] == "Austin"
    assert not calls
    run.process(Command(resume="approve"))
    assert run.status["state"] == "done"
    assert run.status["brief"]["location"] == "Austin"
    assert answer in run.status["markdown"]
    assert run.graph is None


def test_review_cancel_before_any_provider(monkeypatch):
    boards = []
    run = Run()
    run.graph, calls = workflow(monkeypatch, approval=True, discovery=boards.append)
    run.process({"original": "Data Analyst, Bangalore"})
    assert run.status["state"] == "review"
    run.process(Command(resume="cancel"))
    assert run.status["state"] == "cancelled"
    assert not calls and not boards


def test_only_validated_edits_reach_both_search_paths(monkeypatch):
    boards = []

    def discover(*args):
        boards.append(args)
        return [], []

    run = Run()
    run.graph, calls = workflow(monkeypatch, approval=True, discovery=discover)
    run.process({"original": "Data Analyst, Bangalore"})
    edited = {"titles": ["BI Analyst"], "days": 7, "target": 1}
    for invalid in [dict(edited, titles=[" "]), dict(edited, days=0),
                    dict(edited, titles=["BI Analyst", "bi analyst"]), dict(edited, target=101)]:
        run.process(Command(resume=invalid))
        assert run.status["state"] == "review" and run.status["error"]
        assert not calls and not boards
    run.process(Command(resume=edited))
    assert calls == ["BI Analyst"]
    assert boards == [(["BI Analyst"], "Bangalore", "in", 7)]
    notes = run.status["brief"]["run_notes"]
    assert notes["target_postings"] == 1 and notes["lookback_days"] == 7
