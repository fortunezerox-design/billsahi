"""Extraction quality — the difference between reading our own samples and reading a real bill.

These tests encode the failures that were actually found while building this:
OCR scrambling columns, mangling numbers, and a reconstruction that did not
reproduce the bill it was supposed to explain.
"""

from __future__ import annotations

import pathlib
import sys
from datetime import date

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app.data.samples import SAMPLES, get_sample  # noqa: E402
from app.extract.parser import _num, parse_bill_text  # noqa: E402
from app.extract.validate import validate_extraction  # noqa: E402
from app.history import merge_history, month_key  # noqa: E402
from app.reference import decode_reference  # noqa: E402
from app.rules.engine import audit  # noqa: E402
from app.schemas import BillData, Category, CheckStatus, FieldConfidence  # noqa: E402

SAMPLE_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "static" / "samples"


# ---------------------------------------------------------------- numbers OCR has mangled
@pytest.mark.parametrize("raw,expected", [
    ("3.,768.89", 3768.89),      # OCR inserts a stray dot after the comma
    ("1,639.45", 1639.45),
    ("Rs 10,989.20", 10989.2),
    ("3.768.89", 3768.89),
    ("18420", 18420.0),
    ("1O,4S2", 10452.0),        # letters OCR confuses with digits
])
def test_numbers_survive_ocr_damage(raw, expected):
    assert _num(raw) == pytest.approx(expected)


def test_month_names_are_never_repaired_into_digits():
    """'NOV' must never become 'N0V' — that destroyed real dates once."""
    bill, _, _ = parse_bill_text("READING DATE 12-NOV-2026\nUNITS CONSUMED 100")
    assert bill.reading_date_current == date(2026, 11, 12)


# ---------------------------------------------------------------- awkward real-world layouts
NEXT_LINE_BILL = """LAHORE ELECTRIC SUPPLY COMPANY
CONSUMER NAME
MUHAMMAD ISHAQ
ADDRESS
73-B GOR 3 SHADMAN LAHORE
REFERENCE NO
10 11251 0994700 U
CONSUMER ID
3368101
SUB DIVISION
ICHRA
TARIFF
A-1a(01)
SANCTIONED LOAD
1.00 KW single phase
CATEGORY
PROTECTED
BILLING MONTH
DEC-2026
PREVIOUS READING
18420
PRESENT READING
18632
UNITS CONSUMED
212
PREVIOUS READING DATE
12-NOV-2026
READING DATE
16-DEC-2026
READING TYPE
ACTUAL
TOTAL PAYABLE WITHIN DUE DATE
Rs 10,989.20"""


def test_a_bill_whose_values_sit_on_the_next_line_is_read_completely():
    bill, confidence, warnings = parse_bill_text(NEXT_LINE_BILL)
    bill, confidence, vwarnings, _ = validate_extraction(bill, confidence)
    assert bill.reference_number == "10112510994700U"
    assert bill.consumer_id == "3368101"
    assert bill.sub_division == "Ichra"
    assert bill.connection_class == "urban"
    assert bill.consumer_name == "Muhammad Ishaq"
    assert bill.meter_reading_previous == 18420
    assert bill.meter_reading_current == 18632
    assert bill.units_billed == 212
    assert bill.reading_date_previous == date(2026, 11, 12)
    assert bill.reading_date_current == date(2026, 12, 16)
    assert bill.total_payable == pytest.approx(10989.20)
    assert vwarnings == []


def test_a_money_label_followed_by_more_words_is_still_read():
    bill, _, _ = parse_bill_text("TOTAL PAYABLE WITHIN DUE DATE\nRs 3,077.44")
    assert bill.total_payable == pytest.approx(3077.44)


def test_the_word_electricity_in_the_header_is_not_read_as_the_duty():
    bill, _, _ = parse_bill_text("Electricity Bill | Govt. of the Punjab\nELECTRICITY DUTY\n34.35\nUNITS CONSUMED 100")
    assert bill.electricity_duty == pytest.approx(34.35)


def test_a_meter_number_is_never_read_as_the_fuel_adjustment():
    """OCR scrambles columns; the gap between a label and its amount must stay tight."""
    text = "FUEL ADJUSTMENT\nMETER LES5530118\n650.30\nUNITS CONSUMED 145"
    bill, _, _ = parse_bill_text(text)
    assert bill.adjustments_total == pytest.approx(650.30)


