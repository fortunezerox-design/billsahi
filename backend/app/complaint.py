"""Build the complaint letter from fixed templates. No AI here.

The reference number is typed by the user for this request only: it goes into the
returned text and nowhere else (never stored, never logged).
Wording: "possible violation", with evidence. Never accusatory.
"""

from datetime import date

from app.models import BillData
from app.rules import (
    Config,
    _cfg,
    estimate_overcharge,
    longest_average_run,
    normalized_units,
    period_days,
    residential_category,
    run_all_checks,
    slab_thresholds,
)

MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July",
             "August", "September", "October", "November", "December"]
MONTHS_UR = ["جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون", "جولائی",
             "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر"]
CATEGORY_UR = {"lifeline": "لائف لائن", "protected": "پروٹیکٹڈ", "normal": "نارمل (غیر پروٹیکٹڈ)"}

# Unicode bidi controls so Urdu plain text displays right-to-left and
# numbers/dates/reference numbers inside it are not reordered.
RLM = "\u200f"            # right-to-left mark, starts each Urdu line
LRI, PDI = "\u2066", "\u2069"  # isolate a left-to-right run


def ltr(value) -> str:
    return f"{LRI}{value}{PDI}"


def month_name(billing_month: str, names: list[str]) -> str:
    year, month = billing_month.split("-")
    return f"{names[int(month) - 1]} {year}"


# ---------- Urdu rule text ----------

URDU_TITLE = {
    "R1": "بلنگ مدت کی طوالت",
    "R2": "طویل بلنگ مدت کی وجہ سے سلیب میں اضافہ",
    "R3": "پروٹیکٹڈ/لائف لائن حیثیت کا خاتمہ",
    "R4": "میٹر ریڈنگ کی تصویر",
    "R5": "مسلسل اوسط (ایوریج) بلنگ",
    "R6": "ایڈوانس (بڑھی ہوئی) ریڈنگ",
}


def urdu_basis(rule_id: str, cfg: Config) -> str:
    res, std = cfg["residential"], cfg["billing"]["standard_period_days"]
    return {
        "R1": f"ٹیرف کی شرائط: بلنگ کا مہینہ {ltr(cfg['billing']['max_period_days'])} دن یا اس سے کم ہوتا ہے۔",
        "R2": f"سلیب کی حدیں {ltr(std)} دن کے مہینے پر لاگو ہوتی ہیں؛ اضافی دنوں کی وجہ سے یونٹ اگلے سلیب میں نہیں جانے چاہئیں۔",
        "R3": (f"رہائشی ٹیرف: لائف لائن {ltr(res['lifeline']['max_units'])} یونٹ تک، "
               f"پروٹیکٹڈ {ltr(res['protected']['max_units'])} یونٹ تک۔"),
        "R4": f"کنزیومر سروس مینوئل (CSM) شق {ltr('6.1.3')}: بل پر میٹر ریڈنگ کی تصویر ہونا لازمی ہے۔",
        "R5": (f"کنزیومر سروس مینوئل (CSM): خراب میٹر تبدیل کیا جائے؛ مسلسل "
               f"{ltr(cfg['rules']['max_consecutive_average_bills'])} سے زیادہ اوسط بل نہیں بھیجے جا سکتے۔"),
        "R6": f"کنزیومر سروس مینوئل (CSM) شق {ltr('6.1')}: بل اصل میٹر ریڈنگ کے مطابق بنایا جائے۔",
    }[rule_id]


def urdu_evidence(rule_id: str, bill: BillData, cfg: Config) -> str:
    days = period_days(bill)
    std = cfg["billing"]["standard_period_days"]
    norm = normalized_units(bill.units_billed, days, cfg)
    if rule_id == "R1":
        return (f"ریڈنگ {ltr(bill.prev_reading_date)} سے {ltr(bill.reading_date)} تک، یعنی {ltr(days)} دن۔ "
                f"یہ {ltr(cfg['billing']['max_period_days'])} دن کی حد سے زیادہ ہے اور اضافی دنوں کی وجہ سے "
                f"بل زیادہ سلیب یا کیٹیگری میں چلا گیا۔")
    if rule_id == "R2":
        crossed = [t for t in slab_thresholds(cfg) if norm <= t < bill.units_billed]
        return (f"{ltr(days)} دنوں میں {ltr(bill.units_billed)} یونٹ، یعنی {ltr(std)} دن کے حساب سے تقریباً "
                f"{ltr(f'{norm:.1f}')} یونٹ۔ بل کیے گئے یونٹ سلیب کی حد {ltr(', '.join(map(str, crossed)))} سے آگے نکل گئے۔")
    if rule_id == "R3":
        cat_norm = CATEGORY_UR[residential_category(norm, bill.history, cfg)]
        cat_billed = CATEGORY_UR[residential_category(bill.units_billed, bill.history, cfg)]
        return (f"معیاری مہینے کے حساب سے {ltr(f'{norm:.1f}')} یونٹ پر صارف {cat_norm} کیٹیگری میں آتا ہے، "
                f"لیکن {ltr(days)} دنوں کے {ltr(bill.units_billed)} یونٹ کی وجہ سے {cat_billed} کیٹیگری لگائی گئی۔ "
                f"پروٹیکٹڈ حیثیت ختم ہونے سے آئندہ بل بھی بڑھ سکتے ہیں۔")
    if rule_id == "R4":
        if not bill.snapshot_present:
            return "بل پر میٹر ریڈنگ کی تصویر موجود نہیں۔"
        return (f"میٹر کی تصویر میں ریڈنگ {ltr(bill.snapshot_reading)} ہے جبکہ بل پر موجودہ ریڈنگ "
                f"{ltr(bill.present_reading)} درج ہے۔")
    if rule_id == "R5":
        run = longest_average_run(bill.history)
        return f"مسلسل {ltr(len(run))} مہینے اوسط بل بھیجے گئے: {ltr(', '.join(run))}۔"
    if rule_id == "R6":
        diff = bill.present_reading - (bill.user_meter_reading or 0)
        return (f"صارف کے میٹر پر ریڈنگ {ltr(bill.user_meter_reading)} ہے جو بل کی موجودہ ریڈنگ "
                f"{ltr(bill.present_reading)} سے {ltr(diff)} یونٹ کم ہے۔")
    raise ValueError(f"No Urdu template for {rule_id}")


