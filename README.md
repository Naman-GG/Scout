# Talent Market Scout

Scout covers hiring intake, clarification, retrieval, demand, compensation and skills. The CLI prints a JSON search
result containing the interpreted request, clarification history, search plan,
queries, screened count, matching postings, warnings, evidence and market findings.

## Local web interface

After setup, run `uv run python -m scout.web` and open
[Scout](http://127.0.0.1:8765). The dashboard opens the saved Bangalore
brief. Select **Engineer, Texas** at the top to see the clarified Austin example. The saved briefs work
without API keys. **New brief** starts a live run with the same LangGraph
workflow and credentials as the CLI. Respond to any clarification questions
in one answer. Review the proposed titles, lookback and target before
starting the search. Keep the tab open until the run completes.

The header shows the shared Groq quota last reported to this server, including
remaining tokens per minute and daily requests. It starts empty until a live
model response arrives. A grey bar marks an older token reading. HTTP 429
responses show a retry timer when Groq supplies one. Checking the bar only
queries the Scout server. Saved examples remain available during rate limits.

Select a metric, skill or employer to inspect supporting ads. **Evidence**
lists all findings and confidence levels. **Run notes** shows the original
request, clarifications, assumptions and sample limitations. **Export**
downloads the displayed brief as Markdown or JSON. The web server allows five new searches per
rolling minute and 30 per rolling hour across all visitors. Clarifications,
plan approvals and saved examples do not consume additional start slots.
These limits count searches, not provider calls. One search can make several
API calls. Restarting the server clears both live sessions and counters.

### Per-run token usage

For a new live brief, open **Run notes → Groq usage for this run**. The table
ranks graph nodes by reported input and output tokens across the entire run,
including resumptions. Calls count HTTP responses, including SDK retries.
A 429 counts as a rate-limited response. Tokens are counted only when Groq
reports usage. Network failures without a response are not counted.
The header shows shared quota, which can refill during a run.

The CLI includes `token_usage` in its JSON result and prints usage to stderr
even on interruption. Saved examples and exported market briefs do not
include these diagnostics.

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

## Search plan approval

Both the web UI and CLI pause after planning, before the first jobs API call.
A clear request goes straight to review. An ambiguous one first pauses for
clarification. The model runs during intake and planning, even if you cancel.

- **Approve and search** starts with the first title. Scout can use the
  other approved titles to broaden the search if needed.
- **Edit plan** changes the titles (1–3 distinct entries), lookback (1–90
  days) or target (1–100 relevant postings). The target guides when to stop
  searching and a batch can exceed it. Screening still uses the resolved
  request. Start a new brief to change role or location.
- **Cancel** ends the run and keeps the previous dashboard visible.

The CLI accepts `a`, `e` or `c`. Separate edited titles with `|` and press
Enter to keep an existing value. For automated CLI runs, `--auto-approve`
skips plan review. Clarification still runs for ambiguous requests.
The graph checkpoints the draft before the review node calls `interrupt()`.
A decision resumes that thread without calling the planner again.

## Search behavior

The model proposes title alternatives and calls Adzuna once per round.
The first query uses the resolved role. For mid-level requests it tries the
explicit level first, then allows broader titles while screening against the
original seniority. The graph fixes location and lookback across attempts and
allows up to two expansions with unused titles. Each call requests the remaining
target plus 15 ads, capped at 100.
The default target is 30 relevant ads over 30 days. The result is a sample.

For explicit software grades such as SDE3, SDE-III or Software Engineer 3,
Scout searches for Software Engineer III first and preserves the grade when
broadening. It excludes conflicting numbered grades and screens out likely
level mismatches such as manager roles for SDE3. A generic senior title
alone cannot confirm level III. Confirmation requires the requested grade
in the title or screening excerpt as well as model acceptance. Employer
ladders differ, so Scout does not equate SDE3 with an employer-specific L5.

### Direct employer searches

Scout also fetches full public postings once per run from a small registry in
`scout/discovery.py`. These jobs can enter the sample even when Adzuna has
no matching result. No extra API keys are required.

| Country | [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) | Workable |
| --- | --- | --- |
| US | Base Power Company, Etude | Shift Robotics |
| India | Headout | Euromonitor |
| UK | | Suade, Starling, Euromonitor |

Scout filters by the primary city and country, publication window and title
phrases from the request and plan. Ashby uses the latest publication time.
Workable date-only values use midnight UTC. Jobs without sufficient location
or publication evidence are skipped. City matching can miss remote, regional
and secondary locations. The direct boards are a convenience sample and can
skew employer and skill frequencies. They do not measure market share.

Direct jobs have a `provider` and a country/provider/board/job ID. Failed
boards appear in `board_failures`. Discovery runs on the first round only.
An Adzuna outage keeps available direct candidates and adds a warning.
The CLI still requires Adzuna credentials. The per-call Adzuna limit excludes
direct results. Each additional group of three long descriptions can require
another Groq request.

### Screening and deduplication

Before screening, the graph groups repeated IDs and reposts by normalized title
and location. RapidFuzz compares descriptions locally. For the same normalized
employer, fuzzy matches require at least 160 normalized characters and 94%
similarity. A name differing by an AI suffix requires 85% similarity and a
shared 250-character passage. Cross-publisher matches require identical long
text naming an employer at the start. Conflicting detected requisition IDs or
disclosed pay prevent a merge. Direct listings appear first. A matching title, city,
employer and at least 50 matching opening words can join a truncated
Adzuna excerpt to a direct listing. The full listing represents the group and
`duplicates` retains the other source IDs and URLs across search rounds.

Groq screens new ads in groups of 45 using the title, location
and up to 140 description characters in compact indexed rows. Each entry in `postings` has a `relevance`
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

## Evidence and analysis

After screening, `analysis.evidence` indexes each accepted posting by its primary
ID. Join that ID to `postings` for the original text and salary bounds. Duplicate
IDs and URLs stay attached to their primary posting. Dates with time zones are
converted to UTC. Missing or unparseable dates remain unknown.

The pay source is `reported` when Adzuna explicitly marks a usable pay value
as non-predicted. Other states are `predicted`, `unknown` (flag absent),
`invalid` and `missing`. Currency and pay period still need verification.
Skills remain null until extraction runs. An empty skill list means extraction
found no skills.

## Demand and volume

`analysis.demand` describes the accepted sample. Each unique primary posting
counts once. It ranks up to five employers by posting count, breaking ties
alphabetically after normalizing punctuation, case and common legal suffixes.
Missing employer names stay in the total and are excluded from employer counts.
An advertiser can be a staffing agency, so these counts describe advertised
roles and may differ from the number of employers actually hiring.

The 7-, 14- and 30-day counts overlap. Each includes both endpoints of a
rolling UTC window ending at `as_of`, recorded during evidence preparation.
Missing and future dates are listed separately and excluded from all windows.
Shorter search lookbacks can limit coverage of longer windows.

`analysis.findings` links each nonzero metric to supporting primary IDs.
Zero counts remain in the summary. Confidence describes how much evidence
supports generalizing from the sample. Fewer than 15 supporting ads or a
majority of probable matches yields Low. High requires at least 50 supporting
ads and a fully confirmed sample. Other cases are Medium. These are heuristic
thresholds.

## Market brief

The final graph node builds a Pydantic brief from the analysed postings.
The normal CLI JSON includes it under `brief`. To save the brief as standalone
JSON and Markdown in one run, pass a directory.

```sh
uv run python -m scout "Data Analyst, Bangalore" --brief-out samples/bangalore
uv run python -m scout "Engineer, Texas" --brief-out samples/texas
```

The brief uses the resolved title, the middle 50% of comparable annual pay
ranges' midpoints when available, and the three most common extracted skills.
Insights retain confidence, counts and evidence links. Run notes record
clarifications, sample size, search limits and assumptions.

Hiring outlook uses recent advertising activity as a proxy for competition.
It defaults to Competitive unless there are at least 15 confirmed ads with
usable dates and employer names covering at least 80% of the sample. In that
sample, 25 or more confirmed ads from at least 10 employers in seven days
trigger Hard to fill. Three or fewer ads from at most two employers trigger
Favourable. These thresholds are heuristics. The outlook measures advertising
competition and cannot estimate candidate supply or time to hire.

## Compensation

`analysis.compensation` reports annual pay in one currency. It defaults to the
search country's currency. The disclosure percentage uses all accepted ads as
the denominator. An ad can disclose pay without providing a comparable range.
The output lists exclusions and stores each usable annual range by posting ID.

- Explicit currency and period in a description take precedence over API
  estimates. The matched quote is preserved. Hourly, weekly and monthly rates
  use 2,080 hours, 52 weeks and 12 months per year respectively.
- Otherwise, non-predicted Adzuna ranges are assumed to be annual local pay.
  One-sided ranges, unverified estimates and mismatched currencies are excluded
  from the distribution. No currency conversion is performed. For USD, GBP,
  EUR, CAD, AUD and INR, structured lower bounds below 1,000 without an
  explicit period are flagged as ambiguous.
- Each comparable posting contributes one range midpoint. Quartiles use
  inclusive linear interpolation. One observation yields a median only.
  Without comparable observations all three figures are null.

## Adzuna response and normalization

The [Adzuna search endpoint](https://developer.adzuna.com/docs/search) returns
a page of results. This Austin sample shows one result with a shortened
description and redirect URL. Tracking and internal class fields are omitted.

```json
{
  "count": 2541,
  "mean": 156506.32,
  "results": [
    {
      "id": "5994772344",
      "title": "Architect Software Engineer",
      "company": {"display_name": "Housecall Pro"},
      "location": {
        "display_name": "Bee Cave, Travis County",
        "area": ["US", "Texas", "Travis County", "Bee Cave"]
      },
      "category": {"tag": "it-jobs", "label": "IT Jobs"},
      "description": "Help us build solutions that build better liv…",
      "created": "2026-12-08T11:16:01Z",
      "contract_time": "full_time",
      "salary_min": 178099.8,
      "salary_max": 178099.8,
      "salary_is_predicted": "1",
      "latitude": 30.320233,
      "longitude": -97.865683,
      "redirect_url": "https://www.adzuna.com/land/ad/5994772344"
    }
  ]
}
```

`scout/jobs.py` prefixes the ID with the country (`us/5994772344`),
flattens company and location to display names, maps redirect_url to url
and parses the prediction flag as a boolean. Salary fields can be absent.
Scout keeps title, creation time and the supplied snippet. It drops the page
aggregates, category, contract time, coordinates and location hierarchy.

## Skills

After screening, Scout checks configured public
employer boards for longer descriptions. No extra credentials are required.

| Provider | Configured employers | Location check |
| --- | --- | --- |
| SmartRecruiters | Eurofins, Smiths Group including Smiths Detection | City and country |
| [Greenhouse](https://docs.greenhouse.io/job-board.html) | Stripe, MiQ, Self Financial, Sustainment | Explicit Bangalore/Bengaluru and Austin location mappings, including city-only labels |
| [Lever](https://github.com/lever/postings-api) | Fam, Paytm | City and country code |

Scout caches board pages within a run. SmartRecruiters receives city and
country. Greenhouse and Lever receive board requests with public listing IDs
or pagination parameters. A match requires a unique normalized title in the
same mapped location and a long contiguous excerpt match. Unknown boards,
failed requests, ambiguous listings and incomplete pagination fall back to
Adzuna. SmartRecruiters and Lever have a five-page budget per lookup.
The original ad stays intact. Extra text and provider live in
`postings[].enrichment` and evidence records the provider API URL.
Distinct listings can share the same description. Coverage measures the
presence of detected skills, not the accuracy of each match or skill.

Scout checks the title and first 500 description characters. A second
pass considers up to 2,400 characters from longer listings, prioritizing
qualifications. When no work-context cues are present, only literal matches
from the local vocabulary can pass validation, so these ads skip the skills
model call. Groq receives contextual excerpts in batches of up to 12 ads
(300 characters each) or three longer ads (1,200 characters each).
Suggestions are checked against the original text and merged with local
matches. Context clipping can miss skills outside the selected spans.
Additional skills are merged
with successful baseline results. Supplemental failures preserve baseline
skills. See `analysis.skills.enriched_ids`, `enrichment_failed_ids` and
`with_skills` for coverage. Divide `with_skills` by all accepted ads to measure
the fraction with at least one detected skill.
Scout checks literal mentions, supplements named technologies with a local
vocabulary, normalizes aliases such as Postgres and PostgreSQL, and counts
each skill once per primary posting. The percentages in `analysis.skills` use
successfully analyzed ads, including those with no visible skills. Missing or
failed rows remain null, with their IDs reported separately. Each finding
links to the supporting ads. Short excerpts limit what can be inferred about
requirements, and employer context can still lead to false positives.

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

Tests simulate Groq, Adzuna and employer board HTTP responses and need no credentials.
Live searches send hiring inputs and job excerpts to Groq and search terms to Adzuna.

## Render demo

Create a Render Blueprint from this repository's `render.yaml`. Enter
`GROQ_API_KEY`, `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` in Render's secret fields.
The free web service uses one Python process. Render supplies the hostname
and port. Restarts, deploys and idle shutdowns clear paused searches.

To enable the GitHub Actions health check, set the repository Actions variable
`SCOUT_HOST` to the assigned hostname without a scheme or path, such as
`joveo-scout.onrender.com`. Remove the variable to stop the checks.
The workflow checks `/health` every ten minutes without calling external
providers. Scheduled jobs may be delayed, so cold starts are still possible.
Running continuously can consume 744 of the workspace's 750 free instance
hours in a 31-day month. Check the workspace's other services first.
