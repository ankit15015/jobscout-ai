"""Live smoke test: fetch every source, check parsing, descriptions, the pre-filter, timing and memory."""
import asyncio, collections, sys, time, tracemalloc
sys.path.insert(0, sys.argv[1])
from app.jobs import sources
from app.jobs.matcher import prefilter
from app.models import CandidateProfile, Preferences, TargetRole

PROFILES = {
    "AI engineer, Bengaluru": (["AI Engineer", "Machine Learning Engineer", "Backend Engineer"], 3, "Bengaluru, India"),
    "Accountant, Pune": (["Accountant", "Financial Analyst", "Accounts Executive"], 4, "Pune, India"),
    "Sales manager, Mumbai": (["Sales Manager", "Account Executive", "Business Development Manager"], 6, "Mumbai, India"),
}

def profile(roles, years, loc):
    return CandidateProfile(full_name="T", headline="t", location=loc, total_experience_years=years, seniority="mid",
                            core_skills=[], tools_and_platforms=[], domains=[],
                            target_roles=[TargetRole(title=r, fit="strong", reason="") for r in roles],
                            search_keywords=[], exclude_keywords=[], strengths=[], gaps=[], resume_tips=[])

async def main():
    tracemalloc.start()
    t = time.time()
    rstats = await sources.refresh_boards()
    print("board refresh:", rstats, "oversize feeds skipped:", sorted(sources.oversize_feeds))
    jobs, stats = await sources.fetch_all(["AI Engineer", "Accountant"], "in")
    print(f"refresh + first search: {time.time() - t:.1f}s  jobs={len(jobs)}  stats={stats}")
    cur, peak = tracemalloc.get_traced_memory()
    print(f"python memory now {cur / 1e6:.0f} MB, peak {peak / 1e6:.0f} MB")
    by = collections.Counter(j.source for j in jobs)
    print("by source:", dict(by.most_common()))
    print("no date:", dict(collections.Counter(j.source for j in jobs if not j.posted_at)))
    print("India jobs by source:", dict(collections.Counter(j.source for j in jobs if "india" in j.location.lower() or any(
        c in j.location.lower() for c in ("bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "gurgaon", "gurugram", "chennai", "noida")))))
    t = time.time()
    jobs2, _ = await sources.fetch_all(["AI Engineer", "Accountant"], "in")
    print(f"second fetch (cached): {time.time() - t:.2f}s jobs={len(jobs2)}")

    seen, sample = set(), []
    for j in jobs:
        if j.source not in seen:
            seen.add(j.source); sample.append(j)
    await sources.fill_details(sample)
    print("\none job per source after fill_details:")
    for j in sample:
        print(f"  [{j.source}] {j.company} | {j.title[:50]} | {j.location[:40]} | {j.workplace} | "
              f"{j.posted_at.date() if j.posted_at else None} | desc={len(j.description)} chars | {j.url[:70]}")

    for name, (roles, years, loc) in PROFILES.items():
        prefs = Preferences(current_location=loc, work_modes=["onsite", "hybrid", "remote"])
        short, counts = prefilter(jobs, profile(roles, years, loc), prefs)
        print(f"\n{name}: {counts} shortlist={len(short)} sources={dict(collections.Counter(c.job.source for c in short))}")
        for c in short[:6]:
            print(f"    {c.job.company} | {c.job.title[:55]} | {c.job.location[:35]} | {c.match}")

asyncio.run(main())
