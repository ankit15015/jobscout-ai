# Company board tools

Build and refresh `backend/app/jobs/companies.py`, the list of company career boards the app scans.
Every board in that file answered with open jobs on a live request when it was added.

Run from the project root with the project's Python:

```powershell
.\.venv\Scripts\python tools\boards\discover.py        # 1. collect candidate slugs  -> candidates.json
.\.venv\Scripts\python tools\boards\verify.py          # 2. test each one live       -> boards2.json (10-30 min)
.\.venv\Scripts\python tools\boards\gen_companies.py backend\app\jobs\companies.py   # 3. rewrite the list
.\.venv\Scripts\python tools\boards\smoke.py backend   # 4. live fetch of every source + pre-filter check
```

| File | What it is |
|---|---|
| `discover.py` | Reads careers links that companies posted in Hacker News "Who is hiring" threads, and company names from the public Y Combinator list |
| `verify.py` | One request per candidate per career system, polite rate, stops asking a host that keeps answering 429 |
| `gen_companies.py` | Merges verified boards into `companies.py`; keeps existing entries, one career system per company, drops known wrong matches (`DROP`) |
| `smoke.py` | Fetches all sources, prints job counts per source, timing, memory, and a pre-filter run for three test profiles |
| `candidates.json` | Candidates collected 2026-12-05 (about 3,000 posted links, 4,400 YC names) |
| `boards.json`, `boards_slow.json` | First verification passes (hand-written name list) |
| `boards2.json` | Result of `verify.py` |

Rules these tools follow, and any new source must follow too:

- Only public, documented feeds. No logins, no private endpoints.
- Identify honestly with the app's own user agent. If a site refuses (403, 429, bot check), stop.
  Do not disguise the app as a browser. Workday and The Muse refused; Workable blocks bulk checks.
- Check a site's terms before adding it. Arbeitnow asks permission for commercial use, so it is not used.
