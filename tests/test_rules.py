from datetime import date

import pytest

from app import rules
from conftest import FAKE_NAME, history, long_bill, make_bill


# ---------- validation ----------

def test_v1_units_match(cfg):
    assert rules.validate_bill(make_bill(), cfg, today=date(2026, 12, 24))[0]["status"] == "OK"


def test_v1_units_mismatch(cfg):
    r = rules.validate_bill(make_bill(units_billed=180), cfg, today=date(2026, 12, 24))[0]
    assert r["status"] == "WARN" and "180" in r["evidence"]


def test_v2_dates_ok(cfg):
    assert rules.validate_bill(make_bill(), cfg, today=date(2026, 12, 24))[1]["status"] == "OK"


@pytest.mark.parametrize("prev, cur", [
    (date(2026, 12, 1), date(2026, 11, 1)),   # reversed
    (date(2026, 9, 1), date(2026, 12, 1)),    # implausibly long
    (date(2027, 1, 1), date(2027, 2, 1)),     # future
])
def test_v2_dates_bad(cfg, prev, cur):
    bill = make_bill(prev_reading_date=prev, reading_date=cur)
    assert rules.validate_bill(bill, cfg, today=date(2026, 12, 24))[1]["status"] == "WARN"


# ---------- R1 ----------

def test_r1_30_days_ok(cfg):
    assert rules.check_r1_period(make_bill(), cfg)["status"] == "OK"


def test_r1_31_days_no_money_impact_warns(cfg):
    r = rules.check_r1_period(long_bill(units=150, days=31), cfg)  # 145/30d, no slab crossed
    assert r["status"] == "WARN" and "31 days" in r["evidence"]


def test_r1_long_period_with_slab_jump_flags(cfg):
    r = rules.check_r1_period(long_bill(units=210, days=35), cfg)  # R2 and R3 flag
    assert r["status"] == "FLAG" and "35 days" in r["evidence"]


def test_r1_long_period_non_residential_warns(cfg):
    r = rules.check_r1_period(long_bill(units=210, days=35, tariff_category="B-1"), cfg)
    assert r["status"] == "WARN"


# ---------- R2 ----------

def test_r2_long_period_crosses_slab(cfg):
    r = rules.check_r2_slab_jump(long_bill(units=210, days=35), cfg)  # 180/30d
    assert r["status"] == "FLAG" and "200" in r["evidence"]


def test_r2_30_days_no_jump(cfg):
    assert rules.check_r2_slab_jump(long_bill(units=210, days=30), cfg)["status"] == "OK"


def test_r2_long_period_no_threshold_crossed(cfg):
    assert rules.check_r2_slab_jump(long_bill(units=150, days=35), cfg)["status"] == "OK"  # 128.6/30d


def test_r2_non_residential_na(cfg):
    assert rules.check_r2_slab_jump(long_bill(tariff_category="B-1"), cfg)["status"] == "N/A"


# ---------- R3 ----------

def test_r3_protected_lost(cfg):
    r = rules.check_r3_protected_lost(long_bill(units=210, days=35), cfg)
    assert r["status"] == "FLAG" and "protected" in r["evidence"]


def test_r3_lifeline_lost(cfg):
    r = rules.check_r3_protected_lost(long_bill(units=55, days=35, history=history(units=40)), cfg)
    assert r["status"] == "FLAG" and "lifeline" in r["evidence"]


def test_r3_not_protected_anyway(cfg):
    # A recent month above 200 units means no protected status to lose.
    bill = long_bill(units=210, days=35, history=history(units=250))
    assert rules.check_r3_protected_lost(bill, cfg)["status"] == "OK"


def test_r3_normal_30_day_bill_ok(cfg):
    assert rules.check_r3_protected_lost(make_bill(), cfg)["status"] == "OK"


# ---------- R4 ----------

def test_r4_snapshot_matches(cfg):
    assert rules.check_r4_snapshot(make_bill(), cfg)["status"] == "OK"


def test_r4_snapshot_missing(cfg):
    bill = make_bill(snapshot_present=False, snapshot_reading=None)
    assert rules.check_r4_snapshot(bill, cfg)["status"] == "FLAG"


def test_r4_snapshot_missing_low_confidence_warns(cfg):
    bill = make_bill(snapshot_present=False, snapshot_reading=None,
                     field_confidence={"snapshot_present": 0.5})
    r = rules.check_r4_snapshot(bill, cfg)
    assert r["status"] == "WARN" and r["evidence"] == "Snapshot not detected; please confirm."


