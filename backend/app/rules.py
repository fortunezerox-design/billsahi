"""Deterministic NEPRA rule checks. No AI here.

Every number (thresholds, rates, limits) comes from the tariff config file.
Findings are "possible violation" with evidence, never accusations.
"""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.models import BillData

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "tariff_2026.json"

# N/A = the rule could not be checked (missing input or not applicable).
Status = Literal["FLAG", "OK", "WARN", "N/A"]
Config = dict[str, Any]


@lru_cache
def load_config(path: Path = CONFIG_PATH) -> Config:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _cfg(cfg: Config | None) -> Config:
    return cfg if cfg is not None else load_config()


def _result(rule_id: str, title: str, status: Status, evidence: str, basis: str) -> dict:
    return {"rule_id": rule_id, "title": title, "status": status, "evidence": evidence, "basis": basis}


# ---------- helpers ----------

def period_days(bill: BillData) -> int:
    return (bill.reading_date - bill.prev_reading_date).days


def normalized_units(units: float, days: int, cfg: Config) -> float:
    """Units scaled to a standard billing period."""
    std = cfg["billing"]["standard_period_days"]
    return units * std / days if days > 0 else float(units)


def is_residential(bill: BillData, cfg: Config) -> bool:
    code = bill.tariff_category.strip().upper().replace(" ", "")
    return any(code.startswith(p.upper()) for p in cfg["residential"]["category_prefixes"])


def residential_category(units: float, history: list, cfg: Config) -> str:
    """lifeline / protected / normal for a given monthly consumption."""
    res = cfg["residential"]
    if units <= res["lifeline"]["max_units"]:
        return "lifeline"
    prot = res["protected"]
    recent = history[-prot["history_months_required"]:]
    if units <= prot["max_units"] and all(h.units <= prot["max_units"] for h in recent):
        return "protected"
    return "normal"


def energy_cost(units: float, category: str, cfg: Config) -> float:
    sched = cfg["residential"][category]
    slabs = sched["slabs"]
    if not sched["telescopic"]:
        # All units charged at the rate of the slab the consumption falls in.
        for slab in slabs:
            if slab["up_to"] is None or units <= slab["up_to"]:
                return units * slab["rate"]
        return units * slabs[-1]["rate"]
    cost, lower = 0.0, 0.0
    for slab in slabs:
        upper = float("inf") if slab["up_to"] is None else slab["up_to"]
        if units <= lower:
            break
        cost += (min(units, upper) - lower) * slab["rate"]
        lower = upper
    if units > lower:  # beyond the last slab of this schedule
        cost += (units - lower) * slabs[-1]["rate"]
    return cost


def longest_average_run(history: list) -> list[str]:
    """Months of the longest run of consecutive average bills."""
    best: list[str] = []
    run: list[str] = []
    for h in history:
        run = run + [h.month] if h.is_average else []
        if len(run) > len(best):
            best = run
    return best


def slab_thresholds(cfg: Config) -> list[int]:
    res = cfg["residential"]
    ts = {res["lifeline"]["max_units"], res["protected"]["max_units"]}
    ts.update(s["up_to"] for s in res["normal"]["slabs"] if s["up_to"] is not None)
    return sorted(ts)


# ---------- validation ----------

def validate_bill(bill: BillData, cfg: Config | None = None, today: date | None = None) -> list[dict]:
    cfg = _cfg(cfg)
    today = today or date.today()
    out = []

    diff = bill.present_reading - bill.prev_reading
    if diff == bill.units_billed:
        out.append(_result("V1", "Units match meter readings", "OK",
                           f"{bill.present_reading} - {bill.prev_reading} = {diff} units, as billed.",
                           "Arithmetic check"))
    else:
        out.append(_result("V1", "Units match meter readings", "WARN",
                           f"Present {bill.present_reading} - previous {bill.prev_reading} = {diff}, "
                           f"but {bill.units_billed} units billed. Check the extraction or a meter multiplier.",
                           "Arithmetic check"))

    days = period_days(bill)
    max_days = cfg["validation"]["max_plausible_period_days"]
    problems = []
    if days <= 0:
        problems.append("reading date is not after previous reading date")
    elif days > max_days:
        problems.append(f"period of {days} days exceeds plausible {max_days} days")
    if bill.reading_date > today:
        problems.append("reading date is in the future")
    out.append(_result("V2", "Reading dates are sane", "WARN" if problems else "OK",
                       "; ".join(problems) if problems else
                       f"{bill.prev_reading_date} to {bill.reading_date} ({days} days).",
                       "Date sanity check"))
    return out


# ---------- rules ----------