# ---------------------------------------------------------------- the validator earns its keep
def test_validator_flags_a_present_reading_below_the_previous_one():
    bill = BillData(meter_reading_previous=18000, meter_reading_current=17000)
    _, _, warnings, _ = validate_extraction(bill, FieldConfidence(values={}))
    assert any("lower than the previous reading" in w for w in warnings)


def test_validator_derives_units_from_two_readings_when_the_units_are_unreadable():
    bill = BillData(meter_reading_previous=18420, meter_reading_current=18632)
    fixed, conf, _, derived = validate_extraction(bill, FieldConfidence(values={}))
    assert fixed.units_billed == 212
    assert conf.values["units_billed"] == 0.7          # derived, so less certain than printed
    assert derived


def test_validator_flags_a_reference_number_of_the_wrong_length():
    bill = BillData(reference_number="0412345679307")   # 13 digits
    _, conf, warnings, _ = validate_extraction(bill, FieldConfidence(values={"reference_number": 0.95}))
    assert any("14" in w for w in warnings)
    assert conf.values["reference_number"] < 0.75


def test_validator_flags_dates_that_run_backwards():
    bill = BillData(reading_date_previous=date(2026, 12, 16), reading_date_current=date(2026, 11, 12))
    _, _, warnings, _ = validate_extraction(bill, FieldConfidence(values={}))
    assert any("wrong way round" in w for w in warnings)


def test_validator_flags_an_implausible_amount():
    bill = BillData(total_payable=99_000_000)
    _, conf, warnings, _ = validate_extraction(bill, FieldConfidence(values={"total_payable": 0.95}))
    assert any("not a believable amount" in w for w in warnings)
    assert conf.values["total_payable"] < 0.75


def test_a_genuine_reading_discrepancy_is_flagged_but_not_dismissed():
    """Units that disagree with the readings may be the very error we are looking for."""
    bill = BillData(meter_reading_previous=6000, meter_reading_current=6130, units_billed=205)
    _, conf, warnings, _ = validate_extraction(bill, FieldConfidence(values={"units_billed": 0.95}))
    assert any("may be exactly what is wrong with the bill" in w for w in warnings)
    assert conf.values["units_billed"] <= 0.6            # lowered, so the household confirms it


# ---------------------------------------------------------------- the reconstruction guard
def test_no_rupees_are_claimed_when_the_bill_cannot_be_reproduced():
    """A phantom overcharge on a correct bill is the worst bug this tool could have."""
    sample = get_sample("clean-protected")
    # a misread duty figure once produced Rs 40 of 'overcharge' on a perfectly correct bill
    damaged = sample.fields.model_copy(update={"electricity_duty": 1.0, "gst": None, "ptv_fee": None,
                                              "energy_charges": 1639.45})
    report = audit(damaged)
    assert report.overcharge.total_pkr == 0
    assert report.verdict.value != "violation_found"


def test_the_guard_says_why_in_plain_language():
    sample = get_sample("clean-protected")
    damaged = sample.fields.model_copy(update={"electricity_duty": 1.0, "gst": None, "ptv_fee": None,
                                              "energy_charges": 1639.45})
    report = audit(damaged)
    assert "does not reproduce the bill itself" in report.overcharge.basis
    assert report.overcharge.confidence == "low"


def test_a_correctly_read_bill_still_produces_a_real_claim():
    report = audit(get_sample("late-reading-slab-jump").fields)
    assert report.overcharge.total_pkr > 5000


# ---------------------------------------------------------------- reference numbers
def test_reference_number_decoding_reports_only_what_is_verified():
    d = decode_reference("10112510994700 U")
    assert d["valid_format"] is True
    assert d["connection_class"] == "urban"
    assert d["internal_breakdown"]["verified"] is False
    assert "disagree" in d["internal_breakdown"]["note"]


def test_rural_connections_are_recognised():
    assert decode_reference("07112410018447R")["connection_class"] == "rural"


def test_reference_decode_never_invents_a_subdivision_name():
    d = decode_reference("10112510994700U")
    assert "sub_division" not in d or d.get("sub_division") is None


