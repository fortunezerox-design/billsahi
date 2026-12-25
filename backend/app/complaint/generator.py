"""BillSahi — complaint generator.

One tap turns an audit into a complaint a household can actually send: in Urdu
and in English, naming the clause, setting out the evidence, and stating the
rupee amount claimed.  Two versions are produced — one for LESCO, and one for
NEPRA if LESCO does not put it right.

Tone rules, deliberately enforced:
  * never "fraud", never "theft", never an accusation against a person;
  * always "possible violation of rule X" with the evidence shown;
  * never legal advice — the household decides whether to send it.
"""

from __future__ import annotations

import re
from typing import Optional

from ..formatting import (
    fmt_date, fmt_date_ur, month_ur, rs, rs2, rs2_ur, rs_ur, today_karachi, whole,
)
from ..privacy import masking
from ..reference import complaint_addressee, complaint_addressee_ur
from ..rules.engine import _history_from_table
from ..schemas import (
    AuditReport,
    BillData,
    CheckResult,
    CheckStatus,
    ComplaintDocument,
    ComplaintResponse,
    Overcharge,
)
from ..tariff.loader import load_tariff

# Official complaint inboxes (checked against the departments' own pages):
#   LESCO — PITC's Customer Complaint Management System, the complaint channel
#           linked from LESCO's site: "Email ccms@pitc.com.pk" (ccms.pitc.com.pk).
#   NEPRA — Consumer Affairs Division, which handles consumer complaints
#           against licensees: cad@nepra.org.pk (nepra.org.pk contact page).
DEPARTMENT_EMAILS = {
    "lesco": "ccms@pitc.com.pk",
    "nepra": "cad@nepra.org.pk",
}

NOT_LEGAL_ADVICE_EN = (
    "This document was prepared by BillSahi from the information you supplied. It is not legal advice, and "
    "BillSahi does not allege fraud. Sending it, and the statements it contains, are your own responsibility."
)
NOT_LEGAL_ADVICE_UR = (
    "یہ دستاویز بل ساہی نے آپ کی فراہم کردہ معلومات کی بنیاد پر تیار کی ہے۔ یہ قانونی مشورہ نہیں ہے، اور بل ساہی "
    "کسی پر فراڈ کا الزام نہیں لگاتا۔ اسے بھیجنا اور اس میں درج بیانات کی ذمہ داری آپ کی اپنی ہے۔"
)

CLAUSE_UR = {
    "billing_period": "نوٹیفائیڈ ٹیرف کی شرائط — بلنگ کی مدت",
    "slab_jump": "نوٹیفائیڈ ٹیرف کی شرائط — سلیب کا اطلاق",
    "protected_lifeline_status": "ٹیرف شیڈول اینیکس اے-1 — محفوظ / لائف لائن کیٹیگری",
    "average_billing": "کنزیومر سروس مینول شق 4.3.1",
    "advance_reading": "کنزیومر سروس مینول شق 6.1.1 اور 6.4.1",
    "unusual_spike": "بل ساہی کی جانچ — بذات خود خلاف ورزی نہیں",
    "bill_arithmetic": "کنزیومر سروس مینول شق 6.4.1",
}


BLANK = "________________________"
BULLETS_UR = ["الف", "ب", "ج", "د", "ہ", "و", "ز", "ح"]
LESCO_ADDRESS_EN = "22-A, Queen's Road, Lahore"
LESCO_ADDRESS_UR = "22-اے، کوئنز روڈ، لاہور"


def _violations(report: AuditReport) -> list[CheckResult]:
    return [c for c in report.checks if c.status == CheckStatus.FAIL]


