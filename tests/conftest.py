import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.jobs import sources  # noqa: E402
from app.models import CandidateProfile, Preferences, TargetRole  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_cache():
    sources._cache.clear()
    sources.oversize_feeds.clear()
    yield
    sources._cache.clear()


def make_profile(roles=("AI Engineer",), years=3.0, location="Bengaluru, India", exclude=()):
    return CandidateProfile(
        full_name="Test", headline="t", location=location, total_experience_years=years, seniority="mid",
        core_skills=[], tools_and_platforms=[], domains=[],
        target_roles=[TargetRole(title=r, fit="strong", reason="") for r in roles],
        search_keywords=[], exclude_keywords=list(exclude), strengths=[], gaps=[], resume_tips=[])


def make_prefs(**kw):
    base = {"current_location": "Bengaluru, India", "work_modes": ["onsite", "hybrid", "remote"]}
    base.update(kw)
    return Preferences(**base)