def check_r1_period(bill: BillData, cfg: Config | None = None) -> dict:
    cfg = _cfg(cfg)
    days, max_days = period_days(bill), cfg["billing"]["max_period_days"]
    title = "Billing period length"
    basis = f"Tariff terms: a billing month is {max_days} days or less."
    ev = f"Readings {bill.prev_reading_date} to {bill.reading_date} = {days} days."
    if days <= max_days:
        return _result("R1", title, "OK", ev, basis)
    ev = f"{ev} Exceeds {max_days} days by {days - max_days}."
    # Only a violation with money impact if the extra days change the slab or category.
    if "FLAG" in (check_r2_slab_jump(bill, cfg)["status"], check_r3_protected_lost(bill, cfg)["status"]):
        return _result("R1", title, "FLAG", f"{ev} The extra days push the bill into a higher slab or category.", basis)
    return _result("R1", title, "WARN", f"{ev} No slab or category change, so no money impact found.", basis)


def check_r2_slab_jump(bill: BillData, cfg: Config | None = None) -> dict:
    cfg = _cfg(cfg)
    title = "Slab jump from long billing period"
    std = cfg["billing"]["standard_period_days"]
    basis = f"Slab thresholds apply to a {std}-day month; extra days must not push units into a higher slab."
    if not is_residential(bill, cfg):
        return _result("R2", title, "N/A", f"Tariff '{bill.tariff_category}' is not residential.", basis)
    days = period_days(bill)
    norm = normalized_units(bill.units_billed, days, cfg)
    crossed = [t for t in slab_thresholds(cfg) if norm <= t < bill.units_billed]
    ev = f"{bill.units_billed} units over {days} days = {norm:.1f} units per {std} days."
    if crossed:
        return _result("R2", title, "FLAG", f"{ev} Billed units cross slab threshold(s) {crossed}.", basis)
    return _result("R2", title, "OK", f"{ev} No slab threshold crossed.", basis)


def check_r3_protected_lost(bill: BillData, cfg: Config | None = None) -> dict:
    cfg = _cfg(cfg)
    title = "Protected/lifeline status lost"
    res = cfg["residential"]
    basis = (f"Residential tariff: lifeline up to {res['lifeline']['max_units']} units, protected up to "
             f"{res['protected']['max_units']} units (with {res['protected']['history_months_required']} "
             f"months history at or below that).")
    if not is_residential(bill, cfg):
        return _result("R3", title, "N/A", f"Tariff '{bill.tariff_category}' is not residential.", basis)
    days = period_days(bill)
    norm = normalized_units(bill.units_billed, days, cfg)
    cat_norm = residential_category(norm, bill.history, cfg)
    cat_billed = residential_category(bill.units_billed, bill.history, cfg)
    if cat_norm in ("lifeline", "protected") and cat_billed != cat_norm:
        return _result("R3", title, "FLAG",
                       f"At {norm:.1f} units per standard month the consumer qualifies as {cat_norm}, "
                       f"but {bill.units_billed} units over {days} days places them in {cat_billed}. "
                       f"Losing protected status can also raise future bills.", basis)
    return _result("R3", title, "OK", f"Category {cat_billed} is consistent with normalized consumption.", basis)


def check_r4_snapshot(bill: BillData, cfg: Config | None = None) -> dict:
    cfg = _cfg(cfg)
    title = "Meter reading snapshot"
    basis = "CSM 6.1.3: the bill must carry a snapshot of the meter reading."
    min_conf = cfg["extraction"]["min_snapshot_confidence"]
    if not bill.snapshot_present and bill.field_confidence.get("snapshot_present", 1.0) < min_conf:
        # Low-confidence extraction miss must never become a false violation.
        return _result("R4", title, "WARN", "Snapshot not detected; please confirm.", basis)
    if not bill.snapshot_present:
        return _result("R4", title, "FLAG", "No meter snapshot found on the bill.", basis)
    if bill.snapshot_reading is None:
        return _result("R4", title, "WARN", "Snapshot present but its reading could not be read.", basis)
    if bill.snapshot_reading != bill.present_reading:
        return _result("R4", title, "FLAG",
                       f"Snapshot shows {bill.snapshot_reading}, bill shows present reading "
                       f"{bill.present_reading}.", basis)
    return _result("R4", title, "OK", f"Snapshot matches present reading {bill.present_reading}.", basis)


