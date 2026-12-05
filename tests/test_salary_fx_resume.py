import pytest

from app.jobs import fx
from app.jobs.models import Salary
from app.jobs.search import _salary_out, _threshold
from app.resume import ResumeError, load_resume

from conftest import make_prefs

RATES = {"USD": 1.0, "INR": 85.0, "EUR": 0.9}


def test_threshold_lpa_and_monthly():
    assert _threshold(make_prefs(min_salary=10, salary_unit="LPA"), RATES) == (1_000_000, "INR")
    assert _threshold(make_prefs(min_salary=5000, salary_currency="USD", salary_unit="per_month"), RATES) == (60_000, "USD")
    assert _threshold(make_prefs(), RATES)[0] is None


def test_fx_helpers():
    assert fx.to_annual(50, "hour") == 50 * 2080
    assert fx.to_annual(None, "year") is None
    assert fx.convert(100, "USD", "INR", RATES) == pytest.approx(8500)
    assert fx.convert(100, "XYZ", "INR", RATES) is None


@pytest.mark.parametrize("lo,hi,status", [
    (20_000, 30_000, "meets"),     # 17-25.5 L > 10 L
    (5_000, 10_000, "below"),      # 4.25-8.5 L
    (10_000, 20_000, "spans"),     # 8.5-17 L crosses 10 L
])
def test_salary_status_against_threshold(lo, hi, status):
    s = Salary(min=lo, max=hi, currency="USD", period="year", text="", basis="employer listing")
    assert _salary_out(s, 1_000_000, "INR", RATES).status == status


def test_salary_undisclosed_and_up_to_text():
    assert _salary_out(None, 1_000_000, "INR", RATES).status == "undisclosed"
    s = Salary(min=None, max=100, currency="USD", period="hour", text="", basis="employer listing")
    out = _salary_out(s, None, "INR", RATES)
    assert out.text.startswith("up to USD 100 / hour")
    assert "?" not in out.text
    assert out.status == "no_threshold"


def test_resume_validation():
    with pytest.raises(ResumeError):
        load_resume("cv.exe", None, b"data")
    with pytest.raises(ResumeError):
        load_resume("cv.pdf", "application/pdf", b"not a pdf")
    with pytest.raises(ResumeError):
        load_resume("cv.txt", "text/plain", b"too short")
    assert load_resume("cv.pdf", "application/pdf", b"%PDF-1.7 rest").kind == "pdf"
    r = load_resume("cv.txt", "text/plain", ("Python engineer with five years of experience. " * 3).encode())
    assert r.kind == "text" and "Python" in r.text
