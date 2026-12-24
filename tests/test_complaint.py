import logging
import re
from datetime import date

from fastapi.testclient import TestClient

from app.complaint import LRI, PDI, RLM, build_complaint
from app.main import app
from conftest import history, long_bill, make_bill

REF = "04 11234 5678901 U"
TODAY = date(2026, 12, 24)
client = TestClient(app)


def flagged_bill():
    # R1, R2, R3, R4, R5 flag; R7 WARNs (210 vs 90 last year).
    return long_bill(units=210, days=35, snapshot_present=False, snapshot_reading=None,
                     history=history(units=90, average_months={"2026-05", "2026-06", "2026-07"}))


def test_english_contains_required_parts(cfg):
    c = build_complaint(flagged_bill(), REF, cfg, TODAY)
    en = c["english"]
    assert c["has_flags"] and c["flag_count"] == 5
    assert en.startswith("To: The Customer Services Manager")
    assert "LESCO" in en and REF in en and "December 2026" in en
    assert en.count("Possible violation:") == 5
    assert "Evidence: No meter snapshot found on the bill." in en
    assert "Rule: CSM 6.1.3" in en
    assert "746.67" in en and "illustrative" in en
    assert "corrected" in en
    assert "escalated to NEPRA" in en
    assert "Spike versus same month last year" not in en  # WARN, not FLAG


def test_urdu_is_rtl_friendly_and_complete(cfg):
    ur = build_complaint(flagged_bill(), REF, cfg, TODAY)["urdu"]
    assert "لیسکو" in ur and "نیپرا" in ur and "دسمبر 2026" in ur
    assert ur.count("ممکنہ خلاف ورزی") >= 5
    assert f"{LRI}{REF}{PDI}" in ur  # reference number isolated left-to-right
    lines = [line for line in ur.split("\n") if line]
    assert all(line.startswith(RLM) for line in lines)
    assert all(LRI not in line or line.count(LRI) == line.count(PDI) for line in lines)
    ur.encode("utf-8")  # valid UTF-8
    assert re.search(r"[\u0600-\u06FF]", ur)


def test_never_says_fraud(cfg):
    c = build_complaint(flagged_bill(), REF, cfg, TODAY)
    for text in (c["english"], c["urdu"]):
        assert "fraud" not in text.lower()
        assert "دھوکہ" not in text and "فراڈ" not in text


def test_advance_reading_and_mismatch_templates(cfg):
    bill = make_bill(snapshot_reading=1120, user_meter_reading=1100)
    c = build_complaint(bill, REF, cfg, TODAY)
    assert c["flag_count"] == 2  # R4 mismatch + R6
    assert "1120" in c["urdu"] and "ایڈوانس" in c["urdu"]


def test_no_flags_no_complaint(cfg):
    c = build_complaint(make_bill(), REF, cfg, TODAY)
    assert not c["has_flags"] and c["english"] is None and c["urdu"] is None


def test_endpoint_uses_typed_reference_and_does_not_log_it(caplog):
    caplog.set_level(logging.DEBUG)
    masked_bill = client.post("/audit", json=flagged_bill().model_dump(mode="json")).json()["bill"]
    r = client.post("/complaint", json={"bill": masked_bill, "reference_no": REF})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert "utf-8" in r.headers["content-type"].lower()
    body = r.json()
    assert REF in body["english"] and body["urdu_dir"] == "rtl"
    assert "نیپرا" in r.content.decode("utf-8")  # raw UTF-8, not \u escapes needed
    assert REF not in caplog.text


def test_endpoint_rejects_short_reference_without_echo():
    r = client.post("/complaint", json={"bill": make_bill().model_dump(mode="json"), "reference_no": "12345"})
    assert r.status_code == 422
    assert "12345" not in r.text
