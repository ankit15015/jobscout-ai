"""Build ready-to-click job search URLs for each target role and location.

These are deterministic (no AI, no scraping): they open each platform's own search page
with the right keywords, location and date filter already applied.
"""
import re
from urllib.parse import quote_plus, urlencode

from .models import CandidateProfile, Preferences, SearchLink

INDIA_HINTS = ("india", "bengaluru", "bangalore", "mumbai", "pune", "hyderabad", "chennai",
               "delhi", "gurgaon", "gurugram", "noida", "kolkata", "ahmedabad", "kochi")

# Employer-controlled ATS sites (priority-1 sources in the master prompt).
ATS_SITES = [
    "boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com",
    "myworkdayjobs.com", "jobs.smartrecruiters.com", "apply.workable.com",
]

LINKEDIN_TPR = {"24h": "r86400", "7d": "r604800", "30d": "r2592000"}
INDEED_DAYS = {"24h": "1", "7d": "7", "30d": "30"}
GOOGLE_TBS = {"24h": "qdr:d", "7d": "qdr:w", "30d": "qdr:m"}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _is_india(location: str) -> bool:
    return any(h in location.lower() for h in INDIA_HINTS)


def _locations(prefs: Preferences, profile: CandidateProfile) -> list[str]:
    locs = [l.strip() for l in prefs.preferred_locations if l.strip()]
    if not locs:
        locs = [prefs.current_location or profile.location or "India"]
    if "remote" in prefs.work_modes and "Remote" not in locs:
        locs.append("Remote")
    if prefs.open_to_international:
        locs += [r for r in prefs.international_regions if r not in locs]
    return locs[:5]


def build_links(profile: CandidateProfile, prefs: Preferences, max_roles: int = 4) -> list[SearchLink]:
    roles = [r.title for r in profile.target_roles if r.fit != "stretch"][:max_roles]
    if not roles:
        roles = [r.title for r in profile.target_roles][:max_roles]

    links: list[SearchLink] = []
    tpr = LINKEDIN_TPR[prefs.freshness]

    for loc in _locations(prefs, profile):
        remote = loc.lower() == "remote"
        india = _is_india(loc) or (remote and not prefs.open_to_international)
        for role in roles:
            # LinkedIn
            li = {"keywords": role, "f_TPR": tpr}
            if remote:
                li["f_WT"] = "2"
                li["location"] = "India" if india else "Worldwide"
            else:
                li["location"] = loc
            links.append(SearchLink(platform="LinkedIn", role=role, location=loc,
                                    url="https://www.linkedin.com/jobs/search/?" + urlencode(li)))

            # Indeed
            indeed_host = "in.indeed.com" if india else "www.indeed.com"
            indeed = {"q": role, "l": "Remote" if remote else loc,
                      "fromage": INDEED_DAYS[prefs.freshness]}
            links.append(SearchLink(platform="Indeed", role=role, location=loc,
                                    url=f"https://{indeed_host}/jobs?" + urlencode(indeed)))

            # Naukri (India only)
            if india:
                path = f"{_slug(role)}-jobs" + ("" if remote else f"-in-{_slug(loc)}")
                q = {"experience": str(int(profile.total_experience_years))}
                if remote:
                    q["wfhType"] = "2"
                links.append(SearchLink(platform="Naukri", role=role, location=loc,
                                        url=f"https://www.naukri.com/{path}?" + urlencode(q)))

            # Company ATS pages via Google (Greenhouse, Lever, Ashby, Workday...)
            sites = " OR ".join(f"site:{s}" for s in ATS_SITES)
            where = "remote India" if remote and india else ("remote" if remote else loc)
            query = f'({sites}) "{role}" {where}'
            links.append(SearchLink(
                platform="Company ATS (Google)", role=role, location=loc,
                url=f"https://www.google.com/search?q={quote_plus(query)}&tbs={GOOGLE_TBS[prefs.freshness]}",
            ))
    return links
