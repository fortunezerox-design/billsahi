"""BillSahi — building usage history from earlier bills.

Two of the seven rules need history that a single bill cannot prove on its own:

  * **CSM 4.3.1** — "more than two consecutive estimated bills" cannot be
    established from one bill, however carefully it is read;
  * the **unusual spike** check needs the same month last year.

So a household may hand over two or three earlier bills in the same session. Each
is read the same way as the current one, and whatever can be established is merged
into the current bill's history — with every figure traceable to the bill it came
from, and nothing inferred that the documents do not actually show.

Nothing is fetched from anywhere. The household supplies the bills, they are read
in memory, and they are dropped when the response is sent.
"""

from __future__ import annotations

from typing import Any, Optional

from .formatting import fmt_date
from .schemas import BillData

MONTH_ORDER = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def month_key(label: Optional[str]) -> Optional[tuple[int, int]]:
    """'Dec-2026' -> (2026, 12). Returns None if it cannot be read."""
    if not label:
        return None
    text = str(label).strip().replace("_", "-").replace(" ", "-")
    parts = [p for p in text.split("-") if p]
    if len(parts) >= 2:
        mon = parts[0][:3].title()
        year = parts[-1]
        if mon in MONTH_ORDER and year.isdigit():
            y = int(year)
            return (y + 2000 if y < 100 else y, MONTH_ORDER[mon])
    return None


def month_label(key: tuple[int, int]) -> str:
    inv = {v: k for k, v in MONTH_ORDER.items()}
    return f"{inv[key[1]]}-{key[0]}"


def merge_history(current: BillData, earlier: list[BillData]) -> tuple[BillData, dict[str, Any]]:
    """Fold earlier bills into the current bill's history.

    Returns the updated bill and a plain account of what was found, so the
    household can see exactly what their extra bills contributed.
    """
    history: dict[str, float] = dict(current.units_history_12m or {})
    sources: list[dict[str, Any]] = []
    estimated_flags: dict[tuple[int, int], bool] = {}

    cur_key = month_key(current.billing_month)

    for bill in earlier:
        key = month_key(bill.billing_month)
        if key is None:
            sources.append({
                "billing_month": bill.billing_month,
                "units": bill.units_billed,
                "counted": False,
                "reason": "the billing month could not be read on this bill",
            })
            continue
        if cur_key and key >= cur_key:
            sources.append({
                "billing_month": bill.billing_month, "units": bill.units_billed, "counted": False,
                "reason": "this bill is not earlier than the bill being checked",
            })
            continue
        label = month_label(key)
        existed_before = label in history
        estimated_flags[key] = bill.billing_type in ("estimated", "defective_average")

        added_month = False
        if bill.units_billed is not None:
            history[label] = float(bill.units_billed)
            added_month = True

        # Each bill also prints its own 12-month history. Fold in any months
        # the current bill's history is missing — this rescues an earlier bill
        # whose own meter readings were misread on a poor photo: its month may
        # be lost, but its printed history still strengthens the record.
        filled = 0
        for h_label, h_units in (bill.units_history_12m or {}).items():
            h_key = month_key(h_label)
            if h_key is None or (cur_key and h_key >= cur_key):
                continue
            canonical = month_label(h_key)
            if canonical not in history:
                history[canonical] = float(h_units)
                filled += 1

        if added_month and filled:
            reason = (f"added {label}: {float(bill.units_billed):g} units, and its printed "
                      f"history filled {filled} missing month(s)")
        elif added_month:
            reason = "added to the usage history"
        elif filled:
            reason = (f"its own readings could not be read, but its printed history "
                      f"filled {filled} missing month(s)")
        elif existed_before:
            reason = (f"its readings could not be read, but {label} was already in the "
                      f"current bill's printed history")
        else:
            reason = "the meter readings/units on this bill could not be read"
        sources.append({
            "billing_month": label,
            "units": bill.units_billed,
            "counted": bool(added_month or filled),
            "billing_type": bill.billing_type,
            "history_filled": filled,
            "reason": reason,
        })

    if not sources:
        return current, {"bills_read": 0, "bills_counted": 0, "detail": [], "notes": []}

    updates: dict[str, Any] = {}
    notes: list[str] = []
    if history:
        updates["units_history_12m"] = history
        notes.append(f"Usage history now covers {len(history)} month(s).")

    # consecutive estimated bills, counting back from the bill being checked
    if estimated_flags and cur_key:
        current_estimated = current.billing_type in ("estimated", "defective_average")
        if current_estimated:
            count, key = 1, cur_key
            while True:
                previous = (key[0] - 1, 12) if key[1] == 1 else (key[0], key[1] - 1)
                if estimated_flags.get(previous) is True:
                    count += 1
                    key = previous
                elif previous in estimated_flags:
                    break
                else:
                    break
            existing = current.consecutive_estimated_bills or 0
            if count > existing:
                updates["consecutive_estimated_bills"] = count
                notes.append(
                    f"Counting the bills supplied, this is estimated bill {count} in a row."
                )

    # same month last year, for the spike check
    if cur_key and history:
        target = (cur_key[0] - 1, cur_key[1])
        for label, units in history.items():
            if month_key(label) == target and current.previous_year_same_month_units is None:
                updates["previous_year_same_month_units"] = units
                notes.append(f"Same month last year taken from the bill supplied: {units:g} units.")

    # Previous reading date: the present reading date on the immediately
    # preceding month's bill IS this bill's previous reading date. (Only that
    # exact month qualifies — an older bill's date would be wrong.)
    if cur_key and current.reading_date_previous is None:
        prev_key = (cur_key[0] - 1, 12) if cur_key[1] == 1 else (cur_key[0], cur_key[1] - 1)
        for bill in earlier:
            if month_key(bill.billing_month) == prev_key and bill.reading_date_current is not None:
                updates["reading_date_previous"] = bill.reading_date_current
                notes.append(
                    f"Previous reading date ({fmt_date(bill.reading_date_current)}) taken from "
                    f"the {month_label(prev_key)} bill you supplied."
                )
                break

    merged = current.model_copy(update=updates) if updates else current
    return merged, {
        "bills_read": len(earlier),
        "bills_counted": sum(1 for s in sources if s["counted"]),
        "detail": sources,
        "notes": notes,
        "privacy": "The earlier bills were read in memory and were not stored.",
    }
