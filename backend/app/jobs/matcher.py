"""Fast, deterministic pre-filter: which jobs are worth sending to the AI for ranking?

Checks title relevance, seniority, location eligibility and work mode. Works for any
profession: role terms come from the candidate's AI-generated target roles.
"""
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from ..models import CandidateProfile, Preferences
from .models import MAX_AGE_DAYS, Job

SYNONYMS = [
    (r"\bmachine learning\b", "ml"), (r"\bartificial intelligence\b", "ai"),
    (r"\bgen(erative)?[\s-]?ai\b", "genai"), (r"\blarge language models?\b", "llm"), (r"\bllms\b", "llm"),
    (r"\bagentic\b", "agent"), (r"\bagents\b", "agent"), (r"\bai/ml\b", "ai ml"), (r"\bml/ai\b", "ai ml"),
    (r"\bdeveloper\b", "engineer"), (r"\bprogrammer\b", "engineer"), (r"\bswe\b", "software engineer"),
    (r"\bengineering\b", "engineer"), (r"\bsr\.?\b", "senior"), (r"\bjr\.?\b", "junior"),
    (r"\bnatural language processing\b", "nlp"), (r"\bfull[\s-]?stack\b", "fullstack"),
    (r"\bback[\s-]?end\b", "backend"), (r"\bfront[\s-]?end\b", "frontend"),
]
GENERIC = {"senior", "junior", "lead", "staff", "principal", "i", "ii", "iii", "iv", "associate", "the", "of",
           "and", "for", "a", "an", "in", "with", "to", "at", "on", "level", "mid", "entry", "new", "grad"}
FAMILY = {"engineer", "scientist", "analyst", "architect", "manager", "consultant", "specialist", "designer",
          "researcher", "accountant", "administrator", "officer", "executive", "associate", "lead", "writer"}

SENIOR_WORDS = {
    "junior_cap": r"\b(senior|sr|staff|principal|lead|director|head|vp|vice president|distinguished|manager|"
                  r"chief|iii|iv|3|4)\b",
    "mid_cap": r"\b(staff|principal|director|head|vp|vice president|distinguished|chief)\b",
    "senior_cap": r"\b(director|vp|vice president|chief|head of)\b",
}

INDIA = ["india", "bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "chennai", "gurgaon", "gurugram",
         "noida", "delhi", "new delhi", "kolkata", "ahmedabad", "kochi", "jaipur", "chandigarh", "coimbatore"]
CITY_ALIASES = {"bengaluru": ["bengaluru", "bangalore"], "bangalore": ["bengaluru", "bangalore"],
                "gurgaon": ["gurgaon", "gurugram"], "gurugram": ["gurgaon", "gurugram"],
                "delhi": ["delhi", "new delhi", "ncr"], "mumbai": ["mumbai", "bombay"]}
GLOBAL_REMOTE = ["worldwide", "anywhere", "global", "international"]
REGION_WORDS = {
    "United States": ["united states", "usa", "u.s.", " us", "us-", "(us", "new york", "san francisco", "seattle",
                      "austin", "boston", "chicago", "los angeles", "denver", "california", "washington"],
    "United Kingdom": ["united kingdom", " uk", "(uk", "london", "england", "manchester"],
    "Europe": ["europe", "emea", "germany", "berlin", "munich", "paris", "france", "amsterdam", "netherlands",
               "ireland", "dublin", "spain", "madrid", "poland", "warsaw", "zurich", "switzerland", "stockholm",
               "lisbon", "portugal", "italy", "milan"],
    "Canada": ["canada", "toronto", "vancouver", "montreal"],
    "Singapore": ["singapore"],
    "Middle East": ["uae", "dubai", "abu dhabi", "saudi", "riyadh", "qatar", "doha"],
}
APAC_HINTS = ["apac", "asia", "asia pacific", "asia-pacific"]


def normalize(text: str) -> set[str]:
    t = " " + text.lower() + " "
    for pat, rep in SYNONYMS:
        t = re.sub(pat, f" {rep} ", t)
    return {w for w in re.split(r"[^a-z0-9+#.]+", t) if w and w not in {".", "-"}}


@dataclass
class RoleTerms:
    cores: list[tuple[frozenset, int]]  # (required tokens, weight)
    distinctive: set[str]
    families: set[str]
    excluded: list[str]


def role_terms(profile: CandidateProfile) -> RoleTerms:
    weight = {"strong": 3, "good": 2, "stretch": 1}
    cores, distinctive, families = [], set(), set()
    for r in profile.target_roles:
        core = normalize(r.title) - GENERIC
        if core:
            cores.append((frozenset(core), weight[r.fit]))
            families |= core & FAMILY
            distinctive |= core - FAMILY
    excluded = [k.lower() for k in profile.exclude_keywords if len(k) > 2]
    return RoleTerms(cores, distinctive, families, excluded)