# ---------------------------------------------------------------- multi-bill history
def test_earlier_bills_establish_consecutive_estimated_billing():
    current = BillData(billing_month="Dec-2026", units_billed=178, billing_type="estimated")
    earlier = [BillData(billing_month="Nov-2026", units_billed=103, billing_type="estimated"),
               BillData(billing_month="Oct-2026", units_billed=98, billing_type="estimated")]
    merged, summary = merge_history(current, earlier)
    assert merged.consecutive_estimated_bills == 3
    assert summary["bills_counted"] == 2


def test_earlier_bills_fill_in_the_same_month_last_year():
    current = BillData(billing_month="Dec-2026", units_billed=178)
    merged, _ = merge_history(current, [BillData(billing_month="Dec-2025", units_billed=104)])
    assert merged.previous_year_same_month_units == 104


def test_a_bill_that_is_not_earlier_is_refused_with_a_reason():
    current = BillData(billing_month="Dec-2026", units_billed=178)
    _, summary = merge_history(current, [BillData(billing_month="Jan-2027", units_billed=100)])
    assert summary["bills_counted"] == 0
    assert "not earlier" in summary["detail"][0]["reason"]


def test_unreadable_earlier_bill_is_reported_not_guessed():
    current = BillData(billing_month="Dec-2026", units_billed=178)
    _, summary = merge_history(current, [BillData()])
    assert summary["bills_counted"] == 0
    assert "could not be read" in summary["detail"][0]["reason"]


def test_month_keys_parse_the_formats_bills_actually_print():
    assert month_key("Dec-2026") == (2026, 12)
    assert month_key("DEC-26") == (2026, 12)
    assert month_key("nonsense") is None


# ---------------------------------------------------------------- the whole pipeline, both ways in
@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.id)
def test_pdf_and_photo_produce_the_same_verdict_and_the_same_rupees(sample):
    """The heart of 'make the extraction correct': the route in must not change the answer."""
    pdf_path = SAMPLE_DIR / sample.filename
    png_path = pdf_path.with_suffix(".png")
    if not pdf_path.exists() or not png_path.exists():
        pytest.skip("run scripts/make_sample_bills.py first")
    from app.extract.service import extract_from_upload
    from_pdf = audit(extract_from_upload(pdf_path.name, pdf_path.read_bytes(), try_claude=False).fields)
    from_png = audit(extract_from_upload(png_path.name, png_path.read_bytes(), try_claude=False).fields)
    assert from_png.verdict == from_pdf.verdict
    assert abs(from_png.overcharge.total_pkr - from_pdf.overcharge.total_pkr) < 0.01
    assert from_png.overcharge.total_pkr == pytest.approx(from_pdf.overcharge.total_pkr, abs=0.01)


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.id)
def test_the_reconstruction_reproduces_every_sample_bill_as_issued(sample):
    from app.rules import money
    from app.rules.engine import _applied_category
    from app.tariff.loader import load_tariff
    tariff = load_tariff()
    bill = sample.fields
    category, _ = _applied_category(bill, tariff)
    ctx = money.build_rate_context(bill, tariff)
    rebuilt = money.compute_bill(float(bill.units_billed), category, tariff, ctx).total
    assert rebuilt == pytest.approx(bill.total_payable, abs=0.5)


def test_the_correct_bill_is_still_called_correct_when_read_from_a_photo():
    png = SAMPLE_DIR / "sample_clean_protected.png"
    if not png.exists():
        pytest.skip("run scripts/make_sample_bills.py first")
    from app.extract.service import extract_from_upload
    report = audit(extract_from_upload(png.name, png.read_bytes(), try_claude=False).fields)
    assert report.verdict.value == "no_violation_found"
    assert report.overcharge.total_pkr == 0


