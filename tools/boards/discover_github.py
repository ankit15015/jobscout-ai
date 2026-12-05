"""Extra seeds: career-board slugs from public GitHub job-list repos (raw README / listings files).

These community lists (new-grad, internship, remote) link straight to company apply pages on
Greenhouse, Lever, Ashby, Workable, Recruitee and SmartRecruiters. Adds new slugs to
candidates.json under "direct" (existing entries are kept). Run verify.py afterwards.
"""
import asyncio, json, re, sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from discover import PATTERNS, SKIP, UA  # noqa: E402

HERE = Path(__file__).parent
CAND = HERE / "candidates.json"
SOURCES = [
    "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/README.md",
    "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/README-Off-Season.md",
    "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json",
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/README.md",
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/README-Off-Season.md",
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2026-Internships/dev/.github/scripts/listings.json",
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2025-Internships/dev/.github/scripts/listings.json",
    "https://raw.githubusercontent.com/speedyapply/2026-SWE-College-Jobs/main/README.md",
    "https://raw.githubusercontent.com/speedyapply/2026-AI-College-Jobs/main/README.md",
    "https://raw.githubusercontent.com/vanshb03/New-Grad-2026/dev/README.md",
    "https://raw.githubusercontent.com/vanshb03/Summer2026-Internships/dev/README.md",
    "https://raw.githubusercontent.com/remoteintech/remote-jobs/main/README.md",
    "https://raw.githubusercontent.com/poteto/hiring-without-whiteboards/main/README.md",
    "https://raw.githubusercontent.com/yanirs/established-remote/master/README.md",
    "https://raw.githubusercontent.com/lukasz-madon/awesome-remote-job/master/README.md",
]


async def main():
    data = json.loads(CAND.read_text())
    direct = {k: set(v) for k, v in data["direct"].items()}
    before = sum(len(v) for v in direct.values())
    async with httpx.AsyncClient(headers=UA, follow_redirects=True, timeout=60) as c:
        for url in SOURCES:
            try:
                r = await c.get(url)
            except httpx.HTTPError as exc:
                print("skip", url, type(exc).__name__, file=sys.stderr)
                continue
            if r.status_code != 200:
                print("skip", url, r.status_code, file=sys.stderr)
                continue
            text = r.text.replace("\\/", "/")
            n = 0
            for ats, pat in PATTERNS.items():
                for m in re.findall(pat, text):
                    slug = m.strip(".-").split("%")[0].split("?")[0]
                    if slug and slug.lower() not in SKIP and len(slug) > 1:
                        s = slug if ats == "smartrecruiters" else slug.lower()
                        if s not in direct.setdefault(ats, set()):
                            direct[ats].add(s)
                            n += 1
            print(f"{n:5d} new  {url}", file=sys.stderr)
    data["direct"] = {k: sorted(v) for k, v in direct.items()}
    CAND.write_text(json.dumps(data))
    after = sum(len(v) for v in direct.values())
    print("DONE", after - before, "new direct slugs;", {k: len(v) for k, v in direct.items()})


if __name__ == "__main__":
    asyncio.run(main())
