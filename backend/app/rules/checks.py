"""BillSahi — the rule checks.

Each check is a small, pure, testable function that answers one question about a
bill and cites the rule it applied.  Nothing here calls a language model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..formatting import fmt_date, whole
from ..schemas import (
    BillData,
    Category,
    CheckResult,
    CheckStatus,
    Confidence,
    Evidence,
    RuleCitation,
)
from ..tariff.loader import TariffConfig
from . import money

# --------------------------------------------------------------------------
# rule citations — every verdict in this product names the rule it rests on
# --------------------------------------------------------------------------
CSM = "NEPRA Consumer Service Manual (revised, circulated to DISCOs 26.11.2025)"
TARIFF_TERMS = "NEPRA notified tariff terms & conditions, quoted in NEPRA's Excessive Billing Inquiry Report"

RULE_BILLING_PERIOD = RuleCitation(
    clause="Tariff terms & conditions — billing period of 30 days or less",
    source=TARIFF_TERMS,
    text="“Billing period means a billing month of 30 days or less reckoned from the date of last meter reading.” "
         "NEPRA's inquiry into excessive billing found readings taken beyond 30 to 40 days and held that the "
         "resulting upper-slab charging of low-consumption consumers was undue.",
)
RULE_SLAB_JUMP = RuleCitation(
    clause="Tariff terms & conditions — slab application",
    source="NEPRA residential tariff schedule (Annex A-1) read with the billing-period rule",
    text="Units are charged at the rate of the slab the month's consumption falls in, and a billing period may not "
         "exceed 30 days. Where extra days push consumption across a slab ceiling, the higher rate is applied to "
         "units that were never consumed in a lawful billing month.",
)
RULE_CATEGORY = RuleCitation(
    clause="Annex A-1 — protected / lifeline classification",
    source="NEPRA residential tariff schedule and notified tariff terms & conditions",
    text="A residential consumer who used 200 units or less in each of the last six billing months is a protected "
         "consumer; a single-phase consumer with a sanctioned load up to 1 kW using up to 100 units is a lifeline "
         "consumer. NEPRA's inquiry records that unlawful billing cycles caused consumers to be moved “from protected "
         "to unprotected, from lower slab to higher slab and from life line to non-life line”.",
)
RULE_AVERAGE = RuleCitation(
    clause="CSM 4.3.1",
    source=CSM,
    text="Where a meter is defective or burnt, the consumer may be charged on average for at most two months — the "
         "higher of the same month last year or the average of the last eleven months — and the meter must be replaced "
         "within two billing cycles.",
)
RULE_ADVANCE = RuleCitation(
    clause="CSM 6.1.1 and 6.4.1",
    source=CSM,
    text="The meter reading of every consumer is to be taken on a routine basis each month, and the bill must show the "
         "present and previous readings and the total units consumed. A consumer may not be charged for units the meter "
         "has not yet recorded.",
)
RULE_SPIKE = RuleCitation(
    clause="BillSahi heuristic — not a NEPRA rule",
    source="BillSahi",
    text="A month more than 1.5 times the same month last year is not by itself a violation. It is shown only as a "
         "prompt to check the reading against the meter.",
)
RULE_ARITHMETIC = RuleCitation(
    clause="CSM 6.4.1",
    source=CSM,
    text="The bill must show the previous reading, the present reading and the total units consumed during the billing "
         "period. The units charged must equal the difference between those two readings.",
)


@dataclass
class CheckInput:
    bill: BillData
    tariff: TariffConfig
    confidence: dict[str, float]
    attributed: dict[str, tuple[float, str]]      # check_id -> (amount, basis)
    billing_days: Optional[int]
    prorated_units: Optional[float]
    applied_category: str
    entitled_category: str
    entitlement_reason: str
    entitlement_evidence: list[str]
    corrected_units: Optional[float]
    corrected_units_source: Optional[str]

    def amount(self, check_id: str) -> tuple[float, str]:
        return self.attributed.get(check_id, (0.0, ""))

    def conf(self, *fields: str) -> Confidence:
        vals = [self.confidence.get(f, 1.0) for f in fields]
        if not vals:
            return "high"
        low = min(vals)
        if low >= 0.85:
            return "high"
        return "medium" if low >= 0.6 else "low"


def _status_from(cond: bool, missing: bool) -> CheckStatus:
    if missing:
        return CheckStatus.NEEDS_DATA
    return CheckStatus.FAIL if cond else CheckStatus.PASS


# --------------------------------------------------------------------------
# 1. billing period
# --------------------------------------------------------------------------
def check_billing_period(i: CheckInput) -> CheckResult:
    b, t = i.bill, i.tariff
    limit = t.legal_max_billing_days
    days = i.billing_days
    amount, basis = i.amount("billing_period")

    ev: list[Evidence] = []
    if b.reading_date_previous:
        ev.append(Evidence(label="Previous reading date", value=fmt_date(b.reading_date_previous), source="bill"))
    if b.reading_date_current:
        ev.append(Evidence(label="Present reading date", value=fmt_date(b.reading_date_current), source="bill"))
    if days is not None:
        ev.append(Evidence(label="Days between readings", value=f"{days} days", source="calculation"))
    ev.append(Evidence(label="Legal maximum", value=f"{limit} days", source="tariff"))
    if b.billing_days_printed is not None:
        ev.append(Evidence(label="Billing days printed on the bill", value=str(b.billing_days_printed), source="bill"))

    title, title_ur = "Billing period", "بلنگ کی مدت"

    if days is None:
        return CheckResult(
            id="billing_period", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_BILLING_PERIOD,
            summary="The reading dates could not be read, so the length of the billing period could not be checked.",
            summary_ur="ریڈنگ کی تاریخیں پڑھی نہیں جا سکیں، اس لیے بلنگ کی مدت کی جانچ نہیں ہو سکی۔",
            evidence=ev, confidence=i.conf("reading_date_previous", "reading_date_current"),
            remedy="Type the two reading dates printed on the bill to run this check.",
            remedy_ur="بل پر درج دونوں ریڈنگ تاریخیں درج کریں تاکہ یہ جانچ چل سکے۔",
        )

    if days > limit:
        borderline = days <= limit + 1
        summary = (
            f"{days} days passed between readings — {days - limit} more than the legal {limit}-day billing month."
            if not borderline else
            f"{days} days between readings — one day beyond the legal {limit}-day billing month."
        )
        return CheckResult(
            id="billing_period", title=title, title_ur=title_ur, status=CheckStatus.FAIL,
            rule=RULE_BILLING_PERIOD, summary=summary,
            summary_ur=f"دو ریڈنگز کے درمیان {days} دن — قانونی حد {limit} دن سے {days - limit} دن زیادہ۔",
            evidence=ev, overcharge_pkr=round(amount, 2), overcharge_basis=basis,
            confidence=i.conf("reading_date_previous", "reading_date_current"),
            contributes_to_claim=amount > 0,
            remedy=(
                "Ask LESCO to bill 30 days: the units for the extra "
                f"{days - limit} days belong on the next bill."
            ),
            remedy_ur=f"لیسکو سے 30 دن کا بل بنانے کا مطالبہ کریں: اضافی {days - limit} دنوں کے یونٹس اگلے بل میں شامل ہونے چاہئیں۔",
            request="Please bill 30 days only, and carry the units for the "
                    + ("extra day" if days - limit == 1 else f"{days - limit} extra days") + " to the next bill.",
            request_ur=f"براہِ کرم صرف 30 دن کا بل بنایا جائے اور اضافی {days - limit} دن کے یونٹس اگلے بل میں شامل کیے جائیں۔",
        )

    return CheckResult(
        id="billing_period", title=title, title_ur=title_ur, status=CheckStatus.PASS,
        rule=RULE_BILLING_PERIOD,
        summary=f"{days} days between readings — within the legal {limit}-day billing month.",
        summary_ur=f"دو ریڈنگز کے درمیان {days} دن — قانونی {limit} دن کی حد کے اندر۔",
        evidence=ev, confidence=i.conf("reading_date_previous", "reading_date_current"),
    )


# --------------------------------------------------------------------------
# 2. slab jump caused by the extra days
# --------------------------------------------------------------------------
def check_slab_jump(i: CheckInput) -> CheckResult:
    b, t = i.bill, i.tariff
    amount, basis = i.amount("slab_jump")
    applied = i.applied_category
    ev: list[Evidence] = []
    if b.units_billed is not None:
        ev.append(Evidence(label="Units billed", value=f"{whole(b.units_billed)}", source="bill"))
    if i.billing_days:
        ev.append(Evidence(label="Billing days", value=str(i.billing_days), source="calculation"))
    if i.prorated_units is not None:
        ev.append(Evidence(label="Same usage over 30 days", value=f"{whole(i.prorated_units)} units", source="calculation"))

    title, title_ur = "Slab jump from the extra days", "اضافی دنوں سے سلیب کی تبدیلی"

    if b.units_billed is None or i.billing_days is None or i.prorated_units is None:
        return CheckResult(
            id="slab_jump", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_SLAB_JUMP,
            summary="Units or reading dates are missing, so the slab effect could not be tested.",
            summary_ur="یونٹس یا ریڈنگ کی تاریخیں موجود نہیں، اس لیے سلیب کے اثر کی جانچ نہیں ہو سکی۔",
            evidence=ev, confidence=i.conf("units_billed"),
            remedy="Enter the units billed and both reading dates.",
            remedy_ur="بل کے یونٹس اور دونوں ریڈنگ تاریخیں درج کریں۔",
        )

    if applied not in t.categories:
        return CheckResult(
            id="slab_jump", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_SLAB_JUMP,
            summary="The consumer category printed on the bill could not be identified, so slab boundaries are unknown.",
            summary_ur="بل پر درج صارف کی کیٹیگری شناخت نہیں ہو سکی، اس لیے سلیب کی حدیں معلوم نہیں۔",
            evidence=ev, confidence=i.conf("category_applied"),
            remedy="Select the category printed on the bill (lifeline, protected or un-protected).",
            remedy_ur="بل پر درج کیٹیگری منتخب کریں (لائف لائن، محفوظ یا غیر محفوظ)۔",
        )

    billed_slab = money.slab_of(b.units_billed, t, applied)
    true_slab = money.slab_of(i.prorated_units, t, applied)
    boundary = money.slab_boundary_crossed(i.prorated_units, b.units_billed, t, applied)
    if boundary is not None:
        ev.append(Evidence(label="Slab ceiling crossed", value=f"{whole(boundary)} units", source="tariff"))

    if billed_slab is not None and true_slab is not None and billed_slab > true_slab:
        summary = (
            f"{whole(b.units_billed)} units were billed. Scaled to a lawful 30-day month the same usage is "
            f"{whole(i.prorated_units)} units — under the {whole(boundary)}-unit ceiling. The extra days alone pushed this "
            f"bill into a more expensive slab."
        )
        return CheckResult(
            id="slab_jump", title=title, title_ur=title_ur, status=CheckStatus.FAIL,
            rule=RULE_SLAB_JUMP, summary=summary,
            summary_ur=(
                f"{whole(b.units_billed)} یونٹس بل کیے گئے۔ قانونی 30 دن کے مہینے میں یہی استعمال "
                f"{whole(i.prorated_units)} یونٹس بنتا ہے — جو {whole(boundary)} یونٹس کی حد سے کم ہے۔ "
                f"صرف اضافی دنوں نے بل کو مہنگے سلیب میں پہنچا دیا۔"
            ),
            evidence=ev, overcharge_pkr=round(amount, 2), overcharge_basis=basis,
            confidence=i.conf("units_billed", "reading_date_previous", "reading_date_current"),
            contributes_to_claim=amount > 0,
            remedy=(
                f"Ask for re-billing on {whole(i.prorated_units)} units, which keeps the household inside the "
                f"{whole(boundary)}-unit slab."
            ),
            remedy_ur=f"{whole(i.prorated_units)} یونٹس پر دوبارہ بل بنانے کا مطالبہ کریں، جس سے گھرانہ {whole(boundary)} یونٹس کے سلیب میں رہتا ہے۔",
            request=f"Please re-issue this bill on {whole(i.prorated_units)} units, within the slab of up to "
                    f"{whole(boundary)} units.",
            request_ur=f"براہِ کرم یہ بل {whole(i.prorated_units)} یونٹس پر، {whole(boundary)} یونٹس تک کے سلیب میں دوبارہ جاری کیا جائے۔",
        )

    near = ""
    if i.billing_days and i.billing_days > t.legal_max_billing_days:
        near = " The extra days were charged, but they did not cross a slab ceiling."
    return CheckResult(
        id="slab_jump", title=title, title_ur=title_ur, status=CheckStatus.PASS,
        rule=RULE_SLAB_JUMP,
        summary=f"The billed units stay in the same slab even after scaling to 30 days.{near}",
        summary_ur="30 دن کے حساب سے دوبارہ نکالنے پر بھی یونٹس اسی سلیب میں رہتے ہیں۔",
        evidence=ev, confidence=i.conf("units_billed"),
    )


# --------------------------------------------------------------------------
# 3. protected / lifeline status
# --------------------------------------------------------------------------
def check_category_status(i: CheckInput) -> CheckResult:
    b, t = i.bill, i.tariff
    amount, basis = i.amount("protected_lifeline_status")
    applied, entitled = i.applied_category, i.entitled_category
    ev = [Evidence(label=e, value="", source="calculation") for e in i.entitlement_evidence]
    if b.category_applied_raw:
        ev.insert(0, Evidence(label="Category printed on the bill", value=b.category_applied_raw, source="bill"))
    ev.append(Evidence(label="Category applied", value=money.category_name(applied, t), source="bill"))
    ev.append(Evidence(label="Category the household qualifies for", value=money.category_name(entitled, t),
                       source="calculation"))

    title, title_ur = "Protected / lifeline status", "محفوظ / لائف لائن حیثیت"

    if applied not in t.categories or entitled not in t.categories:
        return CheckResult(
            id="protected_lifeline_status", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_CATEGORY,
            summary=(
                "The bill copy does not show the consumer category and/or six months of history, so protected or "
                "lifeline status could not be verified."
            ),
            summary_ur="بل کی نقل میں صارف کی کیٹیگری اور/یا چھ ماہ کا ریکارڈ موجود نہیں، اس لیے محفوظ یا لائف لائن حیثیت کی تصدیق نہیں ہو سکی۔",
            evidence=ev, confidence=i.conf("category_applied", "units_history_last6"),
            remedy="Provide the 12-month history printed on the bill, and tick whether any of the last six months "
                   "went above 200 units.",
            remedy_ur="بل پر درج 12 ماہ کا ریکارڈ فراہم کریں، اور بتائیں کہ گزشتہ چھ ماہ میں کسی ماہ 200 یونٹس سے زیادہ استعمال ہوا یا نہیں۔",
        )

    order = {"lifeline": 0, "protected": 1, "unprotected": 2}
    if order[entitled] < order[applied]:
        # did the extra days cause the loss of status?
        driven_by_days = (
            i.prorated_units is not None and i.prorated_units <= 200
            and b.units_billed is not None and b.units_billed > 200
            and entitled == "protected"
        )
        extra = (
            " On a lawful 30-day month this household never crossed 200 units, so the protected category should "
            "not have been lost at all." if driven_by_days else ""
        )
        return CheckResult(
            id="protected_lifeline_status", title=title, title_ur=title_ur, status=CheckStatus.FAIL,
            rule=RULE_CATEGORY,
            summary=(
                f"Billed as {money.category_name(applied, t)}, but the usage record qualifies this household as "
                f"{money.category_name(entitled, t)} ({i.entitlement_reason}).{extra}"
            ),
            summary_ur=(
                f"بل {_ur_category(applied)} نرخوں پر بنا، حالانکہ استعمال کے ریکارڈ کے مطابق یہ گھرانہ "
                f"{_ur_category(entitled)} کیٹیگری کا حقدار ہے۔"
            ),
            evidence=ev, overcharge_pkr=round(amount, 2), overcharge_basis=basis,
            confidence=i.conf("category_applied", "units_history_last6"),
            contributes_to_claim=amount > 0,
            remedy=(
                f"Ask for the bill to be re-issued at {money.category_name(entitled, t)} rates and for the "
                f"category record to be corrected for the coming months."
            ),
            remedy_ur=f"مطالبہ کریں کہ بل {_ur_category(entitled)} نرخوں پر دوبارہ جاری کیا جائے اور آنے والے مہینوں کے لیے کیٹیگری درست کی جائے۔",
            request=f"Please re-issue the bill at {money.category_name(entitled, t)} rates and correct my category "
                    f"record for the coming months.",
            request_ur=f"براہِ کرم بل {_ur_category(entitled)} نرخوں پر دوبارہ جاری کیا جائے اور آنے والے مہینوں کے لیے میری کیٹیگری کا ریکارڈ درست کیا جائے۔",
        )

    return CheckResult(
        id="protected_lifeline_status", title=title, title_ur=title_ur, status=CheckStatus.PASS,
        rule=RULE_CATEGORY,
        summary=f"Billed as {money.category_name(applied, t)} — consistent with the usage record on the bill.",
        summary_ur=f"بل {_ur_category(applied)} نرخوں پر بنا — بل پر درج استعمال کے ریکارڈ کے مطابق۔",
        evidence=ev, confidence=i.conf("category_applied", "units_history_last6"),
    )


def _ur_category(cat: str) -> str:
    return {
        "lifeline": "لائف لائن",
        "protected": "محفوظ",
        "unprotected": "غیر محفوظ",
    }.get(cat, "نامعلوم")


# --------------------------------------------------------------------------
# 4. endless average / estimated billing
# --------------------------------------------------------------------------
def check_average_billing(i: CheckInput) -> CheckResult:
    b = i.bill
    amount, basis = i.amount("average_billing")
    ev: list[Evidence] = []
    if b.billing_type_raw or b.billing_type:
        ev.append(Evidence(label="Billing type printed on the bill",
                           value=b.billing_type_raw or str(b.billing_type), source="bill"))
    if b.consecutive_estimated_bills is not None:
        ev.append(Evidence(label="Estimated bills in a row", value=str(b.consecutive_estimated_bills), source="bill"))
    ev.append(Evidence(label="Legal limit", value="at most two months of average billing for a defective meter",
                       source="tariff"))

    title, title_ur = "Average / estimated billing", "اوسط / تخمینی بلنگ"

    if b.billing_type is None and b.consecutive_estimated_bills is None:
        return CheckResult(
            id="average_billing", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_AVERAGE,
            summary="The bill does not say whether the reading was actual or estimated, so this could not be checked.",
            summary_ur="بل پر یہ درج نہیں کہ ریڈنگ اصل تھی یا تخمینی، اس لیے اس کی جانچ نہیں ہو سکی۔",
            evidence=ev, confidence=i.conf("billing_type"),
            remedy="Check the bill for the words 'actual', 'estimated' or 'defective' against the reading.",
            remedy_ur="بل پر ریڈنگ کے ساتھ درج الفاظ 'actual'، 'estimated' یا 'defective' دیکھیں۔",
        )

    estimated = b.billing_type in ("estimated", "defective_average")
    n = b.consecutive_estimated_bills
    if estimated and (n is None or n > 2):
        how_long = (
            f"{n} estimated bills in a row" if n is not None else "an estimated reading with no end in sight"
        )
        return CheckResult(
            id="average_billing", title=title, title_ur=title_ur, status=CheckStatus.FAIL,
            rule=RULE_AVERAGE,
            summary=(
                f"This bill was not read from the meter — {how_long}. A defective meter may be billed on average "
                f"for two months at most, and must then be replaced."
            ),
            summary_ur=(
                f"یہ بل میٹر کی اصل ریڈنگ پر نہیں بنا — {n if n else 'مسلسل'} تخمینی بل۔ "
                f"خراب میٹر پر زیادہ سے زیادہ دو ماہ اوسط بلنگ ہو سکتی ہے، اس کے بعد میٹر تبدیل کرنا لازمی ہے۔"
            ),
            evidence=ev, overcharge_pkr=round(amount, 2), overcharge_basis=basis,
            confidence=i.conf("billing_type", "consecutive_estimated_bills"),
            contributes_to_claim=amount > 0,
            remedy=(
                "Ask for the meter to be replaced within two billing cycles and for the estimated bills to be "
                "adjusted on actual consumption once it is."
            ),
            remedy_ur="مطالبہ کریں کہ میٹر دو بلنگ سائیکل کے اندر تبدیل کیا جائے اور تخمینی بلوں کو اصل استعمال کے مطابق درست کیا جائے۔",
            request="Please replace the meter within two billing cycles and adjust the estimated bills to actual "
                    "consumption.",
            request_ur="براہِ کرم میٹر دو بلنگ سائیکل کے اندر تبدیل کیا جائے اور تخمینی بل اصل استعمال کے مطابق درست کیے جائیں۔",
        )

    if estimated:
        return CheckResult(
            id="average_billing", title=title, title_ur=title_ur, status=CheckStatus.WARNING,
            rule=RULE_AVERAGE,
            summary=f"Estimated reading, but only {n} in a row — still inside the two-month limit. Watch the next bill.",
            summary_ur=f"ریڈنگ تخمینی ہے، مگر مسلسل صرف {n} — دو ماہ کی حد کے اندر۔ اگلے بل پر نظر رکھیں۔",
            evidence=ev, confidence=i.conf("billing_type", "consecutive_estimated_bills"),
            remedy="If the next bill is also estimated, this becomes a violation and the meter must be replaced.",
            remedy_ur="اگر اگلا بل بھی تخمینی آیا تو یہ خلاف ورزی بن جائے گی اور میٹر تبدیل کرنا لازمی ہوگا۔",
        )

    return CheckResult(
        id="average_billing", title=title, title_ur=title_ur, status=CheckStatus.PASS,
        rule=RULE_AVERAGE,
        summary="The bill was produced from an actual meter reading.",
        summary_ur="بل میٹر کی اصل ریڈنگ کی بنیاد پر بنایا گیا ہے۔",
        evidence=ev, confidence=i.conf("billing_type"),
    )


# --------------------------------------------------------------------------
# 5. advance reading — the consumer's own meter photo
# --------------------------------------------------------------------------
def check_advance_reading(i: CheckInput) -> CheckResult:
    b = i.bill
    amount, basis = i.amount("advance_reading")
    ev: list[Evidence] = []
    if b.user_meter_reading is not None:
        ev.append(Evidence(label="Your own meter reading", value=f"{whole(b.user_meter_reading)}", source="user"))
    if b.user_meter_reading_date:
        ev.append(Evidence(label="Date of your reading", value=fmt_date(b.user_meter_reading_date), source="user"))
    if b.meter_reading_current is not None:
        ev.append(Evidence(label="Reading the bill charges to", value=f"{whole(b.meter_reading_current)}", source="bill"))
    if b.meter_reading_previous is not None:
        ev.append(Evidence(label="Previous reading on the bill", value=f"{whole(b.meter_reading_previous)}", source="bill"))

    title, title_ur = "Charging beyond the meter", "میٹر سے زیادہ ریڈنگ"

    if b.user_meter_reading is None:
        return CheckResult(
            id="advance_reading", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_ADVANCE,
            summary="Add a photo of your own meter (or type its reading) and BillSahi will check whether you were "
                    "charged for units the meter has not recorded.",
            summary_ur="اپنے میٹر کی تصویر شامل کریں (یا اس کی ریڈنگ درج کریں)، بل ساہی جانچے گا کہ آپ سے ایسے یونٹس کے پیسے تو نہیں لیے گئے جو میٹر پر درج ہی نہیں۔",
            evidence=ev, confidence="medium",
            remedy="Photograph the meter so the number and the meter number are both visible, then add it here.",
            remedy_ur="میٹر کی ایسی تصویر لیں جس میں نمبر اور میٹر نمبر دونوں واضح ہوں، پھر یہاں شامل کریں۔",
        )

    if b.meter_reading_current is None:
        return CheckResult(
            id="advance_reading", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_ADVANCE,
            summary="The reading charged on the bill could not be read, so it could not be compared with your meter.",
            summary_ur="بل پر درج ریڈنگ پڑھی نہیں جا سکی، اس لیے آپ کے میٹر سے موازنہ نہیں ہو سکا۔",
            evidence=ev, confidence=i.conf("meter_reading_current"),
            remedy="Type the 'present reading' printed on the bill.",
            remedy_ur="بل پر درج 'present reading' درج کریں۔",
        )

    if float(b.user_meter_reading) < float(b.meter_reading_current) - 1.0:
        diff = float(b.meter_reading_current) - float(b.user_meter_reading)
        return CheckResult(
            id="advance_reading", title=title, title_ur=title_ur, status=CheckStatus.FAIL,
            rule=RULE_ADVANCE,
            summary=(
                f"Your meter shows {whole(b.user_meter_reading)} but the bill charges to {whole(b.meter_reading_current)} — "
                f"{whole(diff)} units the meter has not recorded."
            ),
            summary_ur=(
                f"آپ کے میٹر پر {whole(b.user_meter_reading)} درج ہے جبکہ بل {whole(b.meter_reading_current)} تک بنایا گیا ہے — "
                f"{whole(diff)} یونٹس ایسے جن کا اندراج میٹر پر موجود نہیں۔"
            ),
            evidence=ev, overcharge_pkr=round(amount, 2), overcharge_basis=basis,
            confidence=i.conf("user_meter_reading", "meter_reading_current"),
            contributes_to_claim=amount > 0,
            remedy="Send the dated photograph of your meter with the complaint and ask for the bill to be corrected "
                   "to the reading the meter actually shows.",
            remedy_ur="میٹر کی تاریخ کے ساتھ تصویر شکایت کے ساتھ بھیجیں اور مطالبہ کریں کہ بل اس ریڈنگ کے مطابق درست کیا جائے جو میٹر پر درج ہے۔",
            request="Please correct the bill to the reading my meter actually shows.",
            request_ur="براہِ کرم بل اس ریڈنگ کے مطابق درست کیا جائے جو میرے میٹر پر درج ہے۔",
        )

    return CheckResult(
        id="advance_reading", title=title, title_ur=title_ur, status=CheckStatus.PASS,
        rule=RULE_ADVANCE,
        summary=f"Your meter shows {whole(b.user_meter_reading)}, consistent with the {whole(b.meter_reading_current)} charged.",
        summary_ur=f"آپ کے میٹر پر {whole(b.user_meter_reading)} درج ہے، جو بل کی گئی ریڈنگ {whole(b.meter_reading_current)} سے مطابقت رکھتا ہے۔",
        evidence=ev, confidence=i.conf("user_meter_reading", "meter_reading_current"),
    )


# --------------------------------------------------------------------------
# 6. unusual spike  (warning only — never a claim)
# --------------------------------------------------------------------------
def check_unusual_spike(i: CheckInput) -> CheckResult:
    b = i.bill
    prev = b.previous_year_same_month_units
    if prev is None and b.units_history_12m and b.billing_month:
        prev = b.units_history_12m.get(_same_month_last_year_key(b.billing_month))
    ev: list[Evidence] = []
    if b.units_billed is not None:
        ev.append(Evidence(label="Units this month", value=f"{whole(b.units_billed)}", source="bill"))
    if prev is not None:
        ev.append(Evidence(label="Same month last year", value=f"{whole(prev)} units", source="bill"))
    ev.append(Evidence(label="Threshold used", value="1.5x the same month last year", source="calculation"))

    title, title_ur = "Unusual rise in usage", "استعمال میں غیر معمولی اضافہ"

    if prev is None or not prev or b.units_billed is None:
        return CheckResult(
            id="unusual_spike", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_SPIKE,
            summary="Last year's figure for the same month is not on this copy, so no comparison was made.",
            summary_ur="اس نقل میں گزشتہ سال اسی مہینے کا عدد موجود نہیں، اس لیے موازنہ نہیں کیا گیا۔",
            evidence=ev, confidence="medium",
            remedy="The 12-month history printed on the bill contains last year's figure for this month.",
            remedy_ur="بل پر درج بارہ ماہ کے ریکارڈ میں گزشتہ سال اسی مہینے کا عدد موجود ہوتا ہے۔",
        )

    # An unclear, unconfirmed figure is a question for the household, not a finding.
    if i.confidence.get("previous_year_same_month_units", 1.0) < 0.75:
        return CheckResult(
            id="unusual_spike", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_SPIKE,
            summary=f"Last year's figure for this month looks like {whole(prev)} units, but it was not read clearly. "
                    f"Please confirm it before the comparison is made.",
            summary_ur=f"گزشتہ سال اسی مہینے کا عدد {whole(prev)} یونٹس لگتا ہے، مگر واضح نہیں پڑھا گیا۔ "
                       f"موازنے سے پہلے اس کی تصدیق کریں۔",
            evidence=ev, confidence="low",
            remedy="Go back to the details, open “More fields”, and correct or confirm “Same month last year”.",
            remedy_ur="معلومات والے صفحے پر واپس جائیں، ”مزید معلومات“ کھولیں اور ”گزشتہ سال اسی مہینے“ کا عدد درست کریں یا اس کی تصدیق کریں۔",
        )

    ratio = float(b.units_billed) / float(prev)
    if ratio > 1.5:
        return CheckResult(
            id="unusual_spike", title=title, title_ur=title_ur, status=CheckStatus.WARNING,
            rule=RULE_SPIKE,
            summary=(
                f"{whole(b.units_billed)} units is {ratio:.1f} times the {whole(prev)} units used in the same month last year. "
                f"This is not a violation on its own — but check it against your own meter."
            ),
            summary_ur=(
                f"{whole(b.units_billed)} یونٹس گزشتہ سال اسی مہینے کے {whole(prev)} یونٹس سے {ratio:.1f} گنا زیادہ ہے۔ "
                f"یہ بذات خود خلاف ورزی نہیں — مگر اپنے میٹر سے ضرور ملائیں۔"
            ),
            evidence=ev, confidence=i.conf("units_billed", "previous_year_same_month_units"),
            remedy="Compare the reading with your meter, and check whether the billing period was longer than 30 days.",
            remedy_ur="ریڈنگ اپنے میٹر سے ملائیں، اور دیکھیں کہ بلنگ کی مدت 30 دن سے زیادہ تو نہیں تھی۔",
        )

    return CheckResult(
        id="unusual_spike", title=title, title_ur=title_ur, status=CheckStatus.PASS,
        rule=RULE_SPIKE,
        summary=f"{whole(b.units_billed)} units against {whole(prev)} in the same month last year — within the expected range.",
        summary_ur=f"{whole(b.units_billed)} یونٹس، گزشتہ سال اسی مہینے کے {whole(prev)} یونٹس کے مقابلے — معمول کی حد کے اندر۔",
        evidence=ev, confidence=i.conf("units_billed", "previous_year_same_month_units"),
    )


def _same_month_last_year_key(billing_month: str) -> str:
    """'Dec-2026' -> 'Dec-2025'."""
    parts = billing_month.replace("_", "-").split("-")
    if len(parts) == 2 and parts[1].isdigit():
        return f"{parts[0]}-{int(parts[1]) - 1}"
    return billing_month


# --------------------------------------------------------------------------
# 7. bill arithmetic  (extra sanity check)
# --------------------------------------------------------------------------
def check_bill_arithmetic(i: CheckInput) -> CheckResult:
    b = i.bill
    ev: list[Evidence] = []
    if b.meter_reading_previous is not None:
        ev.append(Evidence(label="Previous reading", value=f"{whole(b.meter_reading_previous)}", source="bill"))
    if b.meter_reading_current is not None:
        ev.append(Evidence(label="Present reading", value=f"{whole(b.meter_reading_current)}", source="bill"))
    if b.units_billed is not None:
        ev.append(Evidence(label="Units billed", value=f"{whole(b.units_billed)}", source="bill"))

    title, title_ur = "Bill arithmetic", "بل کا حساب"

    if None in (b.meter_reading_previous, b.meter_reading_current, b.units_billed):
        return CheckResult(
            id="bill_arithmetic", title=title, title_ur=title_ur, status=CheckStatus.NEEDS_DATA,
            rule=RULE_ARITHMETIC,
            summary="The two readings and the units billed are not all legible, so the arithmetic could not be checked.",
            summary_ur="دونوں ریڈنگز اور بل کے یونٹس مکمل طور پر پڑھے نہیں جا سکے، اس لیے حساب کی جانچ نہیں ہو سکی۔",
            evidence=ev, confidence=i.conf("meter_reading_previous", "meter_reading_current", "units_billed"),
            remedy="Enter the previous reading, the present reading and the units printed on the bill.",
            remedy_ur="پچھلی ریڈنگ، موجودہ ریڈنگ اور بل پر درج یونٹس درج کریں۔",
        )

    expected = float(b.meter_reading_current) - float(b.meter_reading_previous)
    actual = float(b.units_billed)
    if abs(expected - actual) > 1.0:
        amount, basis = i.amount("bill_arithmetic")
        return CheckResult(
            id="bill_arithmetic", title=title, title_ur=title_ur, status=CheckStatus.FAIL,
            rule=RULE_ARITHMETIC,
            summary=(
                f"The readings differ by {whole(expected)} units, but {whole(actual)} units were billed — a difference of "
                f"{actual - expected:+.0f} units."
            ),
            summary_ur=(
                f"دونوں ریڈنگز کا فرق {whole(expected)} یونٹس ہے، مگر بل {whole(actual)} یونٹس کا بنا — "
                f"{actual - expected:+.0f} یونٹس کا فرق۔"
            ),
            evidence=ev, overcharge_pkr=round(amount, 2), overcharge_basis=basis,
            confidence=i.conf("meter_reading_previous", "meter_reading_current", "units_billed"),
            contributes_to_claim=amount > 0,
            remedy="Ask LESCO to reconcile the units charged with the two readings printed on the same bill.",
            remedy_ur="لیسکو سے مطالبہ کریں کہ بل پر درج دونوں ریڈنگز کے مطابق یونٹس درست کیے جائیں۔",
            request="Please correct the units charged to match the two readings printed on the bill.",
            request_ur="براہِ کرم چارج کیے گئے یونٹس بل پر درج دونوں ریڈنگز کے مطابق درست کیے جائیں۔",
        )

    return CheckResult(
        id="bill_arithmetic", title=title, title_ur=title_ur, status=CheckStatus.PASS,
        rule=RULE_ARITHMETIC,
        summary=f"{whole(b.meter_reading_current)} minus {whole(b.meter_reading_previous)} equals the {whole(actual)} units billed.",
        summary_ur=f"{whole(b.meter_reading_current)} میں سے {whole(b.meter_reading_previous)} منہا کریں تو بل کے {whole(actual)} یونٹس بنتے ہیں۔",
        evidence=ev, confidence=i.conf("meter_reading_previous", "meter_reading_current", "units_billed"),
    )


ALL_CHECKS = (
    check_billing_period,
    check_slab_jump,
    check_category_status,
    check_average_billing,
    check_advance_reading,
    check_unusual_spike,
    check_bill_arithmetic,
)
