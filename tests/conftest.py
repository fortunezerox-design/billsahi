from datetime import date, timedelta

import pytest

from app.models import BillData, HistoryEntry

# Fixture tariff with simple made-up rates so expected costs are easy to compute by hand.
TEST_CFG = {
    "source": "TEST FIXTURE",
    "is_illustrative": True,
    "currency": "PKR",
    "billing": {"standard_period_days": 30, "max_period_days": 30},
    "validation": {"max_plausible_period_days": 62},
    "extraction": {"min_snapshot_confidence": 0.7, "min_field_confidence": 0.7},
    "rules": {"max_consecutive_average_bills": 2, "yoy_spike_ratio": 1.5},
    "residential": {
        "category_prefixes": ["A-1", "A1"],
        "lifeline": {"max_units": 50, "telescopic": True, "slabs": [{"up_to": 50, "rate": 1.0}]},
        "protected": {
            "max_units": 200,
            "history_months_required": 6,
            "telescopic": True,
            "slabs": [{"up_to": 100, "rate": 2.0}, {"up_to": 200, "rate": 3.0}],
        },
        "normal": {
            "telescopic": False,
            "slabs": [
                {"up_to": 100, "rate": 4.0},
                {"up_to": 200, "rate": 5.0},
                {"up_to": 300, "rate": 6.0},
                {"up_to": None, "rate": 7.0},
            ],
        },
    },
}

FAKE_NAME = "Test Consumer Zzyzx"


def history(units=140, months=12, average_months=()):
    """12 months 2025-12 .. 2026-11, oldest first."""
    out = []
    for i in range(months):
        y, m = (2025, 12) if i == 0 else (2026, i)
        month = f"{y}-{m:02d}"
        out.append(HistoryEntry(month=month, units=units, is_average=month in average_months))
    return out


def make_bill(**overrides) -> BillData:
    """A clean 30-day bill: 150 units, snapshot matches, normal history."""
    data = dict(
        reference_no="00 00000 0000000 U",
        consumer_name=FAKE_NAME,
        address="House 0, Test Street, Lahore",
        tariff_category="A-1(a)",
        billing_month="2026-12",
        prev_reading_date=date(2026, 11, 1),
        reading_date=date(2026, 12, 1),
        prev_reading=1000,
        present_reading=1150,
        units_billed=150,
        amount_billed=5000.0,
        snapshot_reading=1150,
        snapshot_present=True,
        history=history(),
        user_meter_reading=None,
    )
    data.update(overrides)
    return BillData(**data)


def long_bill(units=210, days=35, **overrides) -> BillData:
    """Bill whose period runs past 30 days."""
    data = dict(
        prev_reading_date=date(2026, 11, 1),
        reading_date=date(2026, 11, 1) + timedelta(days=days),
        present_reading=1000 + units,
        units_billed=units,
        snapshot_reading=1000 + units,
    )
    data.update(overrides)
    return make_bill(**data)


@pytest.fixture
def cfg():
    return TEST_CFG
