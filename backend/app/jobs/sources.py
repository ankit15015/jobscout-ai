"""Fetch live jobs from employer career systems and job boards, normalized to Job.

All sources are public, documented JSON feeds (no scraping, no login). Parsed jobs are cached
in memory so many users searching at once share a single fetch per board. Descriptions are
kept compressed and only unpacked for the few jobs that reach the AI review (saves memory).

Two kinds of source:
  board  - one request returns every open job at one employer (Greenhouse, Lever, Ashby,
           Workable, Recruitee). Refreshed in the background.
  search - a keyword search per target role (SmartRecruiters employers, which can have
           thousands of jobs each, and the job boards Himalayas, Remotive, Jobicy).
"""
import asyncio
import gc
import html
import json
import os
import re
import time
import zlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, quote_plus

import httpx

from . import companies
from .models import MAX_AGE_DAYS, Job, Salary

UA = {"User-Agent": "Mozilla/5.0 (compatible; JobScoutAI/0.3; job search assistant)"}
# Greenhouse, Workable and Recruitee lists are small (Greenhouse: ~58 MB for 1,100 boards).
# Lever and Ashby send every job's full description (~710 MB for 1,600 boards), so they are
# refreshed less often. "Posted in the last 24 h" still works with a 3 h delay at most.
BOARD_TTL = 30 * 60
HEAVY_BOARD_TTL = 3 * 60 * 60
SEARCH_TTL = 2 * 60 * 60   # keyword searches: be gentle
# One feed is decoded in full in memory (~5-10x its size). A 35 MB recruitment-agency feed alone
# pushed the refresh peak past 300 MB, so feeds above this size are skipped and counted.
MAX_FEED_BYTES = 16 * 1024 * 1024

_cache: dict[str, tuple[float, list[Job]]] = {}
_locks: dict[str, asyncio.Lock] = {}
oversize_feeds: set[str] = set()


async def _fetch_json(client: httpx.AsyncClient, url: str, timeout: float = 25) -> object | None:
    global _bytes_since_gc
    try:
        async with client.stream("GET", url, timeout=timeout) as r:
            if r.status_code != 200:
                return None
            chunks, size = [], 0
            async for chunk in r.aiter_bytes():
                size += len(chunk)
                if size > MAX_FEED_BYTES:
                    oversize_feeds.add(url.split("?")[0])
                    return None
                chunks.append(chunk)
        body = b"".join(chunks)
        del chunks
        _bytes_since_gc += size
        return json.loads(body)
    except (httpx.HTTPError, ValueError):
        return None


async def _cached(key: str, ttl: int, build) -> list[Job]:
    """Parsed jobs for one board/search with a TTL; concurrent callers share one fetch.

    `build` returns a list of jobs, or None when the fetch failed (then stale data is served).
    """
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        jobs = await build()
        if jobs is None:
            return hit[1] if hit else []
        jobs = [j for j in jobs if not _too_old(j)]  # never shown, so don't keep them in memory
        _cache[key] = (time.time(), jobs)
        _collect_if_needed()
        return jobs


_bytes_since_gc = 0


def _collect_if_needed() -> None:
    """Free dead response buffers and decoded JSON promptly instead of letting them pile up."""
    global _bytes_since_gc
    if _bytes_since_gc > 40 * 1024 * 1024:
        _bytes_since_gc = 0
        gc.collect()


def _too_old(job: Job) -> bool:
    if not job.posted_at:
        return False
    return (datetime.now(timezone.utc) - job.posted_at).days > MAX_AGE_DAYS[job.employer_ats]


# ---------- helpers ----------
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")


