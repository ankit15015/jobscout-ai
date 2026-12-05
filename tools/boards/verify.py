"""Verify candidate career boards live (public feeds, app's own user agent, polite rate). Writes boards2.json.

direct: slug read from a careers link the company posted -> checked on that career system only.
yc:     company name from the public YC list -> tried as a slug on Greenhouse / Ashby / Lever.
"""
import asyncio, collections, json, re, sys
from pathlib import Path
import httpx

UA = {"User-Agent": "Mozilla/5.0 (compatible; JobScoutAI/0.3; job search assistant)"}
HERE = Path(__file__).parent
# Usage: verify.py [candidates.json] [output.json]   (defaults: candidates.json -> boards2.json)
_args = [a for a in sys.argv[1:] if not a.startswith("-")]
CAND_FILE = Path(_args[0]) if _args else HERE / "candidates.json"
OUT = Path(_args[1]) if len(_args) > 1 else HERE / "boards2.json"
cand = json.loads(CAND_FILE.read_text())
norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())

URL = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{}",
    "recruitee": "https://{}.recruitee.com/api/offers/",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings?limit=1",
}
CONC = {"greenhouse": 6, "lever": 5, "ashby": 6, "workable": 1, "recruitee": 4, "smartrecruiters": 3}
PAUSE = {"workable": 1.0}


def parse(ats, d):
    """-> (job count, company name reported by the API)"""
    if ats == "greenhouse":
        jobs = d.get("jobs") or []
        return len(jobs), (jobs[0].get("company_name") or "") if jobs else ""
    if ats == "lever":
        return (len(d), "") if isinstance(d, list) else (0, "")
    if ats == "ashby":
        return len([j for j in d.get("jobs") or [] if j.get("isListed") is not False]), ""
    if ats == "workable":
        return len(d.get("jobs") or []), d.get("name") or ""
    if ats == "recruitee":
        offers = d.get("offers") or []
        return len(offers), (offers[0].get("company_name") or "") if offers else ""
    n = d.get("totalFound") or 0
    return n, (((d.get("content") or [{}])[0].get("company") or {}).get("name") or "") if n else ""


async def main():
    found, codes = [], collections.Counter()
    sems = {k: asyncio.Semaphore(v) for k, v in CONC.items()}
    stopped = set()
    strikes = collections.Counter()

    async with httpx.AsyncClient(headers=UA, follow_redirects=True, timeout=30,
                                 limits=httpx.Limits(max_connections=30)) as c:
        async def check(ats, slug, origin, expect=""):
            if ats in stopped:
                return
            async with sems[ats]:
                if ats in stopped:
                    return
                try:
                    r = await c.get(URL[ats].format(slug))
                    codes[(ats, r.status_code)] += 1
                    if r.status_code == 429:
                        strikes[ats] += 1
                        if strikes[ats] >= 8:
                            stopped.add(ats)
                            print(ats, "keeps answering 429: stopped", file=sys.stderr, flush=True)
                        await asyncio.sleep(15)
                        return
                    strikes[ats] = 0
                    if r.status_code == 200:
                        n, name = parse(ats, r.json())
                        if n:
                            found.append({"ats": ats, "slug": slug, "jobs": n, "name": name, "origin": origin,
                                          "expect": expect})
                except Exception:
                    codes[(ats, "err")] += 1
                await asyncio.sleep(PAUSE.get(ats, 0.12))

        tasks = []
        for ats, slugs in cand["direct"].items():
            tasks += [check(ats, s, "direct") for s in slugs]
        direct_keys = {norm(s) for slugs in cand["direct"].values() for s in slugs}
        for co in cand["yc"]:
            s = co["slug"]
            if len(norm(s)) < 4 or norm(s) in direct_keys:
                continue
            tasks += [check(a, s, "yc", co["name"]) for a in ("ashby", "greenhouse", "lever")]
        print(len(tasks), "checks", file=sys.stderr, flush=True)
        for i in range(0, len(tasks), 600):
            await asyncio.gather(*tasks[i:i + 600])
            OUT.write_text(json.dumps(found))
            print(f"{min(i + 600, len(tasks))}/{len(tasks)} checked, {len(found)} live boards", file=sys.stderr, flush=True)
    OUT.write_text(json.dumps(found))
    print("codes:", {f"{a}:{k}": v for (a, k), v in sorted(codes.items(), key=str)})
    print("DONE", len(found), dict(collections.Counter(f["ats"] for f in found)))

if __name__ == "__main__":
    asyncio.run(main())