# ---------------------------------------------------------------- scanned (image-only) PDFs
def _scanned_pdf_bytes(png_path) -> bytes:
    """A PDF with no text layer at all — the page is one image, like a scan."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.open(png_path).convert("RGB").save(buf, "PDF", resolution=200.0)
    return buf.getvalue()


def test_a_scanned_pdf_with_no_text_layer_is_read_by_ocr():
    """Regression: a scanned bill used to be refused with 'no text layer'.

    The pages are now rendered and OCR-read, so a scan and a text PDF of the
    same bill produce the same fields. (This also guards the ExtractionResult
    source literal, which must accept 'pdf_ocr'.)"""
    from app.extract.ocr import ocr_available
    from app.extract.service import extract_from_upload

    png = SAMPLE_DIR / "sample_clean_protected.png"
    if not png.exists():
        pytest.skip("run scripts/make_sample_bills.py first")
    if not ocr_available():
        pytest.skip("local OCR not installed")

    result = extract_from_upload("scanned-bill.pdf", _scanned_pdf_bytes(png), try_claude=False)
    assert result.source == "pdf_ocr"
    assert result.fields.units_billed == 145
    assert result.fields.total_payable == pytest.approx(3077.44)
    report = audit(result.fields)
    assert report.verdict.value == "no_violation_found"
    assert report.overcharge.total_pkr == 0


def test_embedded_images_are_used_when_no_pdf_renderer_is_installed(monkeypatch):
    from app.extract import ocr

    png = SAMPLE_DIR / "sample_clean_protected.png"
    if not png.exists():
        pytest.skip("run scripts/make_sample_bills.py first")

    def _no_renderer(content, max_pages=3, zoom=2.5):
        raise RuntimeError("renderer unavailable")

    monkeypatch.setattr(ocr, "render_pdf_pages_to_images", _no_renderer)
    images = ocr.pdf_pages_to_images(_scanned_pdf_bytes(png))
    assert images
    assert images[0].width >= 300


# ---------------------------------------------------------------- a real PITC-style bill layout
# Wide tables: a header strip (connection date / load / bill month / reading
# date / issue / due) with its values on the next line, a meter table, and a
# charges grid. Written the way PDF text extraction actually returns it.
PITC_STYLE_BILL = """LAHORE ELECTRIC SUPPLY COMPANY - ELECTRICITY CONSUMER BILL
www.lesco.gov.pk G.S.T # 0305271600291
CONNECTION DATE CONNECTED LOAD ED@ BILL MONTH READING DATE ISSUE DATE DUE DATE
15 OCT 24 1 1.5% DEC 26 12 DEC 26 14 DEC 26 31 DEC 26
CONSUMER ID TARIFF OLD A/C NUMBER
3368101 A-1A(01) 08113460653702
REFERENCE NO 10 11251 0994700 U
SUB DIVISION AMIR TOWN
NAME & ADDRESS MUHAMMAD ISHAQ 73-B GOR 3 SHADMAN LAHORE
METER NO PREVIOUS READING PRESENT READING MF
LES5530118 18420 18632 1
PREVIOUS READING DATE 12 NOV 26 PRESENT READING DATE 12 DEC 26
UNITS CONSUMED 212
ENERGY CHARGES 8676.20 FIXED CHARGES 300.00
FUEL PRICE ADJ. 606.32 ELECTRICITY DUTY 143.73
GST 1748.53 TV FEE 35.00
TOTAL PAYABLE WITHIN DUE DATE 10989.20
CATEGORY PROTECTED
READING TYPE ACTUAL"""


def test_a_pitc_style_table_bill_is_read_in_the_right_columns():
    bill, confidence, _ = parse_bill_text(PITC_STYLE_BILL)
    bill, confidence, vwarn, _ = validate_extraction(bill, confidence)

    # the top strip: values belong to the label above them, in order
    assert bill.sanctioned_load_kw == 1
    assert bill.billing_month == "Dec-2026"
    assert bill.reading_date_current == date(2026, 12, 12)
    assert bill.issue_date == date(2026, 12, 14)
    assert bill.due_date == date(2026, 12, 31)
    assert bill.reading_date_previous == date(2026, 11, 12)

    # the meter table: meter number is not a reading, MF is not a reading
    assert bill.meter_number == "LES5530118"
    assert bill.meter_reading_previous == 18420
    assert bill.meter_reading_current == 18632
    assert bill.units_billed == 212

    # identity and charges
    assert bill.reference_number == "10112510994700U"
    assert bill.sub_division == "Amir Town"
    assert bill.tariff_code == "A-1A(01)"
    assert bill.consumer_id == "3368101"
    assert bill.energy_charges == pytest.approx(8676.20)
    assert bill.fixed_charges == pytest.approx(300.00)
    assert bill.adjustments_total == pytest.approx(606.32)
    assert bill.electricity_duty == pytest.approx(143.73)
    assert bill.gst == pytest.approx(1748.53)
    assert bill.ptv_fee == pytest.approx(35.00)
    assert bill.total_payable == pytest.approx(10989.20)
    assert bill.category_applied == Category.PROTECTED
    assert bill.billing_type == "actual"


def test_month_first_and_dotted_dates_are_read():
    """Real bills variously print 'Dec 12, 2026', '12.Dec.2026' and '12 DEC 26'."""
    text = """LAHORE ELECTRIC SUPPLY COMPANY