def clean_html(raw: str | None, limit: int = 12000) -> str:
    if not raw:
        return ""
    text = html.unescape(html.unescape(raw))  # Greenhouse double-escapes
    text = re.sub(r"<\s*(br|/p|/li|/h\d|/div)\s*/?>", "\n", text, flags=re.I)
    text = _TAG.sub(" ", text)
    text = _WS.sub(" ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:limit]


def _pack(*raw: str | None) -> bytes:
    """Compress raw description text/HTML; unpacked by fill_details() for shortlisted jobs only."""
    text = "\n".join(r for r in raw if r)
    return zlib.compress(text[:40000].encode("utf-8", "replace"), 3) if text else b""


def _iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _epoch(value, ms: bool = False) -> datetime | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(v / 1000 if ms else v, tz=timezone.utc)


def _workplace(*hints: str | None) -> str:
    text = " ".join(h for h in hints if h).lower()
    if "hybrid" in text:
        return "hybrid"
    if "remote" in text:
        return "remote"
    if "on-site" in text or "onsite" in text or "in office" in text or "in-office" in text:
        return "onsite"
    return "unknown"


_PERIOD = {"1 YEAR": "year", "1 MONTH": "month", "1 HOUR": "hour", "1 WEEK": "week", "1 DAY": "day",
           "per-year-salary": "year", "per-month-salary": "month", "per-hour-wage": "hour",
           "per-week-salary": "week", "per-day-wage": "day", "annual": "year", "monthly": "month",
           "hourly": "hour", "yearly": "year", "year": "year", "month": "month", "hour": "hour",
           "week": "week", "day": "day"}

# SmartRecruiters gives ISO country codes; the location matcher works on names.
_COUNTRY = {"in": "India", "us": "United States", "gb": "United Kingdom", "de": "Germany", "fr": "France",
            "ca": "Canada", "sg": "Singapore", "ae": "UAE", "au": "Australia", "nl": "Netherlands",
            "ie": "Ireland", "es": "Spain", "it": "Italy", "pl": "Poland", "ch": "Switzerland",
            "se": "Sweden", "pt": "Portugal", "br": "Brazil", "mx": "Mexico", "jp": "Japan",
            "cn": "China", "ph": "Philippines", "my": "Malaysia", "id": "Indonesia", "vn": "Vietnam",
            "za": "South Africa", "sa": "Saudi Arabia", "qa": "Qatar", "be": "Belgium", "at": "Austria",
            "dk": "Denmark", "no": "Norway", "fi": "Finland", "cz": "Czechia", "ro": "Romania",
            "hu": "Hungary", "tr": "Turkey", "il": "Israel", "kr": "South Korea", "nz": "New Zealand"}


# ---------- employer career systems: whole-board feeds ----------
async def greenhouse_board(client, slug: str) -> list[Job]:
    return await _cached(f"gh:{slug}", BOARD_TTL, lambda: _greenhouse(client, slug))


async def _greenhouse(client, slug: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name") or ""
        loc_type = next((m.get("value") for m in j.get("metadata") or []
                         if (m.get("name") or "").lower() in ("location type", "workplace type", "remote")), None)
        first = _iso(j.get("first_published"))
        jobs.append(Job(
            id=f"gh:{slug}:{j['id']}", title=j.get("title", "").strip(),
            company=companies.display_name(slug, j.get("company_name")), location=loc,
            workplace=_workplace(str(loc_type or ""), loc), url=j.get("absolute_url", ""),
            apply_url=j.get("absolute_url", ""), source="Greenhouse", employer_ats=True,
            posted_at=first or _iso(j.get("updated_at")),
            date_basis="first published" if first else "last updated",
            requisition_id=j.get("requisition_id") or "", needs_detail=True, detail_ref=("gh", slug, j["id"]),
        ))
    return jobs


async def greenhouse_detail(client, job: Job) -> None:
    """Fill description + pay range for a Greenhouse job (list endpoint omits them)."""
    _, slug, jid = job.detail_ref
    d = await _fetch_json(client, f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{jid}"
                                  "?pay_transparency=true")
    if not isinstance(d, dict):
        return
    job.description = clean_html(d.get("content"))
    job.department = ", ".join(x.get("name", "") for x in d.get("departments") or [])
    for p in d.get("pay_input_ranges") or []:
        lo, hi = p.get("min_cents"), p.get("max_cents")
        if lo or hi:
            title = (p.get("title") or "").lower()
            period = "hour" if "hour" in title else "month" if "month" in title else "year"
            job.salary = Salary(min=lo / 100 if lo else None, max=hi / 100 if hi else None,
                                currency=p.get("currency_type"), period=period,
                                text=clean_html(p.get("title"), 80) or "Pay range", basis="employer listing")
            break
    job.needs_detail = False


async def lever_board(client, slug: str) -> list[Job]:
    return await _cached(f"lv:{slug}", HEAVY_BOARD_TTL, lambda: _lever(client, slug))


async def _lever(client, slug: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=30)
    if not isinstance(data, list):
        return None
    jobs = []
    for j in data:
        cat = j.get("categories") or {}
        sal = None
        sr = j.get("salaryRange") or {}
        if sr.get("min") or sr.get("max"):
            sal = Salary(min=sr.get("min") or None, max=sr.get("max") or None, currency=sr.get("currency"),
                         period=_PERIOD.get(sr.get("interval", ""), "unknown"),
                         text=j.get("salaryDescriptionPlain") or "", basis="employer listing")
        jobs.append(Job(
            id=f"lv:{slug}:{j['id']}", title=(j.get("text") or "").strip(),
            company=companies.display_name(slug), location=cat.get("location") or "",
            workplace=_workplace(j.get("workplaceType"), cat.get("location")),
            url=j.get("hostedUrl", ""), apply_url=j.get("applyUrl") or j.get("hostedUrl", ""),
            source="Lever", employer_ats=True, posted_at=_epoch(j.get("createdAt"), ms=True),
            date_basis="created", employment_type=cat.get("commitment") or "",
            department=cat.get("team") or "", salary=sal,
            needs_detail=True, detail_ref=("lv", slug, str(j["id"])),
        ))
    return jobs


def _lever_desc(j: dict) -> str:
    # On Lever the requirements live in "lists", not in the description.
    parts = [j.get("descriptionPlain") or j.get("description") or ""]
    parts += [f"{x.get('text') or ''}\n{x.get('content') or ''}" for x in j.get("lists") or []]
    parts.append(j.get("additionalPlain") or "")
    return "\n".join(p for p in parts if p)


def _ashby_salary(j: dict) -> Salary | None:
    comp = j.get("compensation") or {}
    tiers = comp.get("compensationTiers") or []
    loc = (j.get("location") or "").lower()
    # Prefer the tier whose title mentions this job's location, else the first tier with a salary.
    tiers = sorted(tiers, key=lambda t: 0 if (t.get("title") or "").lower() in loc or
                   any(w in loc for w in (t.get("title") or "").lower().split()) else 1)
    for t in tiers:
        for c in t.get("components") or []:
            if c.get("compensationType") == "Salary" and (c.get("minValue") or c.get("maxValue")):
                return Salary(min=c.get("minValue"), max=c.get("maxValue"), currency=c.get("currencyCode"),
                              period=_PERIOD.get(c.get("interval", ""), "unknown"),
                              text=f"{t.get('title') or ''}: {c.get('summary') or ''}".strip(": "),
                              basis="employer listing")
    return None


async def ashby_board(client, slug: str) -> list[Job]:
    return await _cached(f"ab:{slug}", HEAVY_BOARD_TTL, lambda: _ashby(client, slug))


async def _ashby(client, slug: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
                                     "?includeCompensation=true")
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        wp = (j.get("workplaceType") or "").lower()
        jobs.append(Job(
            id=f"ab:{slug}:{j['id']}", title=(j.get("title") or "").strip(),
            company=companies.display_name(slug), location=" | ".join(l for l in locs if l),
            workplace=_workplace(wp, "remote" if j.get("isRemote") and not wp else ""),
            url=j.get("jobUrl", ""), apply_url=j.get("applyUrl") or j.get("jobUrl", ""),
            source="Ashby", employer_ats=True, posted_at=_iso(j.get("publishedAt")),
            date_basis="published", employment_type=j.get("employmentType") or "",
            department=j.get("department") or "", salary=_ashby_salary(j),
            needs_detail=True, detail_ref=("ab", slug, str(j["id"])),
        ))
    return jobs


async def workable_board(client, slug: str) -> list[Job]:
    return await _cached(f"wk:{slug}", BOARD_TTL, lambda: _workable(client, slug))


async def _workable(client, slug: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true",
                             timeout=30)
    if not isinstance(data, dict):
        return None
    company = companies.display_name(slug, data.get("name"))
    jobs = []
    for j in data.get("jobs", []):
        places = [", ".join(x for x in (l.get("city"), l.get("region"), l.get("country")) if x)
                  for l in j.get("locations") or [] if not l.get("hidden")]
        if not places:
            places = [", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)]
        remote = bool(j.get("telecommuting"))
        loc = " | ".join(p for p in dict.fromkeys(places) if p)
        jobs.append(Job(
            id=f"wk:{slug}:{j.get('shortcode')}", title=(j.get("title") or "").strip(), company=company,
            location=(f"Remote ({loc})" if loc else "Remote") if remote else loc,
            workplace="remote" if remote else _workplace(loc), url=j.get("url") or j.get("shortlink", ""),
            apply_url=j.get("application_url") or j.get("url", ""), source="Workable", employer_ats=True,
            posted_at=_iso(j.get("published_on") or j.get("created_at")), date_basis="published",
            employment_type=j.get("employment_type") or "", department=j.get("department") or "",
            requisition_id=j.get("code") or "", needs_detail=True,
            detail_ref=("wk", slug, str(j.get("shortcode"))),
        ))
    return jobs


def _recruitee_date(value: str | None) -> datetime | None:
    try:
        return datetime.strptime(value or "", "%Y-%m-%d %H:%M:%S %Z").replace(tzinfo=timezone.utc)
    except ValueError:
        return _iso(value)


async def recruitee_board(client, slug: str) -> list[Job]:
    return await _cached(f"rc:{slug}", BOARD_TTL, lambda: _recruitee(client, slug))


async def _recruitee(client, slug: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://{slug}.recruitee.com/api/offers/", timeout=30)
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("offers", []):
        if (j.get("status") or "published") != "published":
            continue
        sal = None
        s = j.get("salary") or {}
        if s.get("min") or s.get("max"):
            sal = Salary(min=float(s["min"]) if s.get("min") else None, max=float(s["max"]) if s.get("max") else None,
                         currency=s.get("currency"), period=_PERIOD.get(s.get("period") or "", "unknown"),
                         text="", basis="employer listing")
        wp = "hybrid" if j.get("hybrid") else "remote" if j.get("remote") else "onsite" if j.get("on_site") else "unknown"
        jobs.append(Job(
            id=f"rc:{slug}:{j.get('id')}", title=(j.get("title") or "").strip(),
            company=companies.display_name(slug, j.get("company_name")), location=j.get("location") or "",
            workplace=wp, url=j.get("careers_url", ""), apply_url=j.get("careers_apply_url") or j.get("careers_url", ""),
            source="Recruitee", employer_ats=True, posted_at=_recruitee_date(j.get("published_at")),
            date_basis="published", employment_type=(j.get("employment_type_code") or "").replace("_", " "),
            department=j.get("department") or "", salary=sal,
            needs_detail=True, detail_ref=("rc", slug, str(j.get("id"))),
        ))
    return jobs


# ---------- employer career systems: keyword search ----------
async def smartrecruiters_search(client, company_id: str, query: str) -> list[Job]:
    return await _cached(f"sr:{company_id}:{query.lower()}", SEARCH_TTL,
                         lambda: _smartrecruiters(client, company_id, query))


async def _smartrecruiters(client, company_id: str, query: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://api.smartrecruiters.com/v1/companies/{quote(company_id)}/postings"
                                     f"?q={quote_plus(query)}&limit=100")
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("content", []):
        loc = j.get("location") or {}
        country = _COUNTRY.get((loc.get("country") or "").lower(), (loc.get("country") or "").upper())
        place = loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("region"), country) if x)
        if country and country.lower() not in place.lower():
            place = f"{place}, {country}" if place else country
        place = re.sub(r"(\s*,)+", ",", place).strip(", ")  # empty region leaves "city, , India"
        wp = "remote" if loc.get("remote") else "hybrid" if loc.get("hybrid") else "unknown"
        ident = (j.get("company") or {}).get("identifier") or company_id
        url = f"https://jobs.smartrecruiters.com/{ident}/{j.get('id')}"
        jobs.append(Job(
            id=f"sr:{company_id}:{j.get('id')}", title=(j.get("name") or "").strip(),
            company=companies.display_name(company_id, (j.get("company") or {}).get("name")),
            location=f"Remote ({place})" if wp == "remote" and place else place, workplace=wp, url=url, apply_url=url,
            source="SmartRecruiters", employer_ats=True, posted_at=_iso(j.get("releasedDate")),
            date_basis="released", employment_type=(j.get("typeOfEmployment") or {}).get("label") or "",
            department=(j.get("department") or {}).get("label") or "", requisition_id=j.get("refNumber") or "",
            needs_detail=True, detail_ref=("sr", company_id, j.get("id")),
        ))
    return jobs


async def smartrecruiters_detail(client, job: Job) -> None:
    """Fill the description for a SmartRecruiters job (search results omit it)."""
    _, company_id, jid = job.detail_ref
    d = await _fetch_json(client, f"https://api.smartrecruiters.com/v1/companies/{quote(company_id)}/postings/{jid}")
    if not isinstance(d, dict):
        return
    sections = (d.get("jobAd") or {}).get("sections") or {}
    parts = [f"{(sections.get(k) or {}).get('title') or ''}\n{(sections.get(k) or {}).get('text') or ''}"
             for k in ("jobDescription", "qualifications", "additionalInformation", "companyDescription")
             if sections.get(k)]
    job.description = clean_html("\n".join(parts))
    job.url = d.get("postingUrl") or job.url
    job.apply_url = d.get("applyUrl") or job.apply_url
    job.needs_detail = False


# ---------- job boards ----------
async def himalayas_search(client, query: str) -> list[Job]:
    return await _cached(f"hm:{query.lower()}", SEARCH_TTL, lambda: _himalayas(client, query))


async def _himalayas(client, query: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://himalayas.app/jobs/api/search?q={quote_plus(query)}")
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("jobs", []):
        sal = None
        if j.get("minSalary") or j.get("maxSalary"):
            sal = Salary(min=j.get("minSalary"), max=j.get("maxSalary"), currency=j.get("currency"),
                         period=_PERIOD.get(j.get("salaryPeriod") or "", "unknown"), text="",
                         basis="job board listing")
        regions = j.get("locationRestrictions") or []
        jobs.append(Job(
            id=f"hm:{j.get('guid')}", title=(j.get("title") or "").strip(), company=j.get("companyName") or "",
            location="Remote" + (f" ({', '.join(regions[:4])}{'…' if len(regions) > 4 else ''})" if regions
                                 else " (worldwide)"),
            workplace="remote", url=j.get("applicationLink") or j.get("guid", ""),
            apply_url=j.get("applicationLink") or j.get("guid", ""), source="Himalayas", employer_ats=False,
            posted_at=_epoch(j.get("pubDate")), date_basis="published on Himalayas",
            remote_regions=regions, employment_type=j.get("employmentType") or "", salary=sal,
            desc_raw=_pack(j.get("description") or j.get("excerpt")),
        ))
    return jobs


async def remotive_search(client, query: str) -> list[Job]:
    return await _cached(f"rm:{query.lower()}", SEARCH_TTL, lambda: _remotive(client, query))


async def _remotive(client, query: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://remotive.com/api/remote-jobs?search={quote_plus(query)}&limit=60")
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("jobs", []):
        where = j.get("candidate_required_location") or ""
        sal_text = (j.get("salary") or "").strip()
        jobs.append(Job(
            id=f"rm:{j.get('id')}", title=(j.get("title") or "").strip(), company=(j.get("company_name") or "").strip(),
            location=f"Remote ({where})" if where else "Remote", workplace="remote",
            url=j.get("url", ""), apply_url=j.get("url", ""), source="Remotive", employer_ats=False,
            posted_at=_iso(j.get("publication_date")), date_basis="published on Remotive",
            remote_regions=[r.strip() for r in where.split(",") if r.strip()],
            employment_type=(j.get("job_type") or "").replace("_", " "),
            salary=Salary(None, None, None, "unknown", sal_text, "job board listing") if sal_text else None,
            desc_raw=_pack(j.get("description")),
        ))
    return jobs


async def remoteok_feed(client) -> list[Job]:
    return await _cached("ro", SEARCH_TTL, lambda: _remoteok(client))


async def _remoteok(client) -> list[Job] | None:
    data = await _fetch_json(client, "https://remoteok.com/api")
    if not isinstance(data, list):
        return None
    jobs = []
    for j in data:
        if not isinstance(j, dict) or not j.get("position"):
            continue  # first element is the legal notice
        where = (j.get("location") or "").strip()
        sal = None
        if j.get("salary_min") or j.get("salary_max"):
            sal = Salary(min=j.get("salary_min") or None, max=j.get("salary_max") or None, currency="USD",
                         period="year", text="", basis="job board listing")
        jobs.append(Job(
            id=f"ro:{j.get('id')}", title=j["position"].strip(), company=(j.get("company") or "").strip(),
            location=f"Remote ({where})" if where else "Remote", workplace="remote",
            url=j.get("url", ""), apply_url=j.get("apply_url") or j.get("url", ""), source="Remote OK",
            employer_ats=False, posted_at=_iso(j.get("date")) or _epoch(j.get("epoch")),
            date_basis="published on Remote OK",
            remote_regions=[r.strip() for r in re.split(r"[,/]", where) if r.strip()], salary=sal,
            desc_raw=_pack(j.get("description")),
        ))
    return jobs


async def jobicy_search(client, query: str) -> list[Job]:
    return await _cached(f"jc:{query.lower()}", SEARCH_TTL, lambda: _jobicy(client, query))


async def _jobicy(client, query: str) -> list[Job] | None:
    data = await _fetch_json(client, f"https://jobicy.com/api/v2/remote-jobs?count=50&tag={quote_plus(query)}")
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("jobs") or []:
        where = (j.get("jobGeo") or "").strip()
        anywhere = where.lower() in ("", "anywhere", "worldwide")
        sal = None
        if j.get("salaryMin") or j.get("salaryMax"):
            sal = Salary(min=j.get("salaryMin") or None, max=j.get("salaryMax") or None,
                         currency=j.get("salaryCurrency"), period=_PERIOD.get(j.get("salaryPeriod") or "", "unknown"),
                         text="", basis="job board listing")
        jobs.append(Job(
            id=f"jc:{j.get('id')}", title=html.unescape(j.get("jobTitle") or "").strip(),
            company=html.unescape(j.get("companyName") or "").strip(),
            location="Remote (worldwide)" if anywhere else f"Remote ({where})", workplace="remote",
            url=j.get("url", ""), apply_url=j.get("url", ""), source="Jobicy", employer_ats=False,
            posted_at=_iso(j.get("pubDate")), date_basis="published on Jobicy",
            remote_regions=[] if anywhere else [r.strip() for r in where.split(",") if r.strip()],
            employment_type=", ".join(j.get("jobType") or []) if isinstance(j.get("jobType"), list) else "",
            salary=sal, desc_raw=_pack(j.get("jobDescription") or j.get("jobExcerpt")),
        ))
    return jobs


async def _fetch_text(client: httpx.AsyncClient, url: str, timeout: float = 30) -> str | None:
    try:
        r = await client.get(url, timeout=timeout)
        return r.text if r.status_code == 200 else None
    except httpx.HTTPError:
        return None


def _xml(block: str, tag: str) -> str:
    """Text of the first <tag> in an RSS/Atom item (regex on purpose: no XML entity expansion)."""
    m = re.search(rf"<{tag}(?:\s[^>]*)?>(.*?)</{tag}>", block, re.S)
    if not m:
        return ""
    text = m.group(1).strip()
    if text.startswith("<![CDATA["):
        return text[9:].rsplit("]]>", 1)[0].strip()
    return html.unescape(text)


def _rfc822(value: str) -> datetime | None:
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


_ANYWHERE = ("anywhere", "worldwide", "global")


async def weworkremotely_feed(client) -> list[Job]:
    return await _cached("wwr", SEARCH_TTL, lambda: _weworkremotely(client))


async def _weworkremotely(client) -> list[Job] | None:
    text = await _fetch_text(client, "https://weworkremotely.com/remote-jobs.rss")
    if text is None:
        return None
    jobs = []
    for item in re.findall(r"<item>(.*?)</item>", text, re.S):
        company, _, title = _xml(item, "title").partition(": ")
        if not title:
            company, title = "", company
        region = _xml(item, "region")
        anywhere = not region or any(w in region.lower() for w in _ANYWHERE)
        link = _xml(item, "guid") or _xml(item, "link")
        jobs.append(Job(
            id=f"wwr:{link.rsplit('/', 1)[-1]}", title=title.strip(), company=company.strip(),
            location="Remote (worldwide)" if anywhere else f"Remote ({region})", workplace="remote",
            url=link, apply_url=link, source="We Work Remotely", employer_ats=False,
            posted_at=_rfc822(_xml(item, "pubDate")), date_basis="published on We Work Remotely",
            remote_regions=[] if anywhere else [region.replace(" Only", "").strip()],
            employment_type=_xml(item, "type"), department=_xml(item, "category"),
            desc_raw=_pack(_xml(item, "description")),
        ))
    return jobs


async def workingnomads_feed(client) -> list[Job]:
    return await _cached("wn", SEARCH_TTL, lambda: _workingnomads(client))


async def _workingnomads(client) -> list[Job] | None:
    data = await _fetch_json(client, "https://www.workingnomads.com/api/exposed_jobs/")
    if not isinstance(data, list):
        return None
    jobs = []
    for j in data:
        if not isinstance(j, dict) or not j.get("title"):
            continue
        where = (j.get("location") or "").strip()
        anywhere = not where or any(w in where.lower() for w in _ANYWHERE)
        url = j.get("url", "")
        jobs.append(Job(
            id=f"wn:{url.rstrip('/').rsplit('/', 1)[-1]}", title=j["title"].strip(),
            company=(j.get("company_name") or "").strip(),
            location="Remote (worldwide)" if anywhere else f"Remote ({where})", workplace="remote",
            url=url, apply_url=url, source="Working Nomads", employer_ats=False,
            posted_at=_iso(j.get("pub_date")), date_basis="published on Working Nomads",
            remote_regions=[] if anywhere else [r.strip() for r in where.split(",") if r.strip()],
            department=j.get("category_name") or "", desc_raw=_pack(j.get("description")),
        ))
    return jobs


async def hasjob_feed(client) -> list[Job]:
    return await _cached("hj", SEARCH_TTL, lambda: _hasjob(client))


async def _hasjob(client) -> list[Job] | None:
    """Hasjob (HasGeek): Indian tech and design jobs."""
    text = await _fetch_text(client, "https://hasjob.co/feed")
    if text is None:
        return None
    jobs = []
    for entry in re.findall(r"<entry>(.*?)</entry>", text, re.S):
        title, _, company = _xml(entry, "title").rpartition(" - ")
        if not title:
            title, company = company, ""
        link = _xml(entry, "id")
        where = _xml(entry, "location")
        remote = any(w in where.lower() for w in _ANYWHERE + ("remote",))
        jobs.append(Job(
            id=f"hj:{link.rsplit('/', 1)[-1]}", title=title.strip(), company=company.strip(),
            location="Remote (worldwide)" if where.lower() in _ANYWHERE else where,
            workplace="remote" if remote else "unknown", url=link, apply_url=link, source="Hasjob",
            employer_ats=False, posted_at=_iso(_xml(entry, "published") or _xml(entry, "updated")),
            date_basis="published on Hasjob", desc_raw=_pack(_xml(entry, "content")),
        ))
    return jobs


async def landingjobs_feed(client) -> list[Job]:
    return await _cached("lj", SEARCH_TTL, lambda: _landingjobs(client))


async def _landingjobs(client) -> list[Job] | None:
    """Landing.jobs: European tech jobs."""
    data = await _fetch_json(client, "https://landing.jobs/api/v1/jobs?limit=50")
    if not isinstance(data, list):
        return None
    jobs = []
    for j in data:
        places = [", ".join(x for x in (l.get("city"), _COUNTRY.get((l.get("country_code") or "").lower(),
                                                                    l.get("country_code"))) if x)
                  for l in j.get("locations") or []]
        loc = " | ".join(p for p in places if p)
        remote = bool(j.get("remote"))
        url = j.get("url", "")
        m = re.search(r"/at/([^/]+)/", url)
        sal = None
        if j.get("gross_salary_low") or j.get("gross_salary_high"):
            sal = Salary(min=j.get("gross_salary_low") or None, max=j.get("gross_salary_high") or None,
                         currency=j.get("currency_code"), period="year", text="", basis="job board listing")
        jobs.append(Job(
            id=f"lj:{j.get('id')}", title=(j.get("title") or "").strip(),
            company=m.group(1).replace("-", " ").title() if m else "",
            location=(f"Remote ({loc})" if loc else "Remote") if remote else loc,
            workplace="remote" if remote else "unknown", url=url, apply_url=url, source="Landing.jobs",
            employer_ats=False, posted_at=_iso(j.get("published_at")), date_basis="published on Landing.jobs",
            remote_regions=[p.rsplit(", ", 1)[-1] for p in places if p] if remote else [],
            employment_type=j.get("type") or "", salary=sal,
            desc_raw=_pack(j.get("role_description"), j.get("main_requirements"), j.get("nice_to_have")),
        ))
    return jobs


# ---------- licensed aggregator (needs a free key; off until ADZUNA_APP_ID / ADZUNA_APP_KEY are set) ----------
# Adzuna indexes listings from the large portals in each country. https://developer.adzuna.com
ADZUNA_COUNTRIES = {"in": ["india"], "us": ["united states", "usa"], "gb": ["united kingdom", "uk", "england"],
                    "ca": ["canada"], "au": ["australia"], "de": ["germany"], "fr": ["france"],
                    "sg": ["singapore"], "nl": ["netherlands"], "it": ["italy"], "es": ["spain"],
                    "pl": ["poland"], "br": ["brazil"], "mx": ["mexico"], "nz": ["new zealand"],
                    "za": ["south africa"], "at": ["austria"], "be": ["belgium"], "ch": ["switzerland"]}
_INDIA_CITIES = ("bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "chennai", "gurgaon", "gurugram",
                 "noida", "delhi", "kolkata", "ahmedabad", "kochi", "jaipur", "chandigarh", "coimbatore")


def adzuna_country(*places: str) -> str | None:
    """Adzuna country code for the candidate's location text, or None if Adzuna doesn't cover it."""
    text = " ".join(p for p in places if p).lower()
    for code, words in ADZUNA_COUNTRIES.items():
        if any(re.search(rf"\b{re.escape(w)}\b", text) for w in words):
            return code
    return "in" if any(c in text for c in _INDIA_CITIES) else None


def adzuna_enabled() -> bool:
    return bool(os.getenv("ADZUNA_APP_ID") and os.getenv("ADZUNA_APP_KEY"))


async def adzuna_search(client, query: str, country: str) -> list[Job]:
    return await _cached(f"az:{country}:{query.lower()}", SEARCH_TTL, lambda: _adzuna(client, query, country))


async def _adzuna(client, query: str, country: str) -> list[Job] | None:
    data = await _fetch_json(
        client, f"https://api.adzuna.com/v1/api/jobs/{country}/search/1?app_id={quote_plus(os.environ['ADZUNA_APP_ID'])}"
                f"&app_key={quote_plus(os.environ['ADZUNA_APP_KEY'])}&what={quote_plus(query)}"
                "&results_per_page=50&max_days_old=30&sort_by=date&content-type=application/json")
    if not isinstance(data, dict):
        return None
    jobs = []
    for j in data.get("results", []):
        sal = None
        # Adzuna marks estimated pay with salary_is_predicted; only keep pay the advertiser stated.
        if str(j.get("salary_is_predicted")) != "1" and (j.get("salary_min") or j.get("salary_max")):
            sal = Salary(min=j.get("salary_min") or None, max=j.get("salary_max") or None,
                         currency={"in": "INR", "us": "USD", "gb": "GBP", "ca": "CAD", "au": "AUD", "sg": "SGD",
                                   "nz": "NZD", "za": "ZAR", "br": "BRL", "mx": "MXN", "pl": "PLN",
                                   "ch": "CHF"}.get(country, "EUR"),
                         period="year", text="", basis="job board listing")
        loc = (j.get("location") or {}).get("display_name") or ""
        country_name = _COUNTRY.get(country, "")
        if country_name and country_name.lower() not in loc.lower():
            loc = f"{loc}, {country_name}" if loc else country_name
        jobs.append(Job(
            id=f"az:{country}:{j.get('id')}", title=clean_html(j.get("title"), 200),
            company=((j.get("company") or {}).get("display_name") or "").strip(), location=loc,
            workplace=_workplace(j.get("title"), loc), url=j.get("redirect_url", ""),
            apply_url=j.get("redirect_url", ""), source="Adzuna", employer_ats=False,
            posted_at=_iso(j.get("created")), date_basis="listed on Adzuna",
            employment_type=(j.get("contract_time") or "").replace("_", " "),
            department=(j.get("category") or {}).get("label") or "", salary=sal,
            desc_raw=_pack(j.get("description")),
        ))
    return jobs


# ---------- orchestration ----------
def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers=UA, follow_redirects=True,
                             limits=httpx.Limits(max_connections=40, max_keepalive_connections=20))


def source_count() -> int:
    """Employers scanned directly on their own career systems."""
    return (len(companies.GREENHOUSE) + len(companies.LEVER) + len(companies.ASHBY) + len(companies.WORKABLE)
            + len(companies.RECRUITEE) + len(companies.SMARTRECRUITERS))


def _boards():
    """(cache key, board function, slug) for every whole-board employer feed."""
    return ([(f"gh:{s}", greenhouse_board, s) for s in companies.GREENHOUSE]
            + [(f"lv:{s}", lever_board, s) for s in companies.LEVER]
            + [(f"ab:{s}", ashby_board, s) for s in companies.ASHBY]
            + [(f"wk:{s}", workable_board, s) for s in companies.WORKABLE]
            + [(f"rc:{s}", recruitee_board, s) for s in companies.RECRUITEE])


async def refresh_boards(concurrency: int = 8) -> dict:
    """Bring every employer board up to date; boards still within their TTL are skipped.

    Run in the background only (see main.py), so a user search never triggers a mass download.
    Called in a loop, it refreshes boards as they expire, which spreads the work over time.
    """
    sem = asyncio.Semaphore(concurrency)
    wk_sem = asyncio.Semaphore(2)  # Workable answers 429 when asked quickly
    stats = {"ok": 0, "empty": 0}

    async def one(fn, slug, limiter):
        async with limiter:
            try:
                res = await fn(client, slug)
            except Exception:
                res = []
            stats["ok" if res else "empty"] += 1

    async with _client() as client:
        await asyncio.gather(*(one(fn, s, wk_sem if key.startswith("wk:") else sem) for key, fn, s in _boards()))
    gc.collect()
    return stats


def boards_loaded() -> tuple[int, int]:
    """(boards with a cached copy, total boards): below total while the first refresh runs."""
    boards = _boards()
    return sum(1 for key, _, _ in boards if key in _cache), len(boards)


async def fetch_all(queries: list[str], country: str | None = None) -> tuple[list[Job], dict]:
    """Jobs for one search: cached employer boards + keyword searches for these role queries.

    Employer boards come from the background refresh (whatever copy exists, never fetched here).
    Keyword sources are fetched now if not cached. `country` is an Adzuna country code.
    """
    sem = asyncio.Semaphore(12)
    sr_sem = asyncio.Semaphore(6)  # one host for all SmartRecruiters employers: go easy
    loaded, total = boards_loaded()
    stats = {"boards_ok": 0, "boards_failed": 0, "boards_loaded": loaded, "boards_total": total}

    async def guarded(coro, limiter=sem):
        async with limiter:
            try:
                res = await coro
            except Exception:
                res = []
            stats["boards_ok" if res else "boards_failed"] += 1
            return res

    board_jobs = [_cache[key][1] for key, _, _ in _boards() if key in _cache]
    stats["boards_ok"] += sum(1 for b in board_jobs if b)

    async with _client() as client:
        tasks = ([guarded(smartrecruiters_search(client, s, q), sr_sem)
                  for s in companies.SMARTRECRUITERS for q in queries]
                 + [guarded(himalayas_search(client, q)) for q in queries]
                 + [guarded(remotive_search(client, q)) for q in queries]
                 + [guarded(jobicy_search(client, q)) for q in queries]
                 + [guarded(f(client)) for f in (remoteok_feed, weworkremotely_feed, workingnomads_feed,
                                                 hasjob_feed, landingjobs_feed)])
        if country and adzuna_enabled():
            tasks += [guarded(adzuna_search(client, q, country)) for q in queries]
        results = board_jobs + list(await asyncio.gather(*tasks))

    seen, jobs = set(), []
    for batch in results:
        for job in batch:
            if job.id not in seen and job.title and job.url:
                seen.add(job.id)
                jobs.append(job)
    stats["companies"] = source_count()
    return jobs, stats


_DETAIL = {"gh": greenhouse_detail, "sr": smartrecruiters_detail}

# Whole-board feeds: descriptions are not kept in memory (they were ~150 MB for 3,000 boards).
# For shortlisted jobs the board's feed is fetched again and only the needed descriptions kept.
# kind -> (feed URL, jobs in the response, job id, raw description)
_BOARD_FEEDS = {
    "lv": (lambda s: f"https://api.lever.co/v0/postings/{s}?mode=json",
           lambda d: d if isinstance(d, list) else [], lambda j: str(j.get("id")), _lever_desc),
    "ab": (lambda s: f"https://api.ashbyhq.com/posting-api/job-board/{s}",
           lambda d: (d.get("jobs") or []) if isinstance(d, dict) else [], lambda j: str(j.get("id")),
           lambda j: j.get("descriptionPlain") or j.get("descriptionHtml") or ""),
    "wk": (lambda s: f"https://apply.workable.com/api/v1/widget/accounts/{s}?details=true",
           lambda d: (d.get("jobs") or []) if isinstance(d, dict) else [], lambda j: str(j.get("shortcode")),
           lambda j: j.get("description") or ""),
    "rc": (lambda s: f"https://{s}.recruitee.com/api/offers/",
           lambda d: (d.get("offers") or []) if isinstance(d, dict) else [], lambda j: str(j.get("id")),
           lambda j: "\n".join(x for x in (j.get("description"), j.get("requirements")) if x)),
}


async def _board_details(client, kind: str, slug: str, jobs: list[Job]) -> None:
    url, items, ident, desc = _BOARD_FEEDS[kind]
    data = await _fetch_json(client, url(slug), timeout=30)
    wanted = {j.detail_ref[2]: j for j in jobs}
    for item in items(data):
        job = wanted.get(ident(item))
        if job is not None:
            job.description = clean_html(desc(item))
            job.needs_detail = False


async def fill_details(jobs: list[Job]) -> None:
    """Make sure shortlisted jobs have a readable description (and pay, where a detail call has it)."""
    for j in jobs:
        if not j.description and j.desc_raw:
            j.description = clean_html(zlib.decompress(j.desc_raw).decode("utf-8", "replace"))
    pending = [j for j in jobs if j.needs_detail and j.detail_ref]
    per_job = [j for j in pending if j.detail_ref[0] in _DETAIL]
    per_board: dict[tuple, list[Job]] = {}
    for j in pending:
        if j.detail_ref[0] in _BOARD_FEEDS:
            per_board.setdefault(j.detail_ref[:2], []).append(j)
    if not per_job and not per_board:
        return
    sem = asyncio.Semaphore(10)

    async def guarded(coro):
        async with sem:
            try:
                await coro
            except Exception:
                pass

    async with _client() as client:
        await asyncio.gather(*(guarded(_DETAIL[j.detail_ref[0]](client, j)) for j in per_job),
                             *(guarded(_board_details(client, k, s, js)) for (k, s), js in per_board.items()))
