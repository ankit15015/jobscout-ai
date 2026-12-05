# JobScout AI — AI Job Search Agent

A website where anyone answers a few questions, uploads a resume, and gets **real, live job
openings** matched to them, with fit scores, salary checks and direct apply links.

1. **Live jobs** from 3,213 company career pages (Greenhouse, Lever, Ashby, SmartRecruiters, Workable,
   Recruitee) plus 8 job boards (Himalayas, Remotive, Remote OK, Jobicy, We Work Remotely, Working
   Nomads, Hasjob, Landing.jobs), and Adzuna when a key is set. Each job shows:
   - fit score (0–100) and an honest reason, matching and missing skills
   - location and whether the candidate can apply from where they live
   - posting date (original, not "refreshed"), experience asked, requisition ID
   - salary in the original currency, converted to the candidate's currency at today's rate,
     checked against their minimum
   - **Apply** link straight to the employer's application page
   Jobs are grouped as **Fresh (24h)**, **Recent (7 days)**, **Strong matches (older, still open)**
   and a **Salary verification watchlist** (relevant, but pay not published).
2. **Candidate profile** read from the resume by AI: skills, tools, experience, seniority.
3. **Roles to target**, each rated strong / good / stretch with a reason.
4. **One-click search links** for LinkedIn, Indeed, Naukri and company ATS pages.
5. **Strengths, gaps, resume tips**, and a personal "Job Search Agent" master prompt.

Resumes are processed in memory and never stored.

## Run locally

1. Get a free Gemini key: go to https://aistudio.google.com, sign in with a Google account,
   click **Get API key**, then **Create API key**, and copy it.
2. Install and configure:

```powershell
cd job-search-agent
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env        # then paste your key after GEMINI_API_KEY= in .env
.\.venv\Scripts\uvicorn app.main:app --app-dir backend --reload
```

3. Open http://localhost:8000. To check the AI is configured: http://localhost:8000/api/health

### Choosing the AI provider

Set `AI_PROVIDER` in `.env`:

| Value | Cost | Notes |
|---|---|---|
| `gemini` (default) | Free tier | Good for testing. On the free tier Google may use and human-review inputs, so don't use it for real users' resumes. |
| `claude` | Paid | Recommended for public launch. Set `ANTHROPIC_API_KEY`. |

## How the live search works

```
3,213 employer boards + 8 job boards   (fetched concurrently, cached 30 min, refreshed in background)
        │  ~100,000 live jobs (postings past the age limit dropped)
        ▼
Pre-filter (no AI, instant)             title matches target roles · not too senior · no internships
        │                               for experienced people · location/remote eligibility · work mode
        ▼  top 30, home-country first
Full descriptions fetched
        ▼
AI review (parallel batches of 7)       fit score · reason · skills · experience asked · eligibility ·
        │                               salary stated in the text (never estimated)
        ▼
Salary check                            converted with live FX (open.er-api.com) vs the user's minimum
        ▼
Buckets: Fresh 24h · Recent 7d · Strong matches · Salary watchlist
```

**Add more companies:** edit `backend/app/jobs/companies.py` and add the company's slug from its
careers URL (`boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>`,
`jobs.smartrecruiters.com/<slug>`, `apply.workable.com/<slug>`, `<slug>.recruitee.com`).

**Portal coverage (Naukri / Indeed / LinkedIn-style listings):** get a free key at
https://developer.adzuna.com and set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` in `.env`. Those portals
have no public feed and forbid automated reading, so they are never read directly.

## Project layout

```
backend/app/
  main.py          FastAPI app: site, POST /api/analyze, POST /api/jobs, rate limiting, board refresher
  models.py        Request/response shapes
  resume.py        Validates PDF/DOCX/TXT uploads
  profiler.py      Resume -> CandidateProfile (AI)
  llm.py           Picks the AI provider (AI_PROVIDER); llm_gemini.py / llm_claude.py implement it
  search_links.py  Platform search URLs per role x location
  agent_prompt.py  Fills the master prompt for the candidate
  jobs/
    companies.py   Employer boards scanned (3,213, each verified live)
    sources.py     Fetch + normalize jobs from every source (cached)
    matcher.py     Fast pre-filter: role, seniority, location, work mode, age
    ranker.py      AI review of shortlisted jobs
    fx.py          Live exchange rates and annualising pay
    search.py      The pipeline and result buckets
frontend/          index.html, styles.css, app.js (wizard), jobs.js (live job results)
```

## Roadmap

- [x] Live job search with verification, salary and freshness filters
- [ ] More Indian sources: more company boards, Workday/SmartRecruiters boards, a licensed jobs API
      (e.g. Adzuna) for Naukri/LinkedIn-style coverage
- [ ] Countries other than India for "home country" matching
- [ ] User accounts, saved searches, daily email alerts for new matches. **Testing shortcut today:**
      the AI-built profile + preferences are saved in the browser's localStorage (`jobscout.session.v1`,
      see "Saved session" in `frontend/app.js`), so returning visitors skip straight to live jobs.
      Replace this with server-side accounts before public launch.
- [ ] Redis cache + rate limiting and a job queue for scale, Docker deployment