# ---------- letters ----------

def _overcharge_lines(oc: dict) -> tuple[str, str]:
    amount = oc.get("estimated_overcharge")
    if not amount:
        return ("Please recalculate the bill; the excess amount should be worked out by LESCO.",
                "براہ کرم بل دوبارہ شمار کیا جائے؛ زائد رقم کا تعین لیسکو کرے۔")
    figure = f"{oc['currency']} {amount:,.2f}"
    en = f"Estimated overcharge (energy charge only, excluding taxes): {figure}."
    ur = f"اندازاً زائد وصولی (صرف انرجی چارجز، ٹیکس کے بغیر): {ltr(figure)}۔"
    if oc.get("is_illustrative"):
        en += " This estimate uses illustrative rates and should be confirmed by LESCO."
        ur += " یہ اندازہ مثالی نرخوں پر مبنی ہے، اس کی تصدیق لیسکو کرے۔"
    return en, ur


def _english(bill, ref, flags, oc, today) -> str:
    month = month_name(bill.billing_month, MONTHS_EN)
    items = "\n\n".join(
        f"{i}. Possible violation: {r['title']}\n   Rule: {r['basis']}\n   Evidence: {r['evidence']}"
        for i, r in enumerate(flags, 1)
    )
    oc_line, _ = _overcharge_lines(oc)
    return f"""To: The Customer Services Manager
Lahore Electric Supply Company (LESCO)

Date: {today.isoformat()}
Subject: Request for correction of electricity bill - Reference No. {ref}, {month}

Dear Sir/Madam,

This is a request about the electricity bill for {month}, reference number {ref}. A check of the bill against the NEPRA tariff terms and the Consumer Service Manual found the following possible violations:

{items}

{oc_line}

I request that the bill be checked and corrected, and that any amount charged in excess be adjusted in the account.

If this complaint is not resolved, it can be escalated to NEPRA (National Electric Power Regulatory Authority).

Yours faithfully,

Signature: ______________
Name: ______________
Contact number: ______________
"""


def _urdu(bill, ref, flags, oc, today, cfg) -> str:
    month = month_name(bill.billing_month, MONTHS_UR)
    items = []
    for i, r in enumerate(flags, 1):
        rid = r["rule_id"]
        items.append(
            f"{ltr(i)}۔ ممکنہ خلاف ورزی: {URDU_TITLE[rid]}\n"
            f"قاعدہ: {urdu_basis(rid, cfg)}\n"
            f"ثبوت: {urdu_evidence(rid, bill, cfg)}"
        )
    _, oc_line = _overcharge_lines(oc)
    text = f"""بخدمت: کسٹمر سروسز منیجر
لاہور الیکٹرک سپلائی کمپنی (لیسکو)

تاریخ: {ltr(today.isoformat())}
موضوع: بجلی کے بل کی درستگی کی درخواست - ریفرنس نمبر {ltr(ref)}، {month}

جناب/محترمہ،

یہ درخواست {month} کے بجلی کے بل، ریفرنس نمبر {ltr(ref)}، کے بارے میں ہے۔ نیپرا کی ٹیرف شرائط اور کنزیومر سروس مینوئل کے مطابق بل کی جانچ میں درج ذیل ممکنہ خلاف ورزیاں سامنے آئی ہیں:

{chr(10).join(items)}

{oc_line}

گزارش ہے کہ بل کی جانچ کر کے اسے درست کیا جائے اور زائد وصول شدہ رقم اکاؤنٹ میں ایڈجسٹ کی جائے۔

اگر یہ شکایت حل نہ ہوئی تو اسے نیپرا (نیشنل الیکٹرک پاور ریگولیٹری اتھارٹی) کے پاس لے جایا جا سکتا ہے۔

والسلام،

دستخط: ______________
نام: ______________
رابطہ نمبر: ______________
"""
    # Start every non-empty line with a right-to-left mark.
    return "\n".join(RLM + line if line else line for line in text.split("\n"))


def build_complaint(bill: BillData, reference_no: str, cfg: Config | None = None,
                    today: date | None = None) -> dict:
    cfg = _cfg(cfg)
    today = today or date.today()
    ref = " ".join(reference_no.split())
    flags = [r for r in run_all_checks(bill, cfg) if r["status"] == "FLAG"]
    if not flags:
        return {"has_flags": False, "flag_count": 0, "english": None, "urdu": None,
                "message": "No possible violations were found, so no complaint was generated."}
    oc = estimate_overcharge(bill, cfg)
    return {
        "has_flags": True,
        "flag_count": len(flags),
        "english": _english(bill, ref, flags, oc, today),
        "urdu": _urdu(bill, ref, flags, oc, today, cfg),
        "urdu_lang": "ur",
        "urdu_dir": "rtl",
    }
