"""Fill the 'AI Job Search Agent - Master Prompt' with one candidate's profile and preferences.

The generated prompt can be pasted into any AI assistant with web access today, and is the
same brief the built-in search agent will use in a later version.
"""
from .models import CandidateProfile, Preferences


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items) if items else "- (none listed)"


def _salary_text(p: Preferences) -> str:
    if p.min_salary is None:
        return "No minimum salary given. Report disclosed compensation for every role."
    if p.salary_unit == "LPA" and p.salary_currency == "INR":
        return f"strictly above ₹{p.min_salary:g} LPA (lakh per annum)"
    unit = {"LPA": "LPA (lakh per annum)", "per_year": "per year", "per_month": "per month"}[p.salary_unit]
    return f"strictly above {p.min_salary:g} {p.salary_currency} {unit}"


FRESH = {"24h": "the last 24 hours", "7d": "the last 7 days", "30d": "the last 30 days"}


def build_agent_prompt(profile: CandidateProfile, prefs: Preferences) -> str:
    location = prefs.current_location or profile.location or "not specified"
    locs = ", ".join(prefs.preferred_locations) or location
    modes = ", ".join(prefs.work_modes) or "any"
    intl = (", ".join(prefs.international_regions) or "any country")\
        if prefs.open_to_international else "Not wanted - India/home country only."
    company_types = ", ".join(prefs.company_types) or "any"
    roles = "\n".join(f"- {r.title} ({r.fit} fit)" for r in profile.target_roles)
    salary = _salary_text(prefs)

    return f"""# AI Job Search Agent - Master Prompt

## 1. Role and Objective
You are an AI Job Search Agent. Find, verify and report relevant job opportunities for the
candidate below. Identify genuine, actively hiring companies offering roles with compensation
{salary}, prioritising roles posted within {FRESH[prefs.freshness]}.
Do not just collect listings: research, cross-verify, evaluate candidate fit, and give direct
application links.

## 2. Candidate Profile
- Name: {profile.full_name or "(not given)"}
- Summary: {profile.headline}
- Location: {location}
- Experience: about {profile.total_experience_years:g} years ({profile.seniority} level)
- Domains: {", ".join(profile.domains) or "(none listed)"}
- Core skills:
{_bullets(profile.core_skills)}
- Tools and platforms:
{_bullets(profile.tools_and_platforms)}
- Career objective: {prefs.career_goal or "(not given)"}
Evaluate the candidate honestly. Do not assume experience with technologies or responsibilities
not listed above.

## 3. Roles to Search
Search broadly; do not restrict to one exact title. Include:
{roles}
Exclude roles that only mention these skills as minor or optional. Avoid roles matching:
{", ".join(profile.exclude_keywords) or "(none)"}.

## 4. Sources
Priority 1 - official company career pages and employer ATS platforms (Greenhouse, Lever,
Ashby, Workday, SmartRecruiters, Workable, iCIMS, Oracle/Taleo).
Priority 2 - discovery platforms (LinkedIn, Wellfound, Naukri, Indeed, Instahyre, Cutshort,
Hirist, YC Jobs, Welcome to the Jungle, Himalayas, Remote OK, We Work Remotely).
Use aggregators for discovery, but verify every recommended job on the employer's own site.

## 5. Geography
- Preferred locations: {locs}
- Work modes: {modes}
- International: {intl}
For international roles, include a job only when the employer explicitly allows applicants
from the candidate's country (full-time, contractor, or Employer of Record). Never assume a
"Remote" job is open to them. State country restrictions, work authorisation, employment
arrangement and timezone expectations.
- Preferred company types: {company_types}

## 6. Salary - Strict Filter
Minimum: {salary}.
- Recommend a role only when disclosed compensation demonstrably meets the minimum.
- Convert foreign pay to {prefs.salary_currency} at a current exchange rate; show the original
  amount, currency, pay period and approximate annual equivalent.
- Separate base salary from bonus, equity and benefits.
- Never estimate or invent undisclosed salaries. Put roles without disclosed pay in a
  "Salary Verification Watchlist" section and say the threshold is unverified.
- Exclude roles whose disclosed pay is at or below the minimum.

## 7. Posting Date and Freshness
Prioritise roles posted within {FRESH[prefs.freshness]}. For each role give the original
posting date (and timezone if known), distinguish it from aggregator refresh dates, and check
it is still accepting applications. Organise results as:
1. Fresh Opportunities (last 24 hours)
2. Recently Posted (last 7 days)
3. Strong-Match Opportunities (older, still active, highly relevant)
4. Salary Verification Watchlist

## 8. Mandatory Verification
Check every recommended job against the employer's official careers site or ATS page:
company identity, job title, job ID / requisition number, location and work arrangement,
experience requirement, salary (if disclosed), application eligibility, and whether the
application page is active.

## 9. Output per Job
Company | Title | Job ID | Location / mode | Experience asked | Salary (original + converted)
| Posted date | Fit score (1-10) with one-line reason | Gaps to address | Direct apply link
"""
