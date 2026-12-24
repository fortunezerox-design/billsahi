"""Earlier-bill history strengthening — including the poor-photo rescue.

Regression context: a household supplied an earlier month's bill photo whose
own meter readings could not be read, so its units were None and the whole
bill was rejected with a bare "could not be read". The bill's own printed
12-month history is still valuable evidence and must be folded in, and every
outcome must say plainly why.
"""

from __future__ import annotations

import io
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.history import merge_history  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas import BillData  # noqa: E402

client = TestClient(app)


def test_earlier_bill_units_are_added_as_before():
    current = BillData(billing_month="Dec-2026", units_billed=64,
                       units_history_12m={"Nov-2026": 82})
    earlier = BillData(billing_month="Nov-2026", units_billed=82)
    merged, summary = merge_history(current, [earlier])
    assert summary["bills_counted"] == 1
    assert merged.units_history_12m["Nov-2026"] == 82
    assert summary["detail"][0]["counted"] is True


def test_unreadable_earlier_bill_still_contributes_its_printed_history():
    current = BillData(billing_month="Dec-2026", units_billed=64,
                       units_history_12m={"Nov-2026": 82})
    # the July photo's own readings could not be read (units None), but the
    # bill prints May/June usage in its history table
    earlier = BillData(billing_month="Jul-2026", units_billed=None,
                       units_history_12m={"May-2026": 71, "Jun-2026": 89})
    merged, summary = merge_history(current, [earlier])
    assert summary["bills_counted"] == 1
    assert merged.units_history_12m["May-2026"] == 71
    assert merged.units_history_12m["Jun-2026"] == 89
    assert "printed history filled" in summary["detail"][0]["reason"]


def test_earlier_bill_already_covered_by_current_history_says_so():
    current = BillData(billing_month="Sep-2026", units_billed=180,
                       units_history_12m={"Jul-2026": 76})
    earlier = BillData(billing_month="Jul-2026", units_billed=None,
                       units_history_12m={"Jun-2026": 89})
    merged, summary = merge_history(current, [earlier])
    # June was missing, so the printed history still counts…
    assert summary["bills_counted"] == 1
    assert merged.units_history_12m["Jun-2026"] == 89


def test_earlier_bill_with_nothing_new_says_it_was_already_there():
    current = BillData(billing_month="Sep-2026", units_billed=180,
                       units_history_12m={"Jul-2026": 76})
    earlier = BillData(billing_month="Jul-2026", units_billed=None,
                       units_history_12m={"Jul-2026": 76})
    _merged, summary = merge_history(current, [earlier])
    assert summary["bills_counted"] == 0
    assert "already in the current bill" in summary["detail"][0]["reason"]


def test_later_bill_is_still_rejected_with_a_reason():
    current = BillData(billing_month="Sep-2026", units_billed=180)
    earlier = BillData(billing_month="Dec-2026", units_billed=64,
                       units_history_12m={"Nov-2026": 82})
    merged, summary = merge_history(current, [earlier])
    assert summary["bills_counted"] == 0
    assert "not earlier" in summary["detail"][0]["reason"]
    assert "Nov-2026" not in (merged.units_history_12m or {})


def test_history_endpoint_explains_an_unreadable_earlier_bill():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(buf, "PNG")
    current = {"billing_month": "Dec-2026", "units_billed": 64}
    r = client.post(
        "/api/history",
        data={"current": json.dumps(current)},
        files=[("earlier", ("blank.png", buf.getvalue(), "image/png"))],
    )
    assert r.status_code == 200
    body = r.json()
    assert body["history"]["bills_counted"] == 0
    # the household is told what failed, in words — not left guessing
    assert body["files"][0]["reason"]
    assert "could not be read" in body["files"][0]["reason"]


def test_previous_reading_date_comes_from_the_immediately_preceding_month():
    from datetime import date

    current = BillData(billing_month="Dec-2026", units_billed=64,
                       reading_date_current=date(2026, 12, 13))
    november = BillData(billing_month="Nov-2026", units_billed=82,
                        reading_date_current=date(2026, 11, 14))
    merged, summary = merge_history(current, [november])
    assert merged.reading_date_previous == date(2026, 11, 14)
    assert any("Previous reading date" in n for n in summary["notes"])

    # an older bill's reading date is NOT this bill's previous reading date
    september = BillData(billing_month="Sep-2026", units_billed=180,
                         reading_date_current=date(2026, 9, 16))
    merged2, _summary2 = merge_history(current, [september])
    assert merged2.reading_date_previous is None