# --------------------------------------------------------------------------
# the parts every letter is built from
# --------------------------------------------------------------------------
def _identity(bill: BillData, include_details: bool, lang: str) -> str:
    """Only what was read. A blank line is left for the details an office needs."""
    def keep(value, mask):
        return value if include_details else mask(value)

    en = lang == "en"
    rows = [
        ("Name" if en else "نام", keep(bill.consumer_name, masking.mask_name) or BLANK),
        ("Address" if en else "پتہ", keep(bill.address, masking.mask_address) or BLANK),
        ("Reference number" if en else "ریفرنس نمبر", keep(bill.reference_number, masking.mask_reference) or BLANK),
        ("Consumer ID" if en else "کنزیومر آئی ڈی", bill.consumer_id),
        ("Meter number" if en else "میٹر نمبر", keep(bill.meter_number, masking.mask_meter)),
    ]
    return "\n".join(f"    {label}: {value}" for label, value in rows if value)


def _evidence(check: CheckResult, bill: BillData, lang: str) -> str:
    """The one or two figures an officer needs in order to verify the finding."""
    en = lang == "en"
    day = fmt_date if en else fmt_date_ur
    prev, cur = bill.meter_reading_previous, bill.meter_reading_current
    if check.id == "billing_period" and bill.reading_date_previous and bill.reading_date_current:
        a, b = day(bill.reading_date_previous), day(bill.reading_date_current)
        return f"reading dates {a} and {b}" if en else f"ریڈنگ کی تاریخیں {a} اور {b}"
    if check.id in ("slab_jump", "bill_arithmetic") and None not in (prev, cur):
        return (f"meter readings {whole(prev)} and {whole(cur)}" if en
                else f"میٹر ریڈنگز {whole(prev)} اور {whole(cur)}")
    if check.id == "protected_lifeline_status":
        history = bill.units_history_last6 or _history_from_table(bill)[0]
        if history:
            units = ", ".join(whole(h) for h in history) if en else "، ".join(whole(h) for h in history)
            return f"units in the last six months: {units}" if en else f"گزشتہ چھ ماہ کے یونٹس: {units}"
    if check.id == "average_billing" and bill.consecutive_estimated_bills:
        n = bill.consecutive_estimated_bills
        return f"{n} estimated bills in a row" if en else f"مسلسل {n} تخمینی بل"
    if check.id == "advance_reading" and bill.user_meter_reading_date:
        d = day(bill.user_meter_reading_date)
        return f"my meter reading taken on {d}" if en else f"میرے میٹر کی ریڈنگ، بتاریخ {d}"
    return ""


def _findings(violations: list[CheckResult], bill: BillData, lang: str) -> str:
    en = lang == "en"
    if not violations:
        return ("    The automated check found no violation. This letter relies on the readings and documents attached."
                if en else
                "    خودکار جانچ میں کوئی خلاف ورزی سامنے نہیں آئی۔ یہ خط منسلکہ ریڈنگز اور دستاویزات کی بنیاد پر ہے۔")
    out = []
    for n, c in enumerate(violations, 1):
        clause = c.rule.clause if en else CLAUSE_UR.get(c.id, "")
        # the letter is written by the household, so "your meter" becomes "my meter"
        found = c.summary.replace("Your meter", "My meter") if en else c.summary_ur.replace("آپ کے میٹر", "میرے میٹر")
        out.append(f"    ({n}) {c.title if en else c.title_ur} [{clause}]")
        out.append(f"        {found}")
        evidence = _evidence(c, bill, lang)
        if evidence:
            out.append(f"        Evidence: {evidence}." if en else f"        ثبوت: {evidence}۔")
    return "\n".join(out)


