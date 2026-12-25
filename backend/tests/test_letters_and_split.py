"""The money split, the letters and the wording promised on screen."""

from __future__ import annotations

import pathlib
import re
import sys
from datetime import date, datetime, timezone

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app import formatting  # noqa: E402
from app.complaint.generator import build_complaints  # noqa: E402
from app.data.samples import SAMPLES, get_sample  # noqa: E402
from app.main import app  # noqa: E402
from app.rules.engine import audit  # noqa: E402
from app.schemas import BillData, Category, CheckStatus, FieldConfidence  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
IDS = [s.id for s in SAMPLES]
URDU_DIGITS = re.compile("[۰-۹٠-٩]")


def letters(sample_id, updates=None, **kw):
    bill = get_sample(sample_id).fields.model_copy(update=updates or {})
    return build_complaints(bill, audit(bill), **kw).complaints


def check(report, check_id):
    return next(c for c in report.checks if c.id == check_id)


# ---------------------------------------------------------------- money
def test_late_sample_splits_into_claim_and_next_bill():
    over = audit(get_sample("late-reading-slab-jump").fields).overcharge
    assert f"{over.total_pkr:,.0f}" == "5,424"
    assert f"{over.next_bill_pkr:,.0f}" == "1,306"
    assert round(over.next_bill_units) == 25


def test_a_long_cycle_alone_is_not_an_overcharge():
    """Extra days with no slab or category problem: nothing to refund."""
    from app.rules import money
    from app.tariff.loader import load_tariff
    tariff = load_tariff()
    bill = BillData(reading_date_previous=date(2026, 11, 1), reading_date_current=date(2026, 12, 5),
                    units_billed=180, category_applied=Category.UNPROTECTED, sanctioned_load_kw=2.0,
                    units_history_last6=[250, 240, 260, 230, 220, 210])
    bill.total_payable = money.compute_bill(180, "unprotected", tariff, money.build_rate_context(bill, tariff)).total
    report = audit(bill)
    assert check(report, "billing_period").status == CheckStatus.FAIL
    assert report.overcharge.total_pkr == 0
    assert report.overcharge.next_bill_pkr > 0
    for c in build_complaints(bill, report).complaints:
        assert "credit" not in c.body and "جمع کیے جائیں" not in c.body


def test_an_unexplained_difference_is_shown_but_not_claimed():
    bill = get_sample("late-reading-slab-jump").fields.model_copy(
        update={"total_payable": 11089.20, "payable_within_due_date": 11089.20})
    over = audit(bill).overcharge
    assert over.total_pkr == pytest.approx(5424.16)
    assert over.unexplained_pkr == pytest.approx(100.0)


# ---------------------------------------------------------------- headline
@pytest.mark.parametrize("sample_id", ["late-reading-slab-jump", "status-downgrade"])
def test_one_late_reading_headline(sample_id):
    report = audit(get_sample(sample_id).fields)
    assert report.headline == "One late meter reading caused 3 problems on this bill"
    assert "3" in report.headline_ur


def test_other_combinations_keep_the_ordinary_headline():
    for sample_id in ("lifeline-over-50", "average-billing-no-snapshot"):
        assert "possible violations found" in audit(get_sample(sample_id).fields).headline


# ---------------------------------------------------------------- last year's units
def test_uncertain_last_year_units_ask_for_confirmation():
    bill = get_sample("clean-protected").fields.model_copy(update={"previous_year_same_month_units": 50})
    unsure = FieldConfidence(values={"previous_year_same_month_units": 0.6})
    asked = check(audit(bill, confidence=unsure), "unusual_spike")
    assert asked.status == CheckStatus.NEEDS_DATA
    assert "confirm" in asked.summary.lower()
    confirmed = audit(bill, confidence=unsure, confirmed=["previous_year_same_month_units"])
    assert check(confirmed, "unusual_spike").status == CheckStatus.WARNING


def test_last_year_units_taken_from_an_unclear_table_are_also_uncertain():
    bill = get_sample("clean-protected").fields.model_copy(update={"previous_year_same_month_units": None})
    report = audit(bill, confidence=FieldConfidence(values={"units_history_12m": 0.6}))
    assert check(report, "unusual_spike").status == CheckStatus.NEEDS_DATA


# ---------------------------------------------------------------- letters
@pytest.mark.parametrize("sample_id", IDS)
def test_sections_are_numbered_without_gaps(sample_id):
    for c in letters(sample_id):
        numbers = [int(n) for n in re.findall(r"^(\d+)\. ", c.body, re.M)]
        assert numbers == list(range(1, len(numbers) + 1)) and len(numbers) >= 5, c.title


@pytest.mark.parametrize("sample_id", IDS)
def test_letters_are_requests_and_about_one_page(sample_id):
    for c in letters(sample_id):
        assert "Ask " not in c.body and "مطالبہ کریں" not in c.body
        assert "[bill]" not in c.body and "[calculation]" not in c.body
        assert len(c.body.split()) < 480, (c.title, len(c.body.split()))


