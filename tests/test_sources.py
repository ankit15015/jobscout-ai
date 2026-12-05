"""Parser tests for every job source, against small fake responses (no network)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx

from app.jobs import companies, sources

NOW = datetime.now(timezone.utc)
RECENT = (NOW - timedelta(days=2)).isoformat()
OLD = (NOW - timedelta(days=400)).isoformat()


def client_for(routes: dict):
    """httpx client whose responses come from {url-substring: body (dict/list/str/bytes)}."""
    def handler(request: httpx.Request) -> httpx.Response:
        for part, body in routes.items():
            if part in str(request.url):
                if isinstance(body, (dict, list)):
                    return httpx.Response(200, json=body)
                return httpx.Response(200, content=body.encode() if isinstance(body, str) else body)
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run(coro):
    return asyncio.run(coro)


async def _with(routes, fn, *args):
    async with client_for(routes) as c:
        return await fn(c, *args)


def test_greenhouse_board_and_detail():
    routes = {
        "/boards/acme/jobs/7": {"content": "&lt;p&gt;Build things. 3+ years Python.&lt;/p&gt;",
                                "departments": [{"name": "Eng"}],
                                "pay_input_ranges": [{"min_cents": 10000000, "max_cents": 15000000,
                                                      "currency_type": "USD", "title": "Annual base"}]},
        "/boards/acme/jobs": {"jobs": [
            {"id": 7, "title": "AI Engineer", "company_name": "Acme Corp", "location": {"name": "Remote - India"},
             "absolute_url": "https://boards.greenhouse.io/acme/jobs/7", "first_published": RECENT, "metadata": []},
            {"id": 8, "title": "Old role", "location": {"name": "X"}, "absolute_url": "u", "first_published": OLD}]},
    }

    async def go():
        async with client_for(routes) as c:
            jobs = await sources.greenhouse_board(c, "acme")
            await sources.greenhouse_detail(c, jobs[0])
            return jobs
    jobs = run(go())
    assert len(jobs) == 1, "jobs past the age limit are dropped"
    j = jobs[0]
    assert (j.title, j.company, j.workplace, j.employer_ats) == ("AI Engineer", "Acme Corp", "remote", True)
    assert "3+ years Python" in j.description and j.department == "Eng"
    assert (j.salary.min, j.salary.max, j.salary.currency, j.salary.period) == (100000, 150000, "USD", "year")


def test_lever_board_and_on_demand_description(monkeypatch):
    posting = {"id": "abc", "text": "Backend Engineer", "categories": {"location": "Pune, India", "commitment": "Full-time"},
               "workplaceType": "hybrid", "hostedUrl": "https://jobs.lever.co/acme/abc",
               "applyUrl": "https://jobs.lever.co/acme/abc/apply", "createdAt": int(NOW.timestamp() * 1000),
               "descriptionPlain": "Intro.", "lists": [{"text": "Requirements", "content": "<li>2+ years Go</li>"}],
               "salaryRange": {"min": 1500000, "max": 2500000, "currency": "INR", "interval": "per-year-salary"}}
    routes = {"api.lever.co/v0/postings/acme": [posting]}
    jobs = run(_with(routes, sources.lever_board, "acme"))
    j = jobs[0]
    assert j.description == "" and j.needs_detail and j.detail_ref == ("lv", "acme", "abc")
    assert j.workplace == "hybrid" and j.salary.currency == "INR" and j.salary.period == "year"
    monkeypatch.setattr(sources, "_client", lambda: client_for(routes))
    run(sources.fill_details([j]))
    assert "2+ years Go" in j.description and not j.needs_detail


def test_ashby_board_salary_and_unlisted():
    routes = {"api.ashbyhq.com/posting-api/job-board/acme": {"jobs": [
        {"id": "1", "title": "ML Engineer", "location": "Bengaluru", "workplaceType": "OnSite", "isListed": True,
         "jobUrl": "https://jobs.ashbyhq.com/acme/1", "publishedAt": RECENT, "descriptionPlain": "x",
         "compensation": {"compensationTiers": [{"title": "India", "components": [
             {"compensationType": "Salary", "minValue": 3000000, "maxValue": 4000000, "currencyCode": "INR",
              "interval": "1 YEAR", "summary": "₹30L – ₹40L"}]}]}},
        {"id": "2", "title": "Hidden", "isListed": False, "publishedAt": RECENT, "jobUrl": "u"}]}}
    jobs = run(_with(routes, sources.ashby_board, "acme"))
    assert [j.title for j in jobs] == ["ML Engineer"]
    assert jobs[0].salary.min == 3000000 and jobs[0].salary.period == "year"
    assert jobs[0].workplace == "onsite"


def test_workable_and_recruitee():
    wk = {"name": "Hugging Face", "jobs": [{"title": "OSS Engineer", "shortcode": "ABC", "telecommuting": True,
          "url": "https://apply.workable.com/j/ABC", "application_url": "https://apply.workable.com/j/ABC/apply",
          "published_on": RECENT[:10], "locations": [{"city": "Paris", "country": "France", "hidden": False}]}]}
    rc = {"offers": [{"id": 9, "title": "Product Owner", "company_name": "bunq", "location": "Amsterdam, Netherlands",
          "hybrid": True, "careers_url": "https://careers.bunq.com/o/po", "status": "published",
          "published_at": NOW.strftime("%Y-%m-%d %H:%M:%S UTC"), "salary": {"min": None, "max": None}}]}
    w = run(_with({"widget/accounts/hf": wk}, sources.workable_board, "hf"))[0]
    r = run(_with({"bunq.recruitee.com": rc}, sources.recruitee_board, "bunq"))[0]
    assert (w.company, w.workplace, w.location) == ("Hugging Face", "remote", "Remote (Paris, France)")
    assert (r.company, r.workplace, r.salary) == ("bunq", "hybrid", None)
    assert r.posted_at is not None


def test_smartrecruiters_search_cleans_location():
    body = {"content": [{"id": "55", "name": "Accountant", "releasedDate": RECENT, "refNumber": "R1",
            "company": {"identifier": "BoschGroup", "name": "Bosch Group"},
            "location": {"city": "bengaluru", "region": "", "country": "in", "remote": False},
            "typeOfEmployment": {"label": "Full-time"}}]}
    j = run(_with({"companies/BoschGroup/postings": body}, sources.smartrecruiters_search, "BoschGroup", "accountant"))[0]
    assert j.company == "Bosch Group" and j.location == "bengaluru, India"
    assert j.url == "https://jobs.smartrecruiters.com/BoschGroup/55" and j.needs_detail


def test_weworkremotely_rss():
    rss = f"""<rss><channel><item>
      <title>Snowflake: Senior Solution Engineer</title><region>Anywhere in the World</region>
      <type>Full-Time</type><category>Product</category><description><![CDATA[<p>Hi</p>]]></description>
      <pubDate>{NOW.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>
      <guid>https://weworkremotely.com/remote-jobs/snowflake-sse</guid></item></channel></rss>"""
    j = run(_with({"weworkremotely.com": rss}, lambda c: sources.weworkremotely_feed(c)))[0]
    assert (j.company, j.title, j.location, j.employer_ats) == ("Snowflake", "Senior Solution Engineer",
                                                               "Remote (worldwide)", False)


def test_oversize_feed_is_skipped(monkeypatch):
    monkeypatch.setattr(sources, "MAX_FEED_BYTES", 1000)
    big = json.dumps({"jobs": [{"id": i, "title": "x" * 50, "absolute_url": "u", "first_published": RECENT,
                                "location": {"name": "y"}} for i in range(100)]})
    jobs = run(_with({"/boards/huge/jobs": big}, sources.greenhouse_board, "huge"))
    assert jobs == [] and any("huge" in u for u in sources.oversize_feeds)


def test_fetch_all_reads_cached_boards_without_downloading(monkeypatch):
    sources._cache["gh:acme"] = (0.0, [])  # placeholder, replaced below
    from app.jobs.models import Job
    cached = Job(id="gh:acme:1", title="AI Engineer", company="Acme", location="Bengaluru", workplace="onsite",
                 url="https://x", apply_url="https://x", source="Greenhouse", employer_ats=True, posted_at=NOW,
                 date_basis="published")
    sources._cache["gh:acme"] = (0.0, [cached])
    calls = []
    monkeypatch.setattr(companies, "GREENHOUSE", ["acme"])
    for name in ("LEVER", "ASHBY", "WORKABLE", "RECRUITEE", "SMARTRECRUITERS"):
        monkeypatch.setattr(companies, name, [])

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(404)
    monkeypatch.setattr(sources, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    jobs, stats = run(sources.fetch_all(["AI Engineer"]))
    assert [j.id for j in jobs] == ["gh:acme:1"]
    assert not any("greenhouse" in u for u in calls), "boards are never fetched on the search path"
    assert stats["boards_loaded"] == 1 and stats["boards_total"] == 1


def test_display_name_and_unique_slugs():
    assert companies.display_name("brillio-2") == "Brillio"
    assert companies.display_name("Nagarro1") == "Nagarro"
    assert companies.display_name("x", "Bosch Group") == "Bosch Group"
    all_slugs = [s.lower() for lst in (companies.GREENHOUSE, companies.LEVER, companies.ASHBY, companies.WORKABLE,
                                       companies.RECRUITEE, companies.SMARTRECRUITERS) for s in lst]
    assert len(all_slugs) == len(set(all_slugs)) >= 2000
