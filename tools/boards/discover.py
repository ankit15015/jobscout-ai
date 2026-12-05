"""Collect candidate company career-board slugs from public sources. Writes candidates.json.

1. Hacker News "Who is hiring?" threads (public Algolia HN API): companies post their own
   careers links there, so the board slug is read straight from the link.
2. Y Combinator's public list of companies that are hiring (yc-oss open dataset): names only,
   tried later as slugs.
"""
import asyncio, collections, json, re, sys
from pathlib import Path
import httpx

UA = {"User-Agent": "Mozilla/5.0 (compatible; JobScoutAI/0.3; job search assistant)"}
OUT = Path(__file__).with_name("candidates.json")
PATTERNS = {
    "greenhouse": r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)",
    "lever": r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_.-]+)",
    "ashby": r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)",
    "workable": r"apply\.workable\.com/([A-Za-z0-9_-]+)",
    "recruitee": r"https?://([a-z0-9-]+)\.recruitee\.com",
    "smartrecruiters": r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)",
}
SKIP = {"embed", "j", "api", "jobs", "www", "careers", "job", "oneclick-ui"}


async def main():
    direct = collections.defaultdict(set)
    async with httpx.AsyncClient(headers=UA, follow_redirects=True, timeout=40) as c:
        stories, page = [], 0
        while page < 6:
            r = await c.get("https://hn.algolia.com/api/v1/search_by_date",
                            params={"tags": "story,author_whoishiring", "hitsPerPage": 100, "page": page})
            hits = r.json().get("hits", [])
            stories += [h for h in hits if "who is hiring" in (h.get("title") or "").lower()]
            if len(hits) < 100:
                break
            page += 1
        stories = stories[:150]  # about twelve years of monthly threads
        print(len(stories), "threads", file=sys.stderr)
        for s in stories:
            page = 0
            while True:
                r = await c.get("https://hn.algolia.com/api/v1/search_by_date",
                                params={"tags": f"comment,story_{s['objectID']}", "hitsPerPage": 1000, "page": page})
                d = r.json()
                for h in d.get("hits", []):
                    text = (h.get("comment_text") or "").replace("&#x2F;", "/").replace("&#x2f;", "/")
                    for ats, pat in PATTERNS.items():
                        for m in re.findall(pat, text):
                            slug = m.strip(".-").split("%")[0]
                            if slug and slug.lower() not in SKIP and len(slug) > 1:
                                direct[ats].add(slug if ats == "smartrecruiters" else slug.lower())
                page += 1
                if page >= d.get("nbPages", 0):
                    break
                await asyncio.sleep(0.2)
            await asyncio.sleep(0.2)
        print({k: len(v) for k, v in direct.items()}, file=sys.stderr)

        yc = []
        try:
            r = await c.get("https://yc-oss.github.io/api/companies/all.json")
            for co in r.json():
                if co.get("status") in (None, "Active", "Public"):
                    yc.append({"name": co.get("name") or "", "slug": (co.get("slug") or "").lower()})
        except Exception as e:
            print("yc list failed:", e, file=sys.stderr)
        print(len(yc), "YC hiring companies", file=sys.stderr)

    OUT.write_text(json.dumps({"direct": {k: sorted(v) for k, v in direct.items()}, "yc": yc}))
    print("DONE", sum(len(v) for v in direct.values()), "direct slugs,", len(yc), "YC names")

if __name__ == "__main__":
    asyncio.run(main())