CONNECTION DATE CONNECTED LOAD ED@ BILL MONTH READING DATE ISSUE DATE DUE DATE
Oct 15, 2024 1 1.5% DEC 26 DEC 12, 2026 DEC 14, 2026 DEC 31, 2026
REFERENCE NO 10 11251 0994700 U
PREVIOUS READING DATE 12.NOV.26 PRESENT READING DATE 12.DEC.26
METER NO PREVIOUS READING PRESENT READING MF
LES5530118 18420 18632 1
UNITS CONSUMED 212
TOTAL PAYABLE WITHIN DUE DATE 10989.20"""
    bill, _, _ = parse_bill_text(text)
    assert bill.reading_date_current == date(2026, 12, 12)
    assert bill.issue_date == date(2026, 12, 14)
    assert bill.due_date == date(2026, 12, 31)
    assert bill.reading_date_previous == date(2026, 11, 12)
    assert bill.billing_month == "Dec-2026"


def test_dates_printed_under_the_meter_readings_are_read():
    text = """METER NO PREVIOUS READING PRESENT READING MF
LES5530118 18420 18632 1
12 NOV 26 12 DEC 26
UNITS CONSUMED 212
TOTAL PAYABLE 10989.20"""
    bill, _, _ = parse_bill_text(text)
    assert bill.meter_reading_previous == 18420
    assert bill.meter_reading_current == 18632
    assert bill.reading_date_previous == date(2026, 11, 12)
    assert bill.reading_date_current == date(2026, 12, 12)


def test_stacked_name_and_address_lines_are_read():
    text = """REFERENCE NO 10 11251 0994700 U
