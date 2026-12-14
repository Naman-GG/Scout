# Scout · Talent Market Agent

Scout turns a hiring request into a market brief for recruiters. It shows who’s hiring, what employers advertise for pay and which skills appear most often. Open any finding to see the job ads behind it.

[**Try Scout**](https://joveo-scout.onrender.com/) · [One-page write-up](Naman_Joveo_Writeup.pdf) · [Setup](#run-locally) · [Tests](#tests) · [Limitations](#known-limitations)

[![Scout’s LangGraph workflow. Ambiguous requests pause for clarification. The recruiter reviews the plan before Scout searches, filters, retries and analyses the postings.](docs/scout.svg)](docs/scout.svg)

[View full-size diagram](docs/scout.svg) · [Download editable Excalidraw source](docs/scout.excalidraw) · [Explore the LangGraph code](scout/graph.py)

## Try the two examples

Select either example at the top of the [dashboard](https://joveo-scout.onrender.com/). Both are saved runs and work without API keys.

| Hiring request | What to look for | Saved brief |
| --- | --- | --- |
| **Data Analyst, Bangalore** | Scout skips clarification. Of 44 matching ads, only five support the ₹14.5 lakh annual median. Select **Median salary** to inspect them. | [Markdown](samples/bangalore/brief.md) · [JSON](samples/bangalore/brief.json) |
| **Engineer, Texas** | Scout asks about discipline and location. The answer narrows the search to mid-level software engineers in Austin. Only one of 29 ads confirms every constraint. | [Markdown](samples/texas/brief.md) · [JSON](samples/texas/brief.json) |

### Create a live brief

1. Select **New brief** and enter a role, location and any constraints, such as `SDE3 in Hyderabad`.
2. Optionally choose a salary currency. **Local market** clears a saved choice. Answer any clarification questions together. Clear requests go straight to plan review.
3. **Approve and search**, **Edit plan** or **Cancel**. You can change the titles, lookback and target. Start a new brief to change the role or location.
4. Keep the tab open. Select a metric, employer or skill to inspect the supporting ads.
5. Open **Evidence** for confidence ratings and **Run notes** for assumptions, warnings and Groq token usage. Use **Export** to download JSON or Markdown.

## Run locally

- Install **Python 3.11–3.14** and **uv**.
- Run these commands from the repository root. The saved examples work immediately.

```sh
uv sync --locked
uv run python -m scout.web
```

- Open [localhost:8765](http://127.0.0.1:8765).
- For live searches, copy the [environment template](.env.example) with `cp -n .env.example .env`, fill in the values below and restart Scout.
- Keep credentials in the ignored `.env` file. Live searches send hiring inputs and job excerpts to Groq and search terms to Adzuna.

| Variable | Purpose |
| --- | --- |
| `GROQ_API_KEY` | Model access for intake, planning, tool calls, screening and skill extraction |
| `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` | Job search credentials |
| `SCOUT_MODEL` | Optional model override. Defaults to `openai/gpt-oss-120b` on Groq. |

### Command line

```sh
uv run python -m scout "Data Analyst, Bangalore"
uv run python -m scout "Engineer, Texas" --brief-out output/texas
```

- Answer clarification questions on one line. Enter `a` to approve, `e` to edit or `c` to cancel.
- Separate edited titles with `|`. Press Enter to keep a value. Use `--auto-approve` to skip plan review while retaining clarification.
- Add `--currency INR` to remember a currency locally or `--currency auto` to clear it.
- The CLI prints the full run as JSON, including the request, queries, matches, evidence, warnings, brief and `token_usage`.
- `--brief-out` writes just `brief.json` and `brief.md` to the chosen directory. Reusing a directory replaces its previous brief.

## How Scout works

1. **Intake** — [LangGraph](scout/graph.py) stores the original request, answers, plan, candidates, accepted postings and analysis in a typed state. **LangChain** requests structured model output.
2. **Clarification** — If the role or geography is unclear, `interrupt()` asks one to three questions. `InMemorySaver` checkpoints the run. `Command(resume=...)` on the same thread returns the answer to intake. Scout stops after two unresolved rounds.
3. **Plan review** — A separate interrupt lets the recruiter approve, edit or cancel before any jobs API call. Resuming keeps the existing draft. Intake and planning still use Groq if the recruiter cancels.
4. **Retrieval** — The model calls the [Adzuna LangChain tool](scout/jobs.py). Scout also checks [direct employer boards](scout/discovery.py) on the first round. [RapidFuzz](scout/dedup.py) helps identify reposts.
5. **Screening** — Python removes explicit conflicts. Groq checks the remaining ads in batches. If the sample falls short, Scout can try up to two unused titles while keeping location and dates fixed.
6. **Analysis** — Scout [matches longer descriptions](scout/enrichment.py), indexes the evidence and calculates demand, compensation and skill frequencies. [Pydantic](scout/analysis.py) checks that each finding cites accepted postings.
7. **Brief** — [One structured model](scout/brief.py) supplies both exports, including a summary, confidence-rated findings, recommended title, pay band, top skills, hiring outlook and run notes.

### Parallel analysis, recovery and memory

- **Parallel batches** — LangGraph `Send` distributes up to 48 accepted ads per skill worker, with two workers per run. The [merge step](scout/skills.py) checks every posting ID, restores evidence order and computes percentages across all successful extractions. Demand and salary statistics use the full sample so batch size cannot distort medians or employer rankings.
- **[Output recovery](scout/recovery.py)** — If a model response fails parsing, schema validation or index checks, Scout requests a correction up to twice. This repeats only the model call. Exhausted skill batches get coverage warnings. An unrecoverable request, plan, tool call or screening response stops the run.
- **[Preference memory](scout/preferences.py)** — A LangGraph SQLite Store saves one salary currency per random browser profile and a separate CLI default in `~/.scout/preferences.sqlite`. Set `SCOUT_DATA_DIR` to change the directory. An explicit currency in a request overrides the default for that run. Choosing another currency excludes incompatible pay records. Scout does no FX conversion.
- **Browser storage** — The browser keeps the profile ID and chosen currency in local storage so a new search can restore them after Render loses its local disk. Shared browser profiles share this setting. Search history and paused runs stay out of the preference store.

## How to read the results

- **Relevance** — Confirmed ads satisfy the request. Probable ads match the work and geography but lack evidence for a constraint such as seniority. Both count toward the target. Rejected ads are excluded.
- **[Demand](scout/demand.py)** — Each unique posting counts once. Scout ranks up to five employers and reports overlapping 7-, 14- and 30-day counts.
- **[Compensation](scout/compensation.py)** — Scout reports pay disclosure across accepted ads. It calculates the median and middle 50% using only comparable annual pay in one currency.
- **[Skills](scout/skills.py)** — Python checks literal mentions and normalises aliases such as Postgres and PostgreSQL. Groq interprets selected excerpts. Each skill counts once per posting.
- **Confidence** — Each insight includes its supporting count and links. A large overall sample can still give weak evidence for a particular salary or skill.
- **Hiring outlook** — The rating reflects recent advertising competition. Candidate supply and time to hire are outside the data.

<details>
<summary><strong>Search limits, seniority and deduplication</strong></summary>

- The default plan targets 30 relevant ads over 30 days. Review accepts 1–3 distinct titles, 1–90 days and a target of 1–300 postings.
- Each Adzuna call requests the remaining target plus 15 ads, capped at 100. Direct results are separate. A batch can exceed the target.
- Mid-level searches try the explicit level first. [Seniority rules](scout/seniority.py) map SDE3, SDE-III and Software Engineer 3 to Software Engineer III. A broader query retains the grade constraint. A generic senior title alone cannot confirm level III.
- Scout groups repeated IDs and compares normalised titles, locations, employers and descriptions. Conflicting requisition IDs or disclosed pay block a fuzzy merge.
- Same-employer fuzzy matches require at least 160 normalised characters and 94% similarity. An employer name differing by an AI suffix requires 85% similarity and a shared 250-character passage.
- Cross-publisher matches require identical long text naming an employer at the start. A matching title, employer, city and at least 50 matching opening words can connect a truncated ad to a direct listing.
- The full listing takes precedence. Other source IDs and URLs remain in `duplicates`. Join `analysis.evidence` to `postings` by primary ID to inspect original text and pay.
- Groq screens up to 45 new ads per batch using titles, locations and up to 140 description characters. A failed expansion preserves the earlier sample with a warning. HTTP retries are separate from search expansions.

</details>

<details>
<summary><strong>Job sources and description coverage</strong></summary>

| Source | Use | Coverage |
| --- | --- | --- |
| [Adzuna](https://developer.adzuna.com/docs/search) | Primary search | Role, geography and posting age |
| [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) | Direct search | Base Power Company and Etude in the US, Headout in India |
| Workable | Direct search | Shift Robotics in the US, Euromonitor in India and the UK, Suade and Starling in the UK |
| SmartRecruiters | Longer descriptions | Eurofins and Smiths Group, including Smiths Detection |
| [Greenhouse](https://docs.greenhouse.io/job-board.html) | Longer descriptions | Stripe, MiQ, Self Financial and Sustainment |
| [Lever](https://github.com/lever/postings-api) | Longer descriptions | Fam and Paytm |

- Direct searches require a matching title, primary city, country and publication window. Ashby uses the latest publication time. Workable date-only values use midnight UTC.
- Direct jobs carry a provider and a country/provider/board/job ID. Unavailable boards appear in `board_failures`. Scout retains direct candidates if Adzuna fails.
- Enrichment requires a unique matching title, mapped location and long matching passage. Scout caches board pages within a run. SmartRecruiters and Lever have a five-page lookup limit.
- If a match is uncertain or a lookup fails, Scout keeps the original ad. Verified extra text is stored in `postings[].enrichment` with the source URL in evidence.
- Python checks the title and first 500 description characters. A second pass considers up to 2,400 characters from longer ads, prioritising qualifications.
- Ads without work-context cues use local matching alone for skills. Groq receives up to 12 excerpts of 300 characters or three longer excerpts of 1,200 characters per batch. Scout checks suggestions against the original text.
- An empty skill list means no skills were detected. A failed primary extraction stays null. Supplemental failures preserve primary results. Skill percentages use successfully analysed ads as the denominator.

</details>

<details>
<summary><strong>Pay, confidence and hiring outlook rules</strong></summary>

- **Recency** — UTC windows end at `as_of` and include both endpoints. Missing and future dates stay outside the windows. Missing employer names still count toward total volume.
- **Pay sources** — Explicit currency and period in the description take priority. Otherwise, Scout assumes non-predicted Adzuna ranges represent annual local pay. It excludes estimates, incomplete ranges and incompatible currencies. It performs no currency conversion.
- **Annualisation** — Hourly, weekly and monthly rates use 2,080 hours, 52 weeks and 12 months per year. Structured lower bounds below 1,000 in USD, GBP, EUR, CAD, AUD or INR without an explicit period are ambiguous.
- **Distribution** — Each comparable ad contributes one range midpoint. Quartiles use inclusive linear interpolation. One observation yields only a median. No comparable observations yield null values.
- **Confidence** — Fewer than 15 supporting ads or a majority of probable matches gives Low confidence. High requires at least 50 supporting ads and a fully confirmed sample. Other cases are generally Medium. Missing evidence or extraction failures can lower confidence.
- **Outlook** — Scout needs a lookback of at least seven days and at least 15 confirmed ads with usable dates and employer names covering 80% of the sample. Otherwise, it reports Competitive as a provisional assumption.
- **Hard to fill** requires at least 25 confirmed ads from at least 10 employers in seven days. **Favourable** requires at most three ads from at most two employers. Other cases are **Competitive**.

</details>

<details>
<summary><strong>Example Adzuna response and field mapping</strong></summary>

- This Austin example shows one result with shortened text and URL. Tracking and internal fields are omitted.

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

- [Posting normalisation](scout/jobs.py) prefixes the ID with the country, flattens company and location names, maps `redirect_url` to `url` and parses the pay prediction flag.
- Scout keeps the title, creation time, description and available salary bounds. It drops page aggregates, category, contract time, coordinates and the location hierarchy.

</details>

## Rate limits and token usage

- **Dashboard header** — Shows the last shared Groq quota reading. It starts empty and turns grey when stale. A 429 response can trigger a retry countdown. Checking the bar only queries Scout.
- **Pacing** — After Groq reports its token limit, Scout reserves an estimated prompt and completion budget before each call. A large search may pause between batches. This estimate cannot guarantee that every call will fit.
- **Run notes** — [Per-node usage](scout/usage.py) includes input and output tokens across resumptions. Calls count HTTP responses, including SDK retries. Network failures without responses are excluded. Only provider-reported tokens count.
- **CLI** — Usage also goes to standard error on interruption. Saved examples and exported briefs omit these diagnostics.
- **Web limits** — Visitors share five new searches per rolling minute and 30 per rolling hour. Clarifications, approvals and saved examples use no additional start slots. A single search can make multiple Groq calls.

## Tests

```sh
uv run pytest -q
```

- The [test suite](tests/) simulates Groq, Adzuna and employer board responses. No API credentials are required.
- [Additional tests](tests/test_extensions.py) exercise parallel workers on 205 postings, malformed responses, quota pacing, preference isolation and SQLite restarts.
- Tests cover pause and resume, plan edits, search expansion, seniority, duplicate detection, evidence checks, pay calculations, skill extraction and token tracking.

## Known limitations

- **Sample bias** — Direct boards cover a small set of employers. Agencies can post on behalf of clients. Remote and secondary locations can be missed.
- **Incomplete descriptions** — Short excerpts can hide requirements, pay or seniority. A detected technology may describe the employer’s product rather than a hiring requirement.
- **Reposts** — Similar wording can merge separate vacancies. Rewritten ads can still count twice.
- **Shared quota** — The test organisation allowed 8,000 Groq tokens per minute. Several batches or concurrent searches can trigger throttling. Saved examples remain available.
- **In-memory sessions** — Stopping the CLI or restarting the server discards paused searches. Redeploys and idle shutdowns also reset the server’s counters.

## Deploy on Render

1. Create a Blueprint from [render.yaml](render.yaml). The free service runs a single Python process. Render supplies the hostname and port.
2. Set `GROQ_API_KEY`, `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` in Render’s secret fields.
3. Check [the health endpoint](https://joveo-scout.onrender.com/health) on the demo or open `/health` on your own instance.
4. Optionally set the GitHub Actions variable `SCOUT_HOST` to the hostname alone. The [health check](.github/workflows/health.yml) runs every ten minutes without calling job or model providers. Remove the variable to stop it.

Scheduled checks can be delayed. Continuous operation can use 744 of a workspace’s 750 free instance hours in a 31-day month.
