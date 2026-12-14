# How I built Scout

I built Scout to turn a hiring request like “Data Analyst, Bangalore” into a short market brief. I wanted a recruiter to see who’s hiring, what employers are offering and which skills come up most often, then trace each finding back to the job ads behind it.

## How the agent works

- **LangGraph** controls the workflow. I used conditional edges to route unclear requests to a human-in-the-loop clarification step. If too few ads match, Scout can broaden the search up to twice. The graph tracks previous queries and screened ads so Scout can pick up where it left off.

- **LangChain** connects the model to **Adzuna** through a search tool. On a retry, the model can choose an unused job title from the plan. Scout validates the tool call and keeps the location and date range fixed.

- **GPT-OSS 120B** on **Groq** handles variations in job titles and descriptions. It interprets the request, suggests search terms, screens ads for relevance and extracts skills in batches.

- **RapidFuzz** helps prevent reposts from inflating demand. Scout compares descriptions for similar ads and checks employer, location and requisition IDs before merging them.

- **Python** rules filter out obvious title conflicts before the model screens the remaining ads. I also used Python to calculate posting counts, salary percentiles and skill frequencies. **Pydantic** checks that findings cite accepted postings and gives the **JSON** and **Markdown** briefs a common structure.

## Where the user steps in

“Data Analyst, Bangalore” went straight through. “Engineer, Texas” left two things open, so Scout asked which engineering discipline and which part of Texas. **LangGraph**’s `interrupt()` paused the run before any search. I answered “Mid-level software engineer in Austin, Texas, USA. Any work mode.”

The CLI passed my answer back with `Command(resume=...)` and the same thread ID. **LangGraph** restored the in-memory checkpoint, the clarification node saved the exchange, and intake used it to resolve the request. Closing the CLI loses that checkpoint.

## What went wrong

All 62 descriptions **Adzuna** returned in my initial test were 500 characters long. These snippets often cut off before the qualifications. I matched ads to longer descriptions on **SmartRecruiters**, **Greenhouse** and **Lever**. That raised the number of ads with at least one detected skill from 13 to 18 in the same sample. I prioritised qualifications to stay within **Groq**’s token limits.

I added **Ashby** and **Workable** to find more jobs directly. In Austin, all 17 ads found this way came from one employer. Only one of the 29 accepted ads confirmed every constraint, so Scout flagged the other 28 as probable. In Bangalore, only five of 44 ads supported the ₹14.5 lakh annual median. Those counts matter as much as the headline figures.

## What I’d improve next

I’d hand-label a small set of ads to measure missed matches and incorrect merges. Then I’d show confirmed-only results alongside the full sample so a recruiter could see how much the uncertain matches change the recommendations. I’d also compare the hiring outlook with actual time-to-fill data, since job ads tell me about demand and very little about candidate supply.
