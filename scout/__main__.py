import argparse
import json
import os
import sys
from uuid import uuid4

from dotenv import load_dotenv
from groq import APIError
from langchain_core.exceptions import OutputParserException
from langchain_groq import ChatGroq
from langgraph.types import Command

from .graph import build_graph
from .jobs import SearchError


def main():
    parser = argparse.ArgumentParser(description="Search for relevant job postings.")
    parser.add_argument("request", help="Role, location and optional hiring constraints")
    options = parser.parse_args()
    load_dotenv(".env")
    required = ("GROQ_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        parser.error("Add these values to Joveo/.env: " + ", ".join(missing))

    model = ChatGroq(model=os.getenv("SCOUT_MODEL", "openai/gpt-oss-120b"),
                     temperature=0, reasoning_effort="low", timeout=45, max_retries=3)
    graph = build_graph(model)
    config = {"configurable": {"thread_id": str(uuid4())}}
    result = graph.invoke({"original": options.request}, config)
    while result.get("__interrupt__"):
        for question in result["__interrupt__"][0].value:
            print(question, file=sys.stderr)
        print("Your answer: ", end="", file=sys.stderr, flush=True)
        result = graph.invoke(Command(resume=input().strip()), config)
    result.pop("candidates", None)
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