def _amount(over: Overcharge, violations: list[CheckResult], lang: str) -> str:
    en = lang == "en"
    lines = []
    if over.printed_total is not None:
        lines.append(f"    Charged this month: {rs2(over.printed_total)}" if en
                     else f"    اس ماہ وصول کی گئی رقم: {rs2_ur(over.printed_total)}")
    if over.total_pkr > 0:
        lines.append(f"    Possible overcharge: {rs(over.total_pkr)} (estimate)" if en
                     else f"    ممکنہ زیادہ وصولی: {rs_ur(over.total_pkr)} (تخمینہ)")
        for c in violations:
            if c.id != "billing_period" and c.overcharge_pkr > 0:
                lines.append(f"      - {c.title}: {rs2(c.overcharge_pkr)}" if en
                             else f"      - {c.title_ur}: {rs2_ur(c.overcharge_pkr)}")
    else:
        lines.append("    No overcharge amount is claimed in this letter." if en
                     else "    اس خط میں زیادہ وصولی کی کوئی رقم طلب نہیں کی جا رہی۔")
    if over.next_bill_pkr > 0:
        units = whole(over.next_bill_units)
        lines.append(
            f"    Extra-day units that belong on the next bill: {units} units, charged on this bill as "
            f"{rs(over.next_bill_pkr)}. I am not claiming this amount as overcharge." if en else
            f"    اضافی دنوں کے یونٹس جو اگلے بل میں آنے چاہئیں: {units} یونٹس، جن کے اس بل میں "
            f"{rs_ur(over.next_bill_pkr)} لگائے گئے۔ میں یہ رقم زیادہ وصولی کے طور پر طلب نہیں کر رہا/رہی۔")
    return "\n".join(lines)


def _requests(over: Overcharge, violations: list[CheckResult], lang: str) -> str:
    en = lang == "en"
    items = [c.request if en else c.request_ur for c in violations]
    items = [i for i in items if i]
    if over.total_pkr > 0:
        items.append(f"Please credit the possible overcharge of {rs(over.total_pkr)} to my account and issue a "
                     f"corrected bill." if en else
                     f"براہِ کرم ممکنہ زیادہ وصولی کے {rs_ur(over.total_pkr)} میرے کھاتے میں جمع کیے جائیں اور درست بل جاری کیا جائے۔")
    else:
        items.append("Please review this bill and issue a corrected bill where an error is found." if en
                     else "براہِ کرم اس بل کا جائزہ لیا جائے اور غلطی کی صورت میں درست بل جاری کیا جائے۔")
    marks = [chr(97 + i) for i in range(len(items))] if en else BULLETS_UR
    return "\n".join(f"    ({m}) {text}" for m, text in zip(marks, items))


def _attachments(lang: str, department: str, meter_photo: bool, earlier_bills: bool) -> str:
    """Lists only what exists: the bill, and what the household actually supplied."""
    en = lang == "en"
    items = ["Copy of the bill" if en else "بل کی نقل"]
    if department == "nepra":
        items.append("Copy of my complaint to LESCO, and its reply if any" if en
                     else "لیسکو کو دی گئی شکایت کی نقل، اور جواب اگر ملا ہو")
    if meter_photo:
        items.append("Photo of my meter" if en else "میرے میٹر کی تصویر")
    if earlier_bills:
        items.append("Earlier bills" if en else "پچھلے بل")
    return "\n".join(f"    ({n}) {text}" for n, text in enumerate(items, 1))


def _number(sections: list[tuple[str, str]]) -> str:
    return "\n\n".join(f"{n}. {title}\n{body}" for n, (title, body) in enumerate(sections, 1))


def _sro(tariff) -> str:
    """'279(I)/2026' from the notification named in the tariff config."""
    m = re.search(r"\d+\(\w+\)/\d{4}", str(tariff["notification"].get("base_tariff", "")))
    return m.group(0) if m else ""


