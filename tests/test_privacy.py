from app.privacy import mask_pii, mask_reference
from conftest import make_bill


def test_mask_reference_keeps_last_four_digits():
    assert mask_reference("00 11111 2222222 U") == "** ***** ***2222 U"


def test_mask_reference_is_idempotent():
    once = mask_reference("00 11111 2222222 U")
    assert mask_reference(once) == once


def test_mask_pii_masks_name_and_address():
    masked = mask_pii(make_bill())
    assert masked["consumer_name"] == "*****"
    assert masked["address"] == "*****"
    assert masked["reference_no"].endswith("0000 U")
    assert masked["units_billed"] == 150  # non-PII untouched


def test_mask_pii_handles_missing_values():
    masked = mask_pii({"consumer_name": None, "address": None, "reference_no": None})
    assert masked == {"consumer_name": None, "address": None, "reference_no": None}
