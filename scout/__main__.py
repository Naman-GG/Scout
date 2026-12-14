import argparse
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from groq import APIError
from langchain_core.exceptions import OutputParserException
from langchain_groq import ChatGroq
from langgraph.types import Command

from .graph import build_graph
from .jobs import SearchError
from .preferences import OPTIONS, currency_preference, open_store
from .quota import GroqQuota
from .usage import TokenUsage, observe_usage


def create_model(*, http_client=None):
    return ChatGroq(http_client=http_client, model=os.getenv("SCOUT_MODEL", "openai/gpt-oss-120b"),
                     temperature=0, reasoning_effort="low", timeout=45, max_retries=3)


def read_plan(prompt):
    plan = prompt["plan"]
    print(f"\n{prompt['role']} in {prompt['location']} ({prompt['country'].upper()})",
          prompt["details"], file=sys.stderr)
    if prompt.get("error"):
        print(prompt["error"], file=sys.stderr)
    while True:
        print(f"Titles: {' | '.join(plan['titles'])}\nLookback: {plan['days']} days"
              f"  Target: {plan['target']} postings", file=sys.stderr)
        print("[a]pprove, [e]dit or [c]ancel? ", end="", file=sys.stderr, flush=True)
        choice = input().strip().lower()
        if choice in ("a", "approve"):
            return "approve" if plan == prompt["plan"] else plan
        if choice in ("c", "cancel"):
            return "cancel"
        if choice in ("e", "edit"):
            updated = plan.copy()
            for key, label in (("titles", "Titles separated by |"), ("days", "Days"), ("target", "Target")):
                print(f"{label} (Enter to keep): ", end="", file=sys.stderr, flush=True)
                value = input().strip()
                if value:
                    updated[key] = value.split("|") if key == "titles" else value
            try:
                plan = dict(updated, days=int(updated["days"]), target=int(updated["target"]))
            except ValueError:
                print("Enter whole numbers for days and target.", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="Search for relevant job postings.")
    parser.add_argument("request", help="Role, location and optional hiring constraints")
    parser.add_argument("--brief-out", type=Path, metavar="DIRECTORY",
                        help="Write the market brief to brief.json and brief.md")
    parser.add_argument("--auto-approve", action="store_true", help="Skip the search plan review")
    parser.add_argument("--currency", choices=["auto", *OPTIONS],
                        help="Remember a pay currency for future searches, or auto to clear")
    options = parser.parse_args()
    load_dotenv(".env")
    required = ("GROQ_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        parser.error("Add these values to Joveo/.env: " + ", ".join(missing))

    usage = TokenUsage()
    quota = GroqQuota()
    hooks = {"request": [quota.pace], "response": [quota.observe, observe_usage]}
    with open_store() as store, httpx.Client(event_hooks=hooks) as client, usage.track():
        if options.currency:
            currency_preference(store, "cli", options.currency)
        try:
            return run(options, create_model(http_client=client), usage, store)
        finally:
            print("Groq usage", json.dumps(usage.snapshot()), file=sys.stderr)


def run(options, model, usage, store=None):
    graph = build_graph(model, require_approval=not options.auto_approve, store=store)
    config = {"configurable": {"thread_id": str(uuid4()), "profile": "cli"}}
    result = graph.invoke({"original": options.request}, config)
    while result.get("__interrupt__"):
        prompt = result["__interrupt__"][0].value
        if isinstance(prompt, dict):
            answer = read_plan(prompt)
        else:
            for question in prompt:
                print(question, file=sys.stderr)
            print("Your answer: ", end="", file=sys.stderr, flush=True)
            answer = input().strip()
        result = graph.invoke(Command(resume=answer), config)
    if result.get("cancelled"):
        print("Search cancelled.", file=sys.stderr)
        return 0
    brief = result.get("brief")
    if options.brief_out and brief:
        try:
            options.brief_out.mkdir(parents=True, exist_ok=True)
            (options.brief_out / "brief.json").write_text(
                brief.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
            (options.brief_out / "brief.md").write_text(brief.to_markdown(), encoding="utf-8")
        except OSError as error:
            sys.exit(f"Could not write the market brief: {error}")
    result["token_usage"] = usage.snapshot()
    result.pop("candidates", None)
    result.pop("skill_parts", None)
    result["count"] = len(result.get("postings", []))
    print(json.dumps(result, default=lambda obj: obj.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0 if "plan" in result else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SearchError as error:
        sys.exit(str(error))
    except APIError as error:
        sys.exit(f"Groq request failed ({getattr(error, 'status_code', 'connection error')}). Check model, quota and credentials.")
    except (ValueError, OutputParserException):
        sys.exit("Invalid model response. Try again with a specific role and location.")
    except (EOFError, KeyboardInterrupt):
        sys.exit("Search cancelled.")