def test_letters_claim_only_the_possible_overcharge():
    for c in letters("late-reading-slab-jump"):
        assert "5,424" in c.body and "1,306" in c.body
        assert "6,730" not in c.body
        if c.lang == "en":
            assert "credit the possible overcharge of Rs 5,424" in c.body
            assert "I am not claiming this amount" in c.body


@pytest.mark.parametrize("sample_id", IDS)
def test_urdu_letter_has_no_english_and_uses_western_digits(sample_id):
    # name, address, reference and meter number stay exactly as printed on the bill
    updates = {"consumer_name": "صارف", "address": "لاہور", "reference_number": "04112510994700",
               "meter_number": "3481907"}
    for c in letters(sample_id, updates):
        if c.lang == "ur":
            leftovers = re.sub(r"279\(I\)/2026", "", c.body)
            assert re.findall(r"[A-Za-z]+", leftovers) == [], c.title
            assert not URDU_DIGITS.search(c.body)
            assert "متعلقہ رقم" in c.body and "شاملِ رقم" not in c.body


def test_urdu_letter_names_categories_and_keeps_searchable_numbers():
    body = next(c.body for c in letters("late-reading-slab-jump", addressee="lesco") if c.lang == "ur")
    assert "محفوظ" in body and "غیر محفوظ" in body
    assert "04112510994700U" in body and "دسمبر 2026" in body


def test_attachments_list_only_what_was_supplied():
    # this sample has a typed meter reading but no photo
    for c in letters("average-billing-no-snapshot"):
        assert "Photo of my meter" not in c.body and "Earlier bills" not in c.body
        assert "میٹر کی تصویر" not in c.body and "پچھلے بل" not in c.body
    for c in letters("average-billing-no-snapshot", meter_photo_supplied=True, earlier_bills_supplied=True):
        if c.lang == "en":
            assert "Photo of my meter" in c.body and "Earlier bills" in c.body
        else:
            assert "میٹر کی تصویر" in c.body and "پچھلے بل" in c.body


def test_lesco_address_and_karachi_date(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):      # 20:30 UTC on the 24th is already the 25th in Lahore
            return datetime(2026, 12, 24, 20, 30, tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(formatting, "datetime", Clock)
    en, ur = letters("late-reading-slab-jump", addressee="lesco")
    assert "22-A, Queen's Road, Lahore" in en.body and "Date: 25 Dec 2026" in en.body
    assert "کوئنز روڈ" in ur.body and "25 دسمبر 2026" in ur.body


def test_masked_letter_does_not_leak_the_name_through_the_signature():
    for c in letters("late-reading-slab-jump", include_personal_details=False,
                     complainant_name="Muhammad Ilyas", complainant_address="House 14, Street 6"):
        assert "Muhammad Ilyas" not in c.body and "House 14" not in c.body


# ---------------------------------------------------------------- screen
@pytest.mark.parametrize("sample_id", IDS)
def test_report_uses_plain_dates_whole_units_and_western_digits(sample_id):
    report = audit(get_sample(sample_id).fields)
    for c in report.checks:
        text = " ".join([c.summary, c.summary_ur, c.remedy, c.remedy_ur] + [e.value for e in c.evidence])
        assert not re.search(r"\d{4}-\d{2}-\d{2}", text), c.id
        assert not re.search(r"\d\.\d+ (units|یونٹس)", text), c.id
        assert not URDU_DIGITS.search(text), c.id
    for line in report.overcharge.corrected_breakdown.lines:
        assert not re.search(r"\d+\.\d+ (units|x Rs)", line.label), line.label


def test_screen_wording():
    js = (ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "without outside AI. Your photo is not saved." in js
    for gone in ("Read on this device", "on this device", "sourceDetail + ')'", "engine_version", "real example"):
        assert gone not in js + html, gone
    assert not URDU_DIGITS.search(js + html)


def test_public_is_identical_to_frontend():
    for name in ("app.js", "index.html", "styles.css"):
        assert (ROOT / "public" / name).read_bytes() == (ROOT / "frontend" / name).read_bytes()


def test_complaint_endpoint_accepts_confirmation_and_attachments():
    from fastapi.testclient import TestClient
    fields = get_sample("average-billing-no-snapshot").fields.model_dump(mode="json")
    r = TestClient(app).post("/api/complaint", json={
        "fields": fields, "confidence": {"values": {"previous_year_same_month_units": 0.6}},
        "confirmed": ["units_billed"], "meter_photo_supplied": True})
    assert r.status_code == 200
    assert "Photo of my meter" in r.json()["complaint"]["complaints"][0]["body"]
    spike = next(c for c in r.json()["report"]["checks"] if c["id"] == "unusual_spike")
    assert spike["status"] == "needs_data"
