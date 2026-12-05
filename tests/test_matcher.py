from datetime import datetime, timedelta, timezone

from app.jobs.matcher import _mentions, candidate_place, location_match, prefilter, role_terms, title_score, too_senior
from app.jobs.models import Job

from conftest import make_prefs, make_profile


def job(title="AI Engineer", location="Bengaluru, India", workplace="onsite", source="Greenhouse", ats=True,
        days_old=1, regions=(), company="Acme"):
    return Job(id=f"t:{title}:{location}:{company}", title=title, company=company, location=location,
               workplace=workplace, url="https://example.com/j", apply_url="https://example.com/j", source=source,
               employer_ats=ats, posted_at=datetime.now(timezone.utc) - timedelta(days=days_old),
               date_basis="published", remote_regions=list(regions))


def test_mentions_is_whole_word():
    assert _mentions(" bengaluru, india ", ["india"])
    assert _mentions(" remote-india ", ["india"])
    assert not _mentions(" indianapolis, indiana ", ["india"])


def test_title_score_matches_target_roles_and_synonyms():
    terms = role_terms(make_profile(roles=("Machine Learning Engineer",)))
    assert title_score("Senior ML Engineer", terms) > 0
    assert title_score("Machine Learning Developer", terms) > 0
    assert title_score("Account Executive", terms) == 0


def test_title_score_respects_exclude_keywords():
    terms = role_terms(make_profile(roles=("Software Engineer",), exclude=("embedded",)))
    assert title_score("Embedded Software Engineer", terms) == 0


def test_too_senior_depends_on_experience():
    assert too_senior("Senior AI Engineer", 1.5)
    assert not too_senior("Senior AI Engineer", 5)
    assert too_senior("Director of AI", 5)


def test_location_match_city_country_and_remote():
    prefs = make_prefs()
    place = candidate_place(prefs, make_profile())
    assert location_match(job(location="Bangalore, Karnataka"), place, prefs) == "Your city"
    assert location_match(job(location="Pune, India"), place, prefs).startswith("Other city in India")
    assert location_match(job(location="Remote - India", workplace="remote"), place, prefs) == "Remote (India)"
    assert location_match(job(location="Remote (US only)", workplace="remote", regions=["US"]), place, prefs) is None


def test_indianapolis_is_not_india():
    prefs = make_prefs()
    place = candidate_place(prefs, make_profile())
    assert location_match(job(location="Indianapolis, Indiana, United States"), place, prefs) is None


def test_work_mode_filter():
    prefs = make_prefs(work_modes=["remote"])
    place = candidate_place(prefs, make_profile())
    assert location_match(job(location="Bengaluru, India", workplace="onsite"), place, prefs) is None


def test_prefilter_drops_old_board_jobs_and_caps_per_company():
    profile, prefs = make_profile(), make_prefs()
    jobs = [job(company="Big", location=f"Bengaluru, India {i}") for i in range(8)]
    jobs.append(job(company="Board", source="Remotive", ats=False, days_old=60))
    picked, counts = prefilter(jobs, profile, prefs, per_company=5)
    assert len(picked) == 5
    assert all(c.job.company == "Big" for c in picked)
