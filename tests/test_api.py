import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import extract as extract_mod
from app.main import app
from conftest import FAKE_NAME, make_bill

client = TestClient(app)
DEMO_DIR = Path(__file__).resolve().parents[1] / "samples" / "demo"


def upload(name="bill.jpg", mime="image/jpeg"):
    return client.post("/extract", files={"file": (name, b"fake-bytes", mime)})


# ---------- demo mode ----------

@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "true")


def test_extract_demo_picks_file_by_name_and_masks(demo):
    body = upload("demo_long_period.jpg").json()
    assert body["ok"] and body["demo_mode"] and body["complete"]
    bill = body["bill"]
    assert bill["units_billed"] == 210
    assert bill["consumer_name"] == "*****" and bill["address"] == "*****"
    assert bill["reference_no"] == "** ***** ***2222 U"
    assert "DEMO CONSUMER ONE" not in json.dumps(body)
    assert body["needs_confirmation"] == ["address"]  # confidence 0.6


def test_extract_demo_falls_back_to_first_file(demo):
    body = upload("anything.png", "image/png").json()
    assert body["ok"] and body["bill"]["units_billed"] == 145  # demo_average_billing sorts first


def test_demo_bills_audit_end_to_end(demo):
    for path in DEMO_DIR.glob("*.json"):
        bill = upload(path.stem + ".jpg").json()["bill"]
        r = client.post("/audit", json=bill)
        assert r.status_code == 200, path.name
        has_flag = any(x["status"] == "FLAG" for x in r.json()["results"])
        assert has_flag == (path.stem != "demo_clean"), path.name


def test_demo_clean_every_check_ok(demo):
    body = upload("demo_clean.jpg").json()
    assert body["ok"] and body["needs_confirmation"] == []
    audit = client.post("/audit", json=body["bill"]).json()
    assert {x["rule_id"]: x["status"] for x in audit["results"]} == {
        k: "OK" for k in ["V1", "V2", "R1", "R2", "R3", "R4", "R5", "R6", "R7"]
    }
    assert audit["overcharge"]["estimated_overcharge"] == 0


def test_demo_long_period_flags_expected_rules(demo):
    bill = upload("demo_long_period.jpg").json()["bill"]
    statuses = {x["rule_id"]: x["status"] for x in client.post("/audit", json=bill).json()["results"]}
    assert statuses["R1"] == statuses["R2"] == statuses["R3"] == statuses["R4"] == "FLAG"


def test_demo_average_billing_expected_rules(demo):
    bill = upload("demo_average_billing.jpg").json()["bill"]
    body = client.post("/audit", json=bill).json()
    statuses = {x["rule_id"]: x["status"] for x in body["results"]}
    assert statuses["R5"] == "FLAG"
    assert statuses["R4"] == "WARN"  # snapshot confidence 0.5
    assert statuses["R7"] == "WARN"
    assert "present_reading" in body["needs_confirmation"]


# ---------- /audit ----------

def test_audit_masks_and_returns_results():
    payload = make_bill(field_confidence={"units_billed": 0.5}).model_dump(mode="json")
    body = client.post("/audit", json=payload).json()
    assert body["bill"]["consumer_name"] == "*****"
    assert len(body["results"]) == 9
    assert body["overcharge"]["estimated_overcharge"] == 0
    assert body["needs_confirmation"] == ["units_billed"]
    assert FAKE_NAME not in json.dumps(body)


def test_audit_validation_error_does_not_echo_pii():
    payload = make_bill().model_dump(mode="json")
    payload["units_billed"] = "not a number"
    r = client.post("/audit", json=payload)
    assert r.status_code == 422
    assert FAKE_NAME not in r.text
    assert r.json()["detail"][0]["field"] == "units_billed"


# ---------- live extraction path (API mocked) ----------

def demo_draft():
    data = json.loads((DEMO_DIR / "demo_long_period.json").read_text(encoding="utf-8"))
    return extract_mod.ExtractedBill.model_validate(data)


class FakeClient:
    def __init__(self, responses):
        self.calls = 0
        self.responses = responses
        self.messages = self

    def parse(self, **kwargs):
        assert kwargs["model"] == "claude-haiku-5-5"
        r = self.responses[self.calls]
        self.calls += 1
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "false")

    def install(responses):
        fake = FakeClient(responses)
        monkeypatch.setattr(extract_mod.anthropic, "Anthropic", lambda: fake)
        return fake
    return install


def ok_response(draft):
    return SimpleNamespace(stop_reason="end_turn", parsed_output=draft)


def test_live_success(live):
    fake = live([ok_response(demo_draft())])
    result = extract_mod.extract_bill(b"x", "image/jpeg")
    assert result.ok and result.complete and fake.calls == 1


def test_live_retries_once_then_succeeds(live):
    fake = live([json.JSONDecodeError("bad", "", 0), ok_response(demo_draft())])
    assert extract_mod.extract_bill(b"x", "application/pdf").ok and fake.calls == 2


def test_live_fails_twice_asks_manual_entry(live):
    bad = SimpleNamespace(stop_reason="max_tokens", parsed_output=None)
    fake = live([bad, bad])
    result = extract_mod.extract_bill(b"x", "image/png")
    assert not result.ok and fake.calls == 2
    assert result.error == extract_mod.MANUAL_ENTRY_MESSAGE


def test_live_unreadable_fields_marked_missing(live):
    draft = demo_draft().model_copy(update={"units_billed": None, "snapshot_present": None})
    live([ok_response(draft)])
    result = extract_mod.extract_bill(b"x", "image/jpeg")
    assert result.ok and not result.complete
    assert result.missing_fields == ["snapshot_present", "units_billed"]


def not_lesco_draft():
    draft = demo_draft().model_copy(update={"is_lesco_bill": False, "document_type": "other bill"})
    return draft


def test_live_not_lesco_rejected_without_fields(live):
    fake = live([ok_response(not_lesco_draft())])
    result = extract_mod.extract_bill(b"x", "image/jpeg")
    assert not result.ok and result.bill is None
    assert result.error == extract_mod.NOT_LESCO_MESSAGE
    assert fake.calls == 1  # a valid "not a bill" answer is not retried


def test_extract_endpoint_not_lesco_returns_no_fields(live):
    live([ok_response(not_lesco_draft())])
    body = upload("screenshot.png", "image/png").json()
    assert body == {"ok": False, "demo_mode": False, "error": extract_mod.NOT_LESCO_MESSAGE}


def test_lesco_bill_does_not_leak_classification_fields(live):
    live([ok_response(demo_draft())])
    body = upload().json()
    assert body["ok"]
    assert "is_lesco_bill" not in body["bill"] and "document_type" not in body["bill"]


def test_unsupported_mime_rejected(live):
    fake = live([])
    result = extract_mod.extract_bill(b"x", "text/plain")
    assert not result.ok and fake.calls == 0
