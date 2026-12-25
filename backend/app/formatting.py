"""How dates, months, units and money are written for people (screen and letters)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional

# Asia/Karachi is UTC+5 all year. A fixed offset avoids needing the tz database on Windows.
KARACHI = timezone(timedelta(hours=5), "Asia/Karachi")

MONTHS_UR = {
    "jan": "جنوری", "feb": "فروری", "mar": "مارچ", "apr": "اپریل", "may": "مئی", "jun": "جون",
    "jul": "جولائی", "aug": "اگست", "sep": "ستمبر", "oct": "اکتوبر", "nov": "نومبر", "dec": "دسمبر",
}


def today_karachi() -> date:
    return datetime.now(KARACHI).date()


def fmt_date(d: date) -> str:
    return f"{d.day} {d:%b} {d.year}"


def fmt_date_ur(d: date) -> str:
    return f"{d.day} {list(MONTHS_UR.values())[d.month - 1]} {d.year}"


def month_ur(label: Optional[str]) -> str:
    """'Dec-2026' -> 'دسمبر 2026'. Anything unrecognised is returned as printed."""
    parts = str(label or "").replace("_", "-").replace(" ", "-").split("-")
    if len(parts) == 2 and parts[0][:3].lower() in MONTHS_UR:
        return f"{MONTHS_UR[parts[0][:3].lower()]} {parts[1]}"
    return label or ""


def whole(v: Optional[float]) -> str:
    """Units and meter readings: whole numbers, no separators."""
    return "—" if v is None else f"{float(v):.0f}"


def rs(v: float) -> str:
    return f"Rs {v:,.0f}"


def rs2(v: float) -> str:
    return f"Rs {v:,.2f}"


def rs_ur(v: float) -> str:
    return f"{v:,.0f} روپے"


def rs2_ur(v: float) -> str:
    return f"{v:,.2f} روپے"
