# Talent Market Scout

Day 1 covers hiring intake, clarification and retrieval. The CLI prints a JSON search
result containing the interpreted request, clarification history, search plan,
queries, screened count, matching postings and warnings. Market statistics and
client briefs are planned for Day 2.

## Local setup

Use Python 3.11–3.14 and uv. Run these commands from the repository root.

```sh
uv sync --locked
cp -n .env.example .env
```

Set GROQ_API_KEY, ADZUNA_APP_ID and ADZUNA_APP_KEY in .env. The default
SCOUT_MODEL is openai/gpt-oss-120b on Groq. Keep credentials local.

```sh
uv run python -m scout "Data Analyst, Bangalore"
uv run python -m scout "Engineer, Texas"
```

Answer any clarification questions together on one line. The process keeps a
LangGraph checkpoint in memory and resumes the same thread. Closing the process
discards that checkpoint. Two unresolved clarification rounds end the run.

## Search behavior

The model proposes title alternatives and calls Adzuna once per round.
The first query uses the resolved role. For mid-level requests it tries the
explicit level first, then allows broader titles while screening against the
original seniority. The graph fixes location and lookback across attempts and
allows up to two expansions with unused titles. Each call requests the remaining
target plus 15 ads, capped at 100.
The default target is 30 relevant ads over 30 days. The result is a sample.

Before screening, the graph groups repeated IDs and reposts by normalized title
and location. RapidFuzz compares descriptions locally. For the same normalized
employer, fuzzy matches require at least 160 normalized characters and 94%
similarity. A name differing by an AI suffix requires 85% similarity and a
shared 250-character passage. Cross-publisher matches require identical long
text naming an employer at the start. Conflicting detected requisition IDs or
disclosed pay prevent a merge. The first record represents the group and
`duplicates` retains the other source IDs and URLs across search rounds.

Groq screens new ads in groups of 45 using the title, location
and up to 240 description characters. Each entry in `postings` has a `relevance`
label. Confirmed matches satisfy the request. Probable matches fit the role and
location but lack evidence for a secondary constraint such as seniority. Both
count toward the target. Rejected ads are excluded. The three counts in
`relevance_counts` sum to the number of unique ads screened.

`relevance_confidence_cap` limits confidence for findings about the combined
sample. The ceiling is Low with no confirmed matches, Medium for a mix, and
High for confirmed matches only. This conservative rule captures uncertainty
in sample selection. Individual findings still need their own evidence checks.
A failed expansion keeps previously screened results with a warning.
Transient HTTP retries are separate from search expansions.

## Known limitations

- The Groq organization used for testing allowed 8,000 tokens per minute for
  GPT-OSS 120B. Screening several batches can trigger HTTP 429 responses,
  delaying the search or ending it if retries run out.
- Short Adzuna excerpts can hide duties or seniority. The screening step can
  miss valid matches, especially for requests with a specific experience level.
- Repost detection estimates unique ads. Shared boilerplate can hide distinct
  vacancies, and heavily rewritten reposts may still count twice.

## Offline verification

```sh
uv run pytest -q
```

Tests simulate Groq and Adzuna HTTP responses and need no credentials.
Live searches send hiring inputs and job excerpts to Groq and search terms to Adzuna.