def title_score(title: str, terms: RoleTerms) -> int:
    tokens = normalize(title)
    tl = title.lower()
    if any(k in tl for k in terms.excluded):
        return 0
    best = max((w * 10 + len(core) for core, w in terms.cores if core <= tokens), default=0)
    if best:
        return best
    # Looser match: a distinctive skill word + the same job family (e.g. "ai" + "engineer").
    if tokens & terms.distinctive and (tokens & terms.families or not terms.families):
        return 5
    return 0


def too_senior(title: str, years: float) -> bool:
    cap = "junior_cap" if years < 3 else "mid_cap" if years < 7 else "senior_cap"
    return bool(re.search(SENIOR_WORDS[cap], title.lower()))


@dataclass
class Place:
    cities: list[str]
    country_india: bool
    any_city_ok: bool


def candidate_place(prefs: Preferences, profile: CandidateProfile) -> Place:
    raw = prefs.preferred_locations + [prefs.current_location, profile.location]
    words = " ".join(raw).lower()
    cities = []
    for loc in prefs.preferred_locations or [prefs.current_location or profile.location]:
        city = loc.split(",")[0].strip().lower()
        if city and city not in ("india", "remote", "anywhere"):
            cities += CITY_ALIASES.get(city, [city])
    country_india = any(w in words for w in INDIA)
    any_city_ok = not prefs.preferred_locations or any(l.strip().lower() == "india" for l in prefs.preferred_locations)
    return Place(cities=cities, country_india=country_india, any_city_ok=any_city_ok)


def _mentions(text: str, places: list[str]) -> bool:
    """Whole-word match, so "India" does not match "Indianapolis" or "Indiana"."""
    return any(re.search(rf"\b{re.escape(p)}\b", text) for p in places)


def location_match(job: Job, place: Place, prefs: Preferences) -> str | None:
    """Return a label for why the candidate can take this job, or None if they can't."""
    text = (" " + job.location + " " + " ".join(job.remote_regions) + " ").lower()
    modes = set(prefs.work_modes) or {"onsite", "hybrid", "remote"}
    wp = job.workplace
    if wp != "unknown" and wp not in modes:
        # "Remote" jobs that also list an office are still fine for remote seekers.
        return None

    in_city = _mentions(text, place.cities)
    in_country = place.country_india and _mentions(text, INDIA)

    if wp == "remote" or "remote" in text:
        if "remote" not in modes and wp == "remote":
            return None
        if in_country:
            return "Remote (India)"
        if not job.remote_regions and any(w in text for w in GLOBAL_REMOTE):
            return "Remote (worldwide)"
        if job.source == "Himalayas" and not job.remote_regions:
            return "Remote (worldwide)"
        if any(w in text for w in GLOBAL_REMOTE) or (place.country_india and any(w in text for w in APAC_HINTS)):
            return "Remote (worldwide/APAC)"
        # Remote but restricted to other countries: not open to this candidate.
        if not in_city:
            return None
    if in_city:
        return "Your city"
    if in_country:
        if not _mentions(text, INDIA[1:]):  # says just "India", no city named
            return "India (city not specified)"
        return "Other city in India" if place.any_city_ok else "Other city in India (relocation)"
    if prefs.open_to_international and wp != "remote":
        for region in prefs.international_regions:
            if any(w in text for w in REGION_WORDS.get(region, [region.lower()])):
                return f"{region} (relocation/visa needed)"
    return None


@dataclass
class Candidate:
    job: Job
    score: int
    match: str


def prefilter(jobs: list[Job], profile: CandidateProfile, prefs: Preferences, limit: int = 30,
              per_company: int = 5) -> tuple[list[Candidate], dict]:
    terms = role_terms(profile)
    place = candidate_place(prefs, profile)
    now = datetime.now(timezone.utc)
    counts = {"title_match": 0, "location_ok": 0}
    out: list[Candidate] = []
    for job in jobs:
        s = title_score(job.title, terms)
        if not s or too_senior(job.title, profile.total_experience_years):
            continue
        if profile.total_experience_years >= 1 and re.search(
                r"\b(intern|internship|trainee|apprentice|new grad|graduate program)\b",
                f"{job.title} {job.employment_type}", re.I):
            continue
        if job.posted_at and (now - job.posted_at).days > MAX_AGE_DAYS[job.employer_ats]:
            continue
        counts["title_match"] += 1
        match = location_match(job, place, prefs)
        if not match:
            continue
        counts["location_ok"] += 1
        out.append(Candidate(job, s, match))

    # Jobs the candidate can take from home come first; relocation abroad only fills leftover slots.
    tier = {"Your city": 3, "Remote (India)": 3, "India (city not specified)": 3, "Remote (worldwide)": 2,
            "Remote (worldwide/APAC)": 2, "Other city in India": 2, "Other city in India (relocation)": 2}

    def sort_key(c: Candidate):
        return (tier.get(c.match, 1), c.score, c.job.posted_at.timestamp() if c.job.posted_at else 0)

    out.sort(key=sort_key, reverse=True)
    picked, per = [], {}
    for c in out:
        key = c.job.company.lower()
        if per.get(key, 0) >= per_company:
            continue
        per[key] = per.get(key, 0) + 1
        picked.append(c)
        if len(picked) >= limit:
            break
    return picked, counts
