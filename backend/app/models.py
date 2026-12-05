"""Data shapes shared by the API: questionnaire input and the AI-generated profile."""
from typing import Literal

from pydantic import BaseModel, Field


class Preferences(BaseModel):
    """Answers from the questionnaire step."""

    current_location: str = ""
    preferred_locations: list[str] = Field(default_factory=list)
    work_modes: list[Literal["onsite", "hybrid", "remote"]] = Field(default_factory=list)
    open_to_international: bool = False
    international_regions: list[str] = Field(default_factory=list)
    min_salary: float | None = None
    salary_currency: str = "INR"
    salary_unit: Literal["LPA", "per_year", "per_month"] = "LPA"
    company_types: list[str] = Field(default_factory=list)
    target_role_hint: str = ""
    career_goal: str = ""
    freshness: Literal["24h", "7d", "30d"] = "24h"


class TargetRole(BaseModel):
    title: str
    fit: Literal["strong", "good", "stretch"]
    reason: str


class CandidateProfile(BaseModel):
    """What Claude extracts from the resume + preferences."""

    full_name: str
    headline: str
    location: str
    total_experience_years: float
    seniority: Literal["intern", "entry", "junior", "mid", "senior", "lead", "principal"]
    core_skills: list[str]
    tools_and_platforms: list[str]
    domains: list[str]
    target_roles: list[TargetRole]
    search_keywords: list[str]
    exclude_keywords: list[str]
    strengths: list[str]
    gaps: list[str]
    resume_tips: list[str]


class SearchLink(BaseModel):
    platform: str
    role: str
    location: str
    url: str


class AnalyzeResponse(BaseModel):
    profile: CandidateProfile
    search_links: list[SearchLink]
    agent_prompt: str


# ---------- live job search ----------
class JobSearchRequest(BaseModel):
    profile: CandidateProfile
    preferences: Preferences


class SalaryOut(BaseModel):
    text: str                       # human-readable original, e.g. "USD 120,000 – 150,000 / year"
    min: float | None
    max: float | None
    currency: str | None
    period: str
    basis: str                      # employer listing | job board listing | job description
    annual_min_converted: float | None
    annual_max_converted: float | None
    converted_currency: str
    status: Literal["meets", "spans", "below", "undisclosed", "no_threshold", "unconvertible"]


class JobOut(BaseModel):
    id: str
    title: str
    company: str
    location: str
    location_match: str
    workplace: str
    employment_type: str
    department: str
    requisition_id: str
    posted_at: str | None
    age_hours: float | None
    date_basis: str
    source: str
    verified_employer_page: bool
    url: str
    apply_url: str
    salary: SalaryOut
    fit_score: int
    fit_reason: str
    matching_skills: list[str]
    missing_skills: list[str]
    experience_required: str
    eligibility: str
    eligibility_note: str


class JobSearchResponse(BaseModel):
    fresh: list[JobOut]             # posted in the last 24 hours, salary OK
    recent: list[JobOut]            # last 7 days, salary OK
    strong_matches: list[JobOut]    # older but still open and highly relevant, salary OK
    watchlist: list[JobOut]         # relevant, but salary not disclosed / not verifiable
    stats: dict
