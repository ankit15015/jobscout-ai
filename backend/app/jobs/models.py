"""Normalized job record shared by every source."""
from dataclasses import dataclass, field
from datetime import datetime

# Oldest posting worth keeping, in days, keyed by Job.employer_ats. Employer career systems list
# only open jobs, so older postings there are still live; job-board listings go stale sooner.
MAX_AGE_DAYS = {True: 120, False: 45}


@dataclass
class Salary:
    min: float | None
    max: float | None
    currency: str | None
    period: str  # year | month | week | day | hour | unknown
    text: str
    basis: str   # "employer listing" | "job board listing" | "job description"


@dataclass(slots=True)
class Job:
    id: str
    title: str
    company: str
    location: str
    workplace: str             # remote | hybrid | onsite | unknown
    url: str
    apply_url: str
    source: str                # Greenhouse | Lever | Ashby | Himalayas | Remotive | Remote OK
    employer_ats: bool         # True = employer-controlled page (verified), False = job board
    posted_at: datetime | None
    date_basis: str            # what the date means, e.g. "first published", "last updated"
    remote_regions: list[str] = field(default_factory=list)  # where remote applicants may live
    employment_type: str = ""
    requisition_id: str = ""
    department: str = ""
    salary: Salary | None = None
    description: str = ""
    desc_raw: bytes = b""       # compressed raw description; unpacked into `description` on demand
    needs_detail: bool = False  # list/search entries without a description: fetch it on demand
    detail_ref: tuple = ()      # (source key, board_slug, job_id) for the on-demand detail fetch
