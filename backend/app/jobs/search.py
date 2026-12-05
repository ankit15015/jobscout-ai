"""Live job search pipeline.

1. Fetch: ~310 employer career boards + job boards (cached, concurrent).
2. Pre-filter: role title, seniority, location eligibility, work mode, age (no AI, instant).
3. Enrich: fetch full description + pay for shortlisted Greenhouse jobs.
4. AI review: fit score, reasons, experience asked, eligibility, salary stated in text.
5. Salary check against the candidate's minimum (converted with live FX rates).
6. Bucket: fresh (24h) / recent (7d) / strong matches / salary watchlist.
"""
import asyncio
import time
from datetime import datetime, timezone

from ..models import CandidateProfile, JobOut, JobSearchResponse, Preferences, SalaryOut
from . import fx, ranker, sources
from .matcher import Candidate, prefilter
from .models import Job, Salary

MIN_FIT = 50
STRONG_FIT = 70


def _threshold(prefs: Preferences, rates: dict) -> tuple[float | None, str]:
    """Candidate's minimum salary as an annual amount in their own currency."""
    cur = (prefs.salary_currency or "INR").upper()
    if prefs.min_salary is None:
        return None, cur
    v = prefs.min_salary
    if prefs.salary_unit == "LPA":
        v *= 100_000
    elif prefs.salary_unit == "per_month":
        v *= 12
    return v, cur


def _fmt(v: float | None) -> str:
    return f"{v:,.0f}" if v is not None else "?"


def _salary_out(sal: Salary | None, threshold: float | None, cur: str, rates: dict) -> SalaryOut:
    if not sal or (sal.min is None and sal.max is None):
        return SalaryOut(text=(sal.text if sal and sal.text else "Not disclosed"), min=None, max=None,
                         currency=sal.currency if sal else None, period=sal.period if sal else "unknown",
                         basis=sal.basis if sal else "", annual_min_converted=None, annual_max_converted=None,
                         converted_currency=cur, status="undisclosed")
    lo = fx.to_annual(sal.min, sal.period)
    hi = fx.to_annual(sal.max, sal.period)
    src_cur = sal.currency or cur
    conv_lo = fx.convert(lo, src_cur, cur, rates) if lo else None
    conv_hi = fx.convert(hi, src_cur, cur, rates) if hi else None
    text = sal.text or ""
    if sal.min is None:
        nums = f"up to {src_cur} {_fmt(sal.max)}"
    elif sal.max is None or sal.max == sal.min:
        nums = f"{src_cur} {_fmt(sal.min)}" + ("+" if sal.max is None else "")
    else:
        nums = f"{src_cur} {_fmt(sal.min)} – {_fmt(sal.max)}"
    text = f"{nums} / {sal.period}" + (f" ({text})" if text and text.lower() not in nums.lower() else "")

    if conv_lo is None and conv_hi is None:
        status = "unconvertible"
    elif threshold is None:
        status = "no_threshold"
    else:
        low, high = conv_lo or conv_hi, conv_hi or conv_lo
        status = "meets" if low > threshold else "below" if high <= threshold else "spans"
    return SalaryOut(text=text, min=sal.min, max=sal.max, currency=src_cur, period=sal.period, basis=sal.basis,
                     annual_min_converted=round(conv_lo) if conv_lo else None,
                     annual_max_converted=round(conv_hi) if conv_hi else None,
                     converted_currency=cur, status=status)


def _queries(profile: CandidateProfile) -> list[str]:
    titles = [r.title for r in profile.target_roles if r.fit == "strong"][:2] or \
             [r.title for r in profile.target_roles][:2]
    return list(dict.fromkeys(titles))