# --------------------------------------------------------------------------
def build_complaints(
    bill: BillData,
    report: AuditReport,
    include_personal_details: bool = True,
    addressee: str = "both",
    complainant_name: Optional[str] = None,
    complainant_contact: Optional[str] = None,
    complainant_address: Optional[str] = None,
    meter_photo_supplied: bool = False,
    earlier_bills_supplied: bool = False,
) -> ComplaintResponse:
    sro = _sro(load_tariff())
    violations = _violations(report)
    over = report.overcharge
    today = today_karachi()

    if include_personal_details:
        bill = bill.model_copy(update={"address": complainant_address or bill.address})
        signer = complainant_name or bill.consumer_name or BLANK
        contact = complainant_contact or BLANK
        ref = bill.reference_number or "__________"
    else:      # a masked copy must not leak the name through the signature
        signer, contact = BLANK, BLANK
        ref = masking.mask_reference(bill.reference_number) or "__________"

    def letter(lang: str, department: str) -> str:
        return _letter(lang, department, bill, violations, over, sro, today, signer, contact, ref,
                       include_personal_details, meter_photo_supplied, earlier_bills_supplied)

    docs: list[ComplaintDocument] = []
    if addressee in ("lesco", "both"):
        docs.append(ComplaintDocument(lang="en", title="Complaint to LESCO — English",
                                      addressee="Director Customer Services, LESCO", body=letter("en", "lesco"),
                                      department="lesco", recipient_email=DEPARTMENT_EMAILS["lesco"]))
        docs.append(ComplaintDocument(lang="ur", title="لیسکو کو شکایت — اردو",
                                      addressee="ڈائریکٹر کسٹمر سروسز، لیسکو", body=letter("ur", "lesco"),
                                      department="lesco", recipient_email=DEPARTMENT_EMAILS["lesco"]))
    if addressee in ("nepra", "both"):
        docs.append(ComplaintDocument(lang="en", title="Escalation to NEPRA — English",
                                      addressee="Registrar / Consumer Complaints, NEPRA", body=letter("en", "nepra"),
                                      department="nepra", recipient_email=DEPARTMENT_EMAILS["nepra"]))
        docs.append(ComplaintDocument(lang="ur", title="نیپرا کو اپیل — اردو",
                                      addressee="رجسٹرار / کنزیومر شکایات، نیپرا", body=letter("ur", "nepra"),
                                      department="nepra", recipient_email=DEPARTMENT_EMAILS["nepra"]))

    return ComplaintResponse(
        complaints=docs,
        overcharge_pkr=over.total_pkr,
        violations_cited=[c.rule.clause for c in violations],
        privacy_note=(
            "Your bill was read in memory and was not stored anywhere. "
            + ("This copy contains your full details so it can be filed; mask it before sharing it with anyone else."
               if include_personal_details else
               "This copy is masked: your name, address and reference number are hidden, so it is safe to share.")
        ),
        not_legal_advice=NOT_LEGAL_ADVICE_EN + "  " + NOT_LEGAL_ADVICE_UR,
    )


