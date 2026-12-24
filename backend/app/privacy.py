"""Mask personal data before anything leaves the server or reaches a log."""

from typing import Any

from pydantic import BaseModel

MASK = "*****"


def mask_reference(ref: str | None) -> str | None:
    """Replace every digit except the last 4 with '*'; keep spaces and letters."""
    if not ref:
        return ref
    digits_seen, total = 0, sum(c.isdigit() for c in ref)
    out = []
    for c in ref:
        if c.isdigit():
            digits_seen += 1
            out.append(c if digits_seen > total - 4 else "*")
        else:
            out.append(c)
    return "".join(out)


def mask_pii(bill: BaseModel | dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the bill with name, address and reference number masked."""
    data = bill.model_dump(mode="json") if isinstance(bill, BaseModel) else dict(bill)
    if data.get("consumer_name"):
        data["consumer_name"] = MASK
    if data.get("address"):
        data["address"] = MASK
    data["reference_no"] = mask_reference(data.get("reference_no"))
    return data
