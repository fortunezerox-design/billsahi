from datetime import date

from pydantic import BaseModel, Field

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"  # "YYYY-MM"


class HistoryEntry(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)
    units: int = Field(ge=0)
    is_average: bool = False


class BillData(BaseModel):
    """Fields extracted from one bill. Held in memory only, never persisted.

    consumer_name, address and reference_no are personal data: never log them
    and never put them in rule evidence.
    """

    reference_no: str
    consumer_name: str
    address: str
    tariff_category: str
    billing_month: str = Field(pattern=MONTH_PATTERN)
    prev_reading_date: date
    reading_date: date
    prev_reading: int = Field(ge=0)
    present_reading: int = Field(ge=0)
    units_billed: int = Field(ge=0)
    amount_billed: float = Field(ge=0)
    snapshot_reading: int | None = None
    snapshot_present: bool = False
    # Oldest first, newest last.
    history: list[HistoryEntry] = Field(default_factory=list)
    user_meter_reading: int | None = None
    # Field name -> extraction confidence in [0, 1].
    field_confidence: dict[str, float] = Field(default_factory=dict)
