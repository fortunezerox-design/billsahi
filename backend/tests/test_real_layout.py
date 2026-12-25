"""The newer LESCO grid, as OCR returns it. Names and numbers here are made up."""
from app.extract.parser import parse_bill_text

GRID = """CONSUMER DETAIL
REFERENCE NO | TRANSFORMER | CATEGORY | SAN LOAD 3 | BILL MONTH J
05 11999 1234500U | 06119990000001 | 5 | {month}
NAME & ADDRESS | SUB DIVISION | 2 TARIFF CATEGORY | TARIFF
MODEL TOWN | DOMESTIC | A-1b(03)T
TEST PERSON S/O SAMPLE PERSON | DUE DATE
10-A TEST ROAD LAHORE
METER INFO | PAYABLE WITHIN
MF2 | PREVIOUS READING | PRESENT READING | UNITS | DUE DATE | 5287
{rows}
METER NO: 3-1234567890 | "AMI METER"
Net Electricity Charges | 4,443.35 Adjustments
Taxes | 1 | 843.65
Current Bill | J08 | 5287
Grand Total | =15 | 5287
BILL HISTORY
MONTH | STATUS | UNITS
JUL 25 | JAN 26 | SS | 0 | 851 | 851
OCT 25 | NC | 469 25,348 | 25,348 | APR 26 | 326 17,861 | 17,861
Deferred Amount
"""


def read(rows, month="JUL 2026"):
    return parse_bill_text(GRID.format(rows=rows, month=month))[0]


def test_two_meter_rows_are_added():
    b = read("1 | 2860 | 2935 | 75\n1 | 206 | 207 | 1 | L.P SURCHARGE | 221")
    assert (b.meter_reading_previous, b.meter_reading_current, b.units_billed) == (3066, 3142, 76)


def test_misread_digit_is_repaired_from_printed_units():
    b = read("1 | 2860 | 2935 | 75\n1 | 206 | 203 | 1 | L.P SURCHARGE")
    assert b.units_billed == 76 and b.meter_reading_current == 3142


def test_blank_units_are_zero_not_a_meter_reading():
    b = read("1 | 2935 | 2935 | L.P\n1 | 207 | SURCHARGE | 85 | 169\n207 | PAYABLE")
    assert b.units_billed == 0 and b.meter_reading_previous == 3142


def test_identity_load_total_and_history():
    b = read("1 | 2860 | 2935 | 75")
    assert b.consumer_name == "Test Person S/O Sample Person"
    assert b.sanctioned_load_kw == 5 and b.total_payable == 5287
    assert b.units_history_12m == {"Jan-2026": 0, "Oct-2025": 469, "Apr-2026": 326}


def test_unreadable_meter_table_is_left_blank_not_guessed():
    b = read("smudge | 29 | x")
    assert b.units_billed is None and b.meter_reading_previous is None


def test_reading_picked_up_twice_is_not_counted_as_units():
    b = read("1 | 2935 | 3115 | 180 L.P\n1 | 207 | 207 | 207 | SURCHARGE")
    assert b.units_billed == 180