async def search_jobs(profile: CandidateProfile, prefs: Preferences) -> JobSearchResponse:
    t0 = time.time()
    country = sources.adzuna_country(prefs.current_location, profile.location)
    (jobs, fetch_stats), rates_state = await asyncio.gather(
        sources.fetch_all(_queries(profile), country), fx.load_rates())
    rates = rates_state["rates"]

    shortlist, counts = prefilter(jobs, profile, prefs)
    await sources.fill_details([c.job for c in shortlist])

    reviews = await ranker.rank(shortlist, profile, prefs) if shortlist else {}

    threshold, cur = _threshold(prefs, rates)
    now = datetime.now(timezone.utc)
    buckets = {"fresh": [], "recent": [], "strong_matches": [], "watchlist": []}
    excluded = {"low_fit": 0, "not_eligible": 0, "salary_below": 0, "not_reviewed": 0, "older_weaker_match": 0}

    for c in shortlist:
        j: Job = c.job
        r = reviews.get(j.id)
        if not r:
            excluded["not_reviewed"] += 1
            continue
        if r["eligibility"] == "no":
            excluded["not_eligible"] += 1
            continue
        fit = max(0, min(100, int(r["fit_score"])))
        if fit < MIN_FIT:
            excluded["low_fit"] += 1
            continue

        sal = j.salary
        stated = r.get("stated_salary") or {}
        if (not sal or (sal.min is None and sal.max is None)) and stated.get("found") and (stated.get("min") or stated.get("max")):
            sal = Salary(min=stated.get("min") or None, max=stated.get("max") or None,
                         currency=(stated.get("currency") or "").upper() or None, period=stated.get("period", "unknown"),
                         text=stated.get("text", ""), basis="job description")
        salary = _salary_out(sal, threshold, cur, rates)
        if salary.status == "below":
            excluded["salary_below"] += 1
            continue

        age_h = (now - j.posted_at).total_seconds() / 3600 if j.posted_at else None
        out = JobOut(
            id=j.id, title=j.title, company=j.company, location=j.location, location_match=c.match,
            workplace=j.workplace, employment_type=j.employment_type, department=j.department,
            requisition_id=j.requisition_id, posted_at=j.posted_at.isoformat() if j.posted_at else None,
            age_hours=round(age_h, 1) if age_h is not None else None, date_basis=j.date_basis,
            source=j.source, verified_employer_page=j.employer_ats, url=j.url, apply_url=j.apply_url,
            salary=salary, fit_score=fit, fit_reason=r["fit_reason"], matching_skills=r["matching_skills"][:5],
            missing_skills=r["missing_skills"][:5], experience_required=r["experience_required"],
            eligibility=r["eligibility"], eligibility_note=r["eligibility_note"],
        )
        salary_ok = salary.status in ("meets", "no_threshold")
        if not salary_ok:
            buckets["watchlist"].append(out)
        elif age_h is not None and age_h <= 24:
            buckets["fresh"].append(out)
        elif age_h is not None and age_h <= 24 * 7:
            buckets["recent"].append(out)
        elif fit >= STRONG_FIT:
            buckets["strong_matches"].append(out)
        else:
            excluded["older_weaker_match"] += 1

    for items in buckets.values():
        items.sort(key=lambda o: (o.fit_score, -(o.age_hours or 1e9)), reverse=True)

    stats = {
        "companies_scanned": fetch_stats["companies"],
        # Below total only while the server's first board refresh is still running.
        "boards_loaded": fetch_stats["boards_loaded"], "boards_total": fetch_stats["boards_total"],
        "sources_ok": fetch_stats["boards_ok"], "sources_failed": fetch_stats["boards_failed"],
        "jobs_scanned": len(jobs), "title_matches": counts["title_match"],
        "location_eligible": counts["location_ok"], "ai_reviewed": len(reviews), **excluded,
        "salary_threshold": threshold, "salary_currency": cur,
        "fx_rates_date": rates_state.get("date"), "fx_live": rates_state.get("live", False),
        "searched_at": now.isoformat(), "seconds": round(time.time() - t0, 1),
    }
    return JobSearchResponse(**buckets, stats=stats)