def check_r5_average_bills(bill: BillData, cfg: Config | None = None) -> dict:
    cfg = _cfg(cfg)
    limit = cfg["rules"]["max_consecutive_average_bills"]
    title = "Repeated average billing"
    basis = f"CSM meter replacement: a defective meter must be replaced; no more than {limit} consecutive average bills."
    best = longest_average_run(bill.history)
    if len(best) > limit:
        return _result("R5", title, "FLAG",
                       f"{len(best)} consecutive average bills: {', '.join(best)}.", basis)
    return _result("R5", title, "OK", f"Longest run of average bills: {len(best)}.", basis)


def check_r6_advance_reading(bill: BillData, cfg: Config | None = None) -> dict:
    title = "Advance (inflated) reading"
    basis = "CSM 6.1: bill on the actual meter reading."
    if bill.user_meter_reading is None:
        return _result("R6", title, "N/A", "No reading from the user's meter provided.", basis)
    if bill.user_meter_reading < bill.present_reading:
        diff = bill.present_reading - bill.user_meter_reading
        return _result("R6", title, "FLAG",
                       f"User's meter shows {bill.user_meter_reading}, lower than billed present reading "
                       f"{bill.present_reading} by {diff} units.", basis)
    return _result("R6", title, "OK",
                   f"User's meter {bill.user_meter_reading} is at or above billed reading {bill.present_reading}.",
                   basis)


def check_r7_yoy_spike(bill: BillData, cfg: Config | None = None) -> dict:
    """Heuristic only: never returns FLAG."""
    cfg = _cfg(cfg)
    ratio_limit = cfg["rules"]["yoy_spike_ratio"]
    title = "Spike versus same month last year"
    basis = f"Heuristic, not a NEPRA rule: more than {ratio_limit}x the same month last year is worth checking."
    year, month = bill.billing_month.split("-")
    last_year = f"{int(year) - 1}-{month}"
    prev = next((h for h in bill.history if h.month == last_year), None)
    if prev is None or prev.units == 0:
        return _result("R7", title, "N/A", f"No usable history for {last_year}.", basis)
    ratio = bill.units_billed / prev.units
    ev = f"{bill.units_billed} units vs {prev.units} in {last_year} ({ratio:.2f}x)."
    return _result("R7", title, "WARN" if ratio > ratio_limit else "OK", ev, basis)


RULES = [
    check_r1_period,
    check_r2_slab_jump,
    check_r3_protected_lost,
    check_r4_snapshot,
    check_r5_average_bills,
    check_r6_advance_reading,
    check_r7_yoy_spike,
]


def run_all_checks(bill: BillData, cfg: Config | None = None) -> list[dict]:
    cfg = _cfg(cfg)
    return validate_bill(bill, cfg) + [rule(bill, cfg) for rule in RULES]


# ---------- overcharge ----------

def estimate_overcharge(bill: BillData, cfg: Config | None = None) -> dict:
    """Energy-charge difference between what was billed and a fair bill.

    Fair bill: removes units from an advance reading (R6) and, if the period is
    longer than allowed, prices normalized monthly units and pro-rates them (R1-R3).
    """
    cfg = _cfg(cfg)
    assumptions = [
        "Energy charge only; taxes, fuel adjustment and fixed charges excluded.",
        f"Rates from config source: {cfg['source']}.",
    ]
    if not is_residential(bill, cfg):
        return {"estimated_overcharge": None, "billed_energy_cost": None, "fair_energy_cost": None,
                "currency": cfg["currency"], "is_illustrative": cfg.get("is_illustrative", False),
                "assumptions": assumptions + [f"Tariff '{bill.tariff_category}' is not residential; not estimated."]}

    advance = 0
    if bill.user_meter_reading is not None and bill.user_meter_reading < bill.present_reading:
        advance = bill.present_reading - bill.user_meter_reading
        assumptions.append(f"Removed {advance} advance-read units.")
    fair_units = max(0, bill.units_billed - advance)

    billed = energy_cost(bill.units_billed, residential_category(bill.units_billed, bill.history, cfg), cfg)

    days = period_days(bill)
    std = cfg["billing"]["standard_period_days"]
    if days > cfg["billing"]["max_period_days"]:
        norm = normalized_units(fair_units, days, cfg)
        fair = energy_cost(norm, residential_category(norm, bill.history, cfg), cfg) * days / std
        assumptions.append(f"Priced {norm:.1f} units per {std} days, pro-rated to {days} days.")
    else:
        fair = energy_cost(fair_units, residential_category(fair_units, bill.history, cfg), cfg)

    return {
        "estimated_overcharge": round(max(0.0, billed - fair), 2),
        "billed_energy_cost": round(billed, 2),
        "fair_energy_cost": round(fair, 2),
        "currency": cfg["currency"],
        "is_illustrative": cfg.get("is_illustrative", False),
        "assumptions": assumptions,
    }