def test_r4_snapshot_missing_high_confidence_flags(cfg):
    bill = make_bill(snapshot_present=False, snapshot_reading=None,
                     field_confidence={"snapshot_present": 0.9})
    assert rules.check_r4_snapshot(bill, cfg)["status"] == "FLAG"


def test_r4_snapshot_mismatch(cfg):
    r = rules.check_r4_snapshot(make_bill(snapshot_reading=1120), cfg)
    assert r["status"] == "FLAG" and "1120" in r["evidence"]


def test_r4_snapshot_unreadable(cfg):
    assert rules.check_r4_snapshot(make_bill(snapshot_reading=None), cfg)["status"] == "WARN"


# ---------- R5 ----------

def test_r5_two_consecutive_ok(cfg):
    bill = make_bill(history=history(average_months={"2026-05", "2026-06"}))
    assert rules.check_r5_average_bills(bill, cfg)["status"] == "OK"


def test_r5_three_consecutive_flag(cfg):
    bill = make_bill(history=history(average_months={"2026-05", "2026-06", "2026-07"}))
    r = rules.check_r5_average_bills(bill, cfg)
    assert r["status"] == "FLAG" and "2026-07" in r["evidence"]


def test_r5_three_non_consecutive_ok(cfg):
    bill = make_bill(history=history(average_months={"2026-02", "2026-05", "2026-08"}))
    assert rules.check_r5_average_bills(bill, cfg)["status"] == "OK"


# ---------- R6 ----------

def test_r6_no_user_reading(cfg):
    assert rules.check_r6_advance_reading(make_bill(), cfg)["status"] == "N/A"


def test_r6_user_reading_ahead_ok(cfg):
    assert rules.check_r6_advance_reading(make_bill(user_meter_reading=1160), cfg)["status"] == "OK"


def test_r6_advance_reading_flag(cfg):
    r = rules.check_r6_advance_reading(make_bill(user_meter_reading=1120), cfg)
    assert r["status"] == "FLAG" and "30 units" in r["evidence"]


# ---------- R7 ----------

def test_r7_spike_warns_never_flags(cfg):
    bill = make_bill(history=history(units=90))  # 150 / 90 = 1.67x
    assert rules.check_r7_yoy_spike(bill, cfg)["status"] == "WARN"


def test_r7_within_ratio_ok(cfg):
    assert rules.check_r7_yoy_spike(make_bill(), cfg)["status"] == "OK"  # 150 / 140


def test_r7_no_last_year_na(cfg):
    assert rules.check_r7_yoy_spike(make_bill(history=[]), cfg)["status"] == "N/A"


# ---------- overcharge ----------

def test_overcharge_clean_bill_zero(cfg):
    assert rules.estimate_overcharge(make_bill(), cfg)["estimated_overcharge"] == 0


def test_overcharge_long_period(cfg):
    # Billed: 210 units normal, non-telescopic 6.0 -> 1260.
    # Fair: 180 units/30d protected = 100*2 + 80*3 = 440, x 35/30 = 513.33.
    r = rules.estimate_overcharge(long_bill(units=210, days=35), cfg)
    assert r["billed_energy_cost"] == 1260
    assert r["fair_energy_cost"] == 513.33
    assert r["estimated_overcharge"] == 746.67


def test_overcharge_advance_reading(cfg):
    # Billed 150 protected = 200 + 150 = 350. Fair 120 protected = 200 + 60 = 260.
    r = rules.estimate_overcharge(make_bill(user_meter_reading=1120), cfg)
    assert r["estimated_overcharge"] == 90


def test_overcharge_non_residential(cfg):
    assert rules.estimate_overcharge(make_bill(tariff_category="B-1"), cfg)["estimated_overcharge"] is None


# ---------- whole engine ----------

def test_run_all_checks_shape_and_wording(cfg):
    bill = long_bill(units=210, days=35, snapshot_present=False, user_meter_reading=1100,
                     history=history(average_months={"2026-05", "2026-06", "2026-07"}))
    results = rules.run_all_checks(bill, cfg)
    assert [r["rule_id"] for r in results] == ["V1", "V2", "R1", "R2", "R3", "R4", "R5", "R6", "R7"]
    for r in results:
        assert set(r) == {"rule_id", "title", "status", "evidence", "basis"}
        assert r["status"] in {"FLAG", "OK", "WARN", "N/A"}
        text = (r["title"] + r["evidence"] + r["basis"]).lower()
        assert "fraud" not in text
        assert FAKE_NAME.lower() not in text  # no personal data in evidence