NAME & ADDRESS
MUHAMMAD ISHAQ
73-B GOR 3 SHADMAN LAHORE
METER NO LES5530118
UNITS CONSUMED 212"""
    bill, _, _ = parse_bill_text(text)
    assert bill.consumer_name == "Muhammad Ishaq"
    assert bill.address == "73-B Gor 3 Shadman Lahore"


# ── the newer LESCO grid layout, as OCR actually returns it ─────────────────
# Shape taken from a real customer bill (values anonymised): identity columns
# merged onto one line with " | " separators, the GST registration number in
# the letterhead, dates printed on the identity values line, GRAND TOTAL
# instead of TOTAL PAYABLE, and no previous-reading date anywhere.
NEW_GRID_OCR = """\
LESCOG.S.T0123456789012 www.lesco.gov.pk
E CONSUMERDETAIL REFERENCENO TRANSFORMER SANLDAD M
07123456789012U 02123456789012 CATEGORY BILLMONTH
CONSUMERID FEEDERCODE MDI
44556677 1.800 READINGDATE MAR2027 ISSUEDATE
NAME&ADDRESS | SUB DIVISION | TARIFF CATEGORY PU TARIFF
ZARA BANO D/O HASSAN RAZA GULBERGROAD | DOMESTIC | A-1a(01)T | 14MAR27 | 16MAR27
DUEDATE
26MAR27
22-C MAIN GULBERG ROAD LAHORE
METER INFO PAYABLEWITHIN
MF-7 | PREVIOUSREADING | PRESENT READING | UNITS
5000 | 5180 | 180
METERNO: 4-8877665544 "AMI METER
BILLCHARGESBREAKDOWN(RS)
Total Electricity Charges | 6,120.50
NetElectOcty Charges 9x | 6,120.50Adjustments
Taxes 1,204.75
Current Bill 7325
Grand Total 7325
BILL HISTORY
NOV 26 160
DEC 26 175
JAN 27 140
"""


def test_new_lesco_grid_ocr_layout_is_read():
    bill, confidence, _warnings = parse_bill_text(NEW_GRID_OCR)

    assert bill.reference_number == "07123456789012U"
    assert bill.consumer_id == "44556677"
    assert bill.consumer_name == "Zara Bano D/O Hassan Raza"
    assert bill.sub_division == "Gulbergroad"
    assert bill.address == "22-C Main Gulberg Road Lahore"
    assert bill.meter_number == "48877665544"
    assert bill.tariff_code == "A-1A(01)T"

    assert bill.billing_month == "Mar-2027"
    assert bill.reading_date_current == date(2027, 3, 14)
    assert bill.issue_date == date(2027, 3, 16)
    assert bill.due_date == date(2027, 3, 26)
    # this format never prints a previous reading date — absent, not invented
    assert bill.reading_date_previous is None

    assert bill.meter_reading_previous == 5000
    assert bill.meter_reading_current == 5180
    assert bill.units_billed == 180

    assert bill.energy_charges == pytest.approx(6120.50)
    assert bill.total_payable == 7325
    assert bill.taxes_total == pytest.approx(1204.75)
    # the letterhead GST registration number must not become the GST amount,
    # and the aggregate "Taxes" line is not itemised GST
    assert bill.gst is None
    assert bill.category_applied == Category.UNKNOWN
    assert bill.units_history_12m["Jan-2027"] == 140

    # the validator must survive a missing previous reading date
    validated, _conf, _w, _d = validate_extraction(bill, confidence)
    assert validated.reading_date_current == date(2027, 3, 14)
    assert validated.total_payable == 7325


# ── the December GEN-bill layout as OCR returns it from a scanned PDF ───────
# Traps exercised: a percentage fragment after the energy-charges label, a
# stray letter inside the meter number, a name/address wrapped across lines,
# CATEGORY printed as "Normal", a bare (suffix-less) reference number in the
# footer, and a due date printed two lines below its label.
DEC_GRID_OCR = """\
LAHOREELECTRICSUPPLYCOMPANY
LESCOGSTNO:0999888776655
E CONSUMERDETAIL | BILLMONTHJ
DEC 26
REFERENCE NO | TRANSFORMER | CATEGORY | SAN LOAD | READING DATE | ISSUEDATE
07123456789012 | Normal
CONSUMERID | FEEDER | STATUS | 13DEC26 | 17DEC26
11223344 | (099101) Some Feeder | ADUEDATE
NAME&ADDRESS | SUB DIVISION | TARIFF CATEGORY | TARIFF | 28 DEC 26
Fatima Bibi D/O Noor | Clifton Road | Domestic | A-1B(02)T | PAYABLE WITHIN
Muhammad, 9-A Ocean View | DUEDATE | 4,100
Karachi | PAYMENT | PAID
METERNO | MF | PREVIOUS READING | PRESENT READING | UNITS
7-Q8554433221 | 2100 | 2142 | 42
BILL CHARGES BREAKDOWN (RS.)
Total Electricity Charges | 1450 Arrears
Net Electricity Charges 62.50 % | 1450 Adjustments
Taxes 12.00% | 260 W.E Credit
Total FFCA | 180
Grand Total | 1,710
Snap service temporarily unavailable.
BILL HISTORY
DEC25 | 170 | 9900 | 9900
JAN26 | SS | 700 | 700
JUN26 | 88 | 5000 | 5000
JUL26 | 95 | 5200 | 5200
AUG26 | 91 | 5100 | 5100
SEP26 | 102 | 6100 | 6100
OCT26 | 110 | 6400 | 6400
NOV26 | 98 | 5900 | 5900
REFERENCENO | 07123456789012
DEC 26 - 11223344 -07123456789012U - 000001710 -28 DEC 26
"""


def test_december_gen_bill_pdf_ocr_layout_is_read():
    bill, _confidence, _warnings = parse_bill_text(DEC_GRID_OCR)

    assert bill.consumer_name == "Fatima Bibi D/O Noor Muhammad"
    assert bill.address == "9-A Ocean View Karachi"
    assert bill.sub_division == "Clifton Road"
    assert bill.meter_number == "78554433221"
    assert bill.reference_number == "07123456789012U"
    assert bill.connection_class == "urban"

    assert bill.billing_month == "Dec-2026"
    assert bill.reading_date_current == date(2026, 12, 13)
    assert bill.issue_date == date(2026, 12, 17)
    assert bill.due_date == date(2026, 12, 28)
    assert bill.meter_reading_previous == 2100
    assert bill.meter_reading_current == 2142
    assert bill.units_billed == 42

    # the "62.50 %" fragment is not the energy charge — the printed 1450 is
    assert bill.energy_charges == 1450
    assert bill.total_payable == 1710
    assert bill.adjustments_total == 180
    assert bill.taxes_total == 260
    assert bill.meter_snapshot_present is False
    assert bill.category_applied == Category.UNPROTECTED
    assert bill.previous_year_same_month_units == 170
