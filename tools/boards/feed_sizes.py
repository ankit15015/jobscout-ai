"""Size of every whole-board feed (bytes on the wire), to see which boards drive peak memory."""
import asyncio, sys
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "backend")
import httpx  # noqa: E402
from app.jobs import companies, sources  # noqa: E402

URLS = ([("gh", s, f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs") for s in companies.GREENHOUSE]
        + [("lv", s, f"https://api.lever.co/v0/postings/{s}?mode=json") for s in companies.LEVER]
        + [("ab", s, f"https://api.ashbyhq.com/posting-api/job-board/{s}?includeCompensation=true")
           for s in companies.ASHBY])


async def main():
    sizes = []
    sem = asyncio.Semaphore(12)
    async with sources._client() as c:
        async def one(kind, slug, url):
            async with sem:
                try:
                    r = await c.get(url, timeout=30)
                    sizes.append((len(r.content), kind, slug, r.headers.get("content-length") is not None))
                except httpx.HTTPError:
                    pass
        await asyncio.gather(*(one(*u) for u in URLS))
    sizes.sort(reverse=True)
    total = sum(s for s, *_ in sizes)
    print(f"{len(sizes)} feeds, {total / 1e6:.0f} MB total")
    for kind in ("gh", "lv", "ab"):
        k = [s for s, kk, *_ in sizes if kk == kind]
        print(kind, f"{len(k)} feeds, {sum(k) / 1e6:.0f} MB, largest {max(k) / 1e6:.1f} MB")
    print("content-length header present on", sum(1 for *_, h in sizes if h), "of", len(sizes))
    print("largest 15:")
    for s, kind, slug, h in sizes[:15]:
        print(f"  {s / 1e6:6.1f} MB  {kind}:{slug}")
    print("feeds over 2 MB:", sum(1 for s, *_ in sizes if s > 2e6), " over 5 MB:", sum(1 for s, *_ in sizes if s > 5e6))


asyncio.run(main())
