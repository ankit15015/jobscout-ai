"""Where does the job cache's memory go? Fetches every source once and prints a breakdown."""
import asyncio, collections, gc, sys, time, tracemalloc
from datetime import datetime, timezone

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "backend")
from app.jobs import sources  # noqa: E402


async def main():
    tracemalloc.start()
    t = time.time()
    rstats = await sources.refresh_boards()
    print("board refresh:", rstats, "oversize feeds skipped:", sorted(sources.oversize_feeds))
    jobs, stats = await sources.fetch_all(["AI Engineer", "Accountant"], "in")
    print(f"refresh + first search {time.time() - t:.1f}s, {len(jobs)} jobs, {stats}")
    cur, peak = tracemalloc.get_traced_memory()
    print(f"traced memory {cur / 1e6:.0f} MB (peak {peak / 1e6:.0f} MB)")
    gc.collect()
    print(f"after gc.collect(): {tracemalloc.get_traced_memory()[0] / 1e6:.0f} MB")
    raw = collections.Counter()
    for j in jobs:
        raw[j.source] += len(j.desc_raw)
    empty = collections.Counter()
    for kind, slugs in (("Greenhouse", sources.companies.GREENHOUSE), ("Lever", sources.companies.LEVER),
                        ("Ashby", sources.companies.ASHBY), ("Workable", sources.companies.WORKABLE),
                        ("Recruitee", sources.companies.RECRUITEE)):
        prefix = {"Greenhouse": "gh", "Lever": "lv", "Ashby": "ab", "Workable": "wk", "Recruitee": "rc"}[kind]
        empty[kind] = sum(1 for s in slugs if not sources._cache.get(f"{prefix}:{s}", (0, []))[1])
    print("boards with no jobs this run (failed, or every job too old):", dict(empty))
    print("compressed descriptions MB:", {k: round(v / 1e6, 1) for k, v in raw.most_common()},
          "total", round(sum(raw.values()) / 1e6, 1))
    now = datetime.now(timezone.utc)
    old = collections.Counter(j.source for j in jobs
                              if j.posted_at and (now - j.posted_at).days > (120 if j.employer_ats else 45))
    print("jobs too old to ever pass the pre-filter:", sum(old.values()), dict(old.most_common()))
    snap = tracemalloc.take_snapshot()
    for s in snap.statistics("lineno")[:8]:
        print(f"  {s.size / 1e6:6.1f} MB  {s.traceback[0]}")


asyncio.run(main())