def _letter(lang, department, bill, violations, over, sro, today, signer, contact, ref,
            include_details, meter_photo, earlier_bills) -> str:
    en = lang == "en"
    lesco = department == "lesco"
    month = (bill.billing_month if en else month_ur(bill.billing_month)) or "________"

    if en:
        to = (f"To\n    {complaint_addressee(None)}\n    {LESCO_ADDRESS_EN}" if lesco else
              "To\n    The Registrar / Consumer Complaints\n    National Electric Power Regulatory Authority (NEPRA)")
        if lesco and bill.sub_division:
            to += f"\n    Copy to: {complaint_addressee(bill.sub_division)}"
        subject = (f"Subject: {'Complaint about' if lesco else 'Complaint against LESCO about'} my electricity bill — "
                   f"reference number {ref}, {month}")
        greeting = "Respected Sir/Madam,"
        opening = ("I checked this bill against NEPRA's billing rules. The points below appear to be possible "
                   "violations. Please review them and correct the bill." if lesco else
                   "This LESCO bill appears to break NEPRA's billing rules. I ask the Authority to review the points "
                   "below.")
        sections = [
            ("CONNECTION", _identity(bill, include_details, lang)),
            ("POSSIBLE VIOLATIONS", _findings(violations, bill, lang)),
            ("AMOUNT", _amount(over, violations, lang)),
        ]
        if not lesco:
            sections.append(("COMPLAINT TO LESCO",
                             "    I approached LESCO first on ____________ (complaint number ____________)."))
        sections += [
            ("REQUESTS" if lesco else "REQUESTS — PLEASE DIRECT LESCO TO ACT ON THESE", _requests(over, violations, lang)),
            ("ATTACHED", _attachments(lang, department, meter_photo, earlier_bills)),
        ]
        closing = ("Please reply in writing within the period set by the Consumer Service Manual. If this is not "
                   "resolved, I may complain to NEPRA.\n\n" if lesco else "")
        closing += f"Yours faithfully,\n    {signer}\n    Contact: {contact}"
        footer = (f"Prepared with BillSahi{f' using NEPRA tariff S.R.O. {sro}' if sro else ''}. Amounts are estimates. "
                  f"This is not legal advice and does not allege fraud.")
        date_line = f"Date: {fmt_date(today)}"
    else:
        to = (f"بخدمت\n    {complaint_addressee_ur(None)}\n    {LESCO_ADDRESS_UR}" if lesco else
              "بخدمت\n    رجسٹرار / کنزیومر شکایات\n    نیشنل الیکٹرک پاور ریگولیٹری اتھارٹی (نیپرا)")
        if lesco and bill.sub_division:
            to += f"\n    نقل برائے: {complaint_addressee_ur(bill.sub_division)}"
        subject = (f"موضوع: {'بجلی کے بل کے بارے میں شکایت' if lesco else 'لیسکو کے بجلی کے بل کے خلاف شکایت'} — "
                   f"ریفرنس نمبر {ref}، {month}")
        greeting = "جنابِ عالی،"
        opening = ("میں نے یہ بل نیپرا کے بلنگ اصولوں کے مطابق جانچا ہے۔ درج ذیل نکات ممکنہ خلاف ورزیاں معلوم ہوتے ہیں۔ "
                   "براہِ کرم ان کا جائزہ لے کر بل درست کیا جائے۔" if lesco else
                   "لیسکو کا یہ بل بظاہر نیپرا کے بلنگ اصولوں کے مطابق نہیں۔ اتھارٹی سے درخواست ہے کہ درج ذیل نکات کا جائزہ لے۔")
        sections = [
            ("کنکشن کی تفصیل", _identity(bill, include_details, lang)),
            ("ممکنہ خلاف ورزیاں", _findings(violations, bill, lang)),
            ("متعلقہ رقم", _amount(over, violations, lang)),
        ]
        if not lesco:
            sections.append(("لیسکو سے رجوع",
                             "    میں نے پہلے لیسکو سے رجوع کیا، بتاریخ ____________ (شکایت نمبر ____________)۔"))
        sections += [
            ("درخواستیں" if lesco else "درخواستیں — لیسکو کو ان پر عمل کی ہدایت دی جائے", _requests(over, violations, lang)),
            ("منسلکات", _attachments(lang, department, meter_photo, earlier_bills)),
        ]
        closing = ("براہِ کرم کنزیومر سروس مینول میں مقررہ مدت کے اندر تحریری جواب دیا جائے۔ مسئلہ حل نہ ہونے پر میں "
                   "نیپرا سے رجوع کر سکتا/سکتی ہوں۔\n\n" if lesco else "")
        closing += f"نیازمند،\n    {signer}\n    رابطہ نمبر: {contact}"
        footer = (f"بل ساہی کی مدد سے تیار کردہ{f'، نیپرا ٹیرف نوٹیفکیشن {sro}' if sro else ''}۔ رقوم تخمینی ہیں۔ "
                  f"یہ قانونی مشورہ نہیں اور کسی پر فراڈ کا الزام نہیں لگاتا۔")
        date_line = f"تاریخ: {fmt_date_ur(today)}"

    return "\n\n".join([to, date_line, subject, f"{greeting}\n{opening}", _number(sections), closing, footer])
