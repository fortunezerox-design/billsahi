"""Deterministic LESCO bill parser.

This is the no-AI path, and it is a real one: given the text of a bill — from a
PDF's text layer or from local OCR of a photograph — it finds the labels the
Consumer Service Manual 6.4.1 requires every bill to carry and pulls the values
out. It works on English and Urdu labels, on the layouts LESCO and the other
DISCOs actually print, and on the mess OCR makes of a phone photo.

Three things make it survive contact with real bills rather than only our samples:

  1. **Label and value are often on different lines.** Text extracted from a PDF or
     from OCR very frequently gives "PREVIOUS READING" on one line and "18420" on
     the next. Every field therefore tries the same line first, then the next one.

  2. **Labels vary between bills.** "PRESENT READING", "PRES READING", "CURRENT
     METER READING" and "PRESENT METER READING" are all the same field. Each field
     carries a list of the wordings actually printed on Pakistani bills.

  3. **OCR mangles digits.** A token that is numeric apart from an O, l, S or B is
     repaired before it is read — carefully, and only inside numbers.

Every value carries a confidence, and anything questionable goes back to the
household to confirm. See `validate.py` for what happens next.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Optional

from ..schemas import BillData, Category, FieldConfidence

MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}
MONTH_UR = {
    "جنوری": 1, "فروری": 2, "مارچ": 3, "اپریل": 4, "مئی": 5, "جون": 6,
    "جولائی": 7, "اگست": 8, "ستمبر": 9, "اکتوبر": 10, "نومبر": 11, "دسمبر": 12,
}
URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# characters OCR confuses with digits, repaired only inside a numeric token
OCR_DIGIT_FIXES = str.maketrans("OoQIl|SsBb", "0001115588")


def _clean(text: str) -> str:
    text = text.translate(URDU_DIGITS)
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2018", "'").replace("\u2019", "'")
    return text


CONFUSABLES = set("OoQIl|SsBb")
MONTH_NAMES = set(MONTHS) | set(MONTH_UR)


def _repair_number(token: str) -> str:
    """'1O,4S2' -> '10,452'.

    Applied only when every letter in the token is one OCR actually confuses with a
    digit, and never when the token contains a month name — repairing '12-NOV-2026'
    into '12-N0V-2026' would destroy the date it was meant to save.
    """
    token = token.strip()
    if not token:
        return token
    letters = [ch for ch in token if ch.isalpha()]
    digits = sum(ch.isdigit() for ch in token)
    if not (digits and letters):
        return token
    if any(ch not in CONFUSABLES for ch in letters):
        return token
    upper = token.upper()
    if any(month in upper for month in MONTH_NAMES):
        return token
    if len(letters) <= max(2, len(token) // 3):
        return token.translate(OCR_DIGIT_FIXES)
    return token


def _num(raw: Optional[str]) -> Optional[float]:
    """Reads a number out of whatever OCR produced.

    OCR turns "3,768.89" into "3.,768.89" often enough that a naive pattern reads it
    as 3. So: keep digits, dots, commas and a leading minus, drop everything else,
    then treat the LAST dot as the decimal point."""
    if raw is None:
        return None
    text = _repair_number(str(raw)).strip()
    text = re.sub(r"[^0-9.,\-]", "", text).replace(",", "")
    if not text:
        return None
    negative = text.startswith("-")
    text = text.replace("-", "")
    if text.count(".") > 1:
        head, _, tail = text.rpartition(".")
        text = head.replace(".", "") + "." + tail      # 3.768.89 -> 3768.89
    if text.startswith("."):
        text = "0" + text
    try:
        value = float(text)
    except ValueError:
        return None
    return -value if negative else value


def _date(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    raw = _repair_number(raw).strip().upper().replace(".", "-")
    raw = re.sub(r"\s+", "-", raw)
    for fmt in ("%d-%b-%Y", "%d-%b-%y", "%d-%B-%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d",
                "%d-%m-%y", "%d-%B-%y", "%d-%b-%y.", "%d%b%Y", "%d%b%y",
                "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    mf = re.match(r"([A-Z]{3,9})[-/\s](\d{1,2}),?\s*[-/\s](\d{2,4})$", raw)
    if mf and mf.group(1)[:3] in MONTHS:
        day, mon, yr = int(mf.group(2)), MONTHS[mf.group(1)[:3]], int(mf.group(3))
        yr = yr + 2000 if yr < 100 else yr
        try:
            return date(yr, mon, day)
        except ValueError:
            return None
    m = re.match(r"(\d{1,2})[-/\s.]?([A-Z]{3})[-/\s.]?(\d{2,4})$", raw)
    if m and m.group(2)[:3] in MONTHS:
        day, mon, yr = int(m.group(1)), MONTHS[m.group(2)[:3]], int(m.group(3))
        yr = yr + 2000 if yr < 100 else yr
        try:
            return date(yr, mon, day)
        except ValueError:
            return None
    return None


# separators are optional: OCR routinely merges "12 NOV 26" into "12NOV26"
# Month-first needs a comma or a 4-digit year, otherwise "DEC 26" (the billing
# month) would be misread as a date.
DATE_PAT = (r"(\d{1,2}[-/.\s]?[A-Z]{3,9}[-/.\s]?\d{2,4}"
            r"|[A-Z]{3,9}[-/\s]\d{1,2},[-/\s]\d{2,4}"
            r"|[A-Z]{3,9}[-/\s]\d{1,2}[-/\s]\d{4}\b"
            r"|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{4}-\d{2}-\d{2})")
NUM_PAT = r"(-?[\d][\d.,]*\d|\d)"


class BillTextParser:
    def __init__(self, text: str):
        self.raw = text or ""
        self.text = _clean(self.raw)
        self.upper = re.sub(r"[ \t]+", " ", self.text).upper()
        self.lines = [ln.strip() for ln in self.upper.splitlines()]
        self.found: dict[str, tuple[Any, float]] = {}
        self.meter_rows: list[tuple[float, float, float, bool]] = []
        self.mf_table = False

    # -- finding a value -------------------------------------------------
    def _search(self, labels: list[str], value_pat: str, conf: float,
                gap: Optional[str] = None, text: bool = False) -> Optional[re.Match]:
        """Find a value that follows its label.

        Two different rules, because numbers and words misbehave differently:

        * **Numbers and dates** — the gap may cross spaces, punctuation, stray words
          and a line break. Extracted text routinely prints "TOTAL PAYABLE WITHIN DUE
          DATE" on one line and "Rs 10,989.20" on the next. The gap may not contain a
          digit, so a field can never reach across another field's number to find its own.

        * **Text** (a name, an address, a sub-division) — the gap is whitespace and
          punctuation only. A looser gap would let "SUB DIVISION" skip past "ICHRA" and
          capture whatever word came after it, which is how a name becomes "Ess".
        """
        # a caller-supplied gap always wins; otherwise text is strict and numbers are lenient
        pat_gap = gap if gap is not None else (r"[\s:\.\-|]{0,6}" if text else r"[^\d]{0,20}")
        for label in labels:
            m = re.search(label + pat_gap + value_pat, self.upper)
            if m:
                return m
        return None

    def _number_field(self, field: str, labels: list[str], conf: float = 0.93,
                      gap: Optional[str] = None) -> Optional[float]:
        m = self._search(labels, NUM_PAT, conf, gap)   # gap=None -> _search's own default
        if not m:
            return None
        val = _num(m.group(1))
        if val is None:
            return None
        self.found[field] = (val, conf)
        return val

    def _money_on_following_line(self, labels: list[str]) -> Optional[float]:
        """Finds an amount printed under its label when the columns have been scrambled.

        OCR reads across the columns of a bill, so a label and its amount can end up
        separated by a line belonging to a different box entirely:

            FUEL ADJUSTMENT
            METER LES5530118     <- belongs to the snapshot box
            650.30               <- this is the fuel adjustment

        So: find the label's line, then take the first line within the next three
        that is *nothing but* an amount."""
        for label in labels:
            try:
                pattern = re.compile(label, re.IGNORECASE)
            except re.error:
                continue
            for i, line in enumerate(self.lines):
                if not pattern.search(line):
                    continue
                if re.search(r"\d", pattern.sub("", line)):     # value already on this line
                    continue
                for candidate in self.lines[i + 1:i + 4]:
                    stripped = candidate.strip()
                    if re.fullmatch(r"(?:RS\.?|PKR)?\s*-?[\d][\d.,]*\s*(?:ONLY|/-)?", stripped):
                        value = _num(stripped)
                        if value is not None:
                            return value
        return None

    def _money_after_label(self, labels: list[str]) -> Optional[float]:
        """First decimal amount after a charge label on the same line.

        Handles OCR like "NETELECTNCTY CHARGES 7H 8,458.16ADJUSTMENTS" where a
        strict gap fails: scan the tokens after the label and take the first
        that looks like money (carries a decimal point or a thousands comma)."""
        for label in labels:
            try:
                pattern = re.compile(label, re.IGNORECASE)
            except re.error:
                continue
            for line in self.lines:
                m = pattern.search(line)
                if not m:
                    continue
                toks = line[m.end():].split()
                int_candidate = None
                for ti, tok in enumerate(toks):
                    t = tok.strip("():,;|")
                    if t.endswith("%"):
                        continue
                    if ti + 1 < len(toks) and toks[ti + 1].strip("():,;|").startswith("%"):
                        continue    # "84.05 %" is a percentage fragment, not a charge
                    if not re.search(r"\d", t):
                        continue
                    if _date(t) is not None:
                        continue
                    v = _num(t)
                    if v is None or not (0 < v <= 2_000_000):
                        continue
                    if "." in t or "," in t:
                        return v
                    if int_candidate is None and v >= 100:
                        int_candidate = v   # whole-rupee amount ("| 798"): use only if no decimal follows
                if int_candidate is not None:
                    return int_candidate
        return None

    # -- table-aware helpers (real bills are grids, not label:value lines) -----
    def _window_for(self, label_pat: str, after: int = 2, before: int = 0) -> str:
        """Lines around the first line carrying a label — used to scope a search
        to the part of the bill that actually decides it, instead of the whole
        document (footers mention every category word there is)."""
        pattern = re.compile(label_pat, re.IGNORECASE)
        for i, line in enumerate(self.lines):
            if pattern.search(line):
                lo = max(0, i - before)
                return "\n".join(self.lines[lo:i + after + 1])
        return ""

    def _following_line_value(self, labels: list[str], value_pat: str,
                              max_ahead: int = 2) -> Optional[re.Match]:
        """Search the 1–2 lines after a label's line.

        In a header strip the label is followed by *other labels*, so a strict
        same-line search fails and a loose search grabs the wrong column. The
        value is on the next line — take the first match there, in order."""
        for label in labels:
            try:
                pattern = re.compile(label, re.IGNORECASE)
            except re.error:
                continue
            for i, line in enumerate(self.lines):
                if not pattern.search(line):
                    continue
                for nxt in self.lines[i + 1:i + 1 + max_ahead]:
                    m = re.search(value_pat, nxt)
                    if m:
                        return m
        return None

    def _pure_numbers(self, line: str) -> list[float]:
        """Numbers on a line, ignoring dates and alphanumeric tokens (meter numbers)."""
        cleaned = re.sub(DATE_PAT, " ", line)
        out: list[float] = []
        for token in cleaned.split():
            token = token.strip("():,;|")
            if re.fullmatch(r"-?[\d][\d.,]*", token):
                val = _num(token)
                if val is not None:
                    out.append(val)
        return out

    def _name_address_block(self) -> tuple[Optional[str], Optional[str], Optional[str]]:
        """NAME & ADDRESS printed as stacked lines:

            NAME & ADDRESS
            MUHAMMAD ISHAQ
            73-B GOR 3 SHADMAN LAHORE

        or name and address sharing one line. The generic searches capture the
        name line as the "address", so this block reader runs when they miss.

        OCR of the newer LESCO layout merges every identity column onto one
        line — "ABRAR HUSSAIN S/O IMTIAZ HUSSAIN BADIAN ROAD | DOMESTIC |
        A-1B(03)T | 16SEP26 ..." — so segments belonging to other columns
        (tariff category, tariff code, dates) are dropped, and what remains is
        split at "S/O": "person S/O father-name" plus a two-token tail is the
        sub-division sharing the line. Returns (name, address, sub_division).
        """
        label_re = re.compile(r"(?:CONSUMER\s*)?NAME\s*(?:&|AND)?\s*ADDRESS|NAME\s*OF\s*CONSUMER|CONSUMER\s*NAME")
        skip_re = re.compile(r"REFERENCE|METER\s*(?:NO|NUMBER)|SUB\s*DIVISION|TARIFF|CONSUMER\s*ID|BILL\s*MONTH|FEEDER|TRANSFORMER|CATEGORY")
        other_label_re = re.compile(r"^\s*(?:SUB\s*DIVISION|TARIFF|REFERENCE|CONSUMER\s*ID|METER|FEEDER|TRANSFORMER|CATEGORY|BILL\s*MONTH)\b")
        date_label_re = re.compile(r"^(?:ISSUE\s*DATE|DUE\s*DATE|READING\s*DATE)\s*$")
        tariff_code_re = re.compile(r"^[A-Z]-\d{1,2}[A-Z]?\(?\d{0,2}\)?T?$")
        tariff_word_re = re.compile(r"^(DOMESTIC|COMMERCIAL)$")

        def _clean_segment(seg: str) -> str:
            seg = re.sub(DATE_PAT, " ", seg)
            return re.sub(r"\s{2,}", " ", seg).strip(" ,.-")

        def _split_so(segment: str) -> tuple[str, Optional[str]]:
            toks = segment.split()
            for marker in ("S/O", "D/O", "W/O", "C/O"):
                if marker in toks:
                    idx = toks.index(marker)
                    after = toks[idx + 1:]
                    if len(after) == 3 and re.search(r"(ROAD|TOWN|AREA|COLONY|BAZAR|MARKET|NAGAR)$", after[-1]):
                        # "BADIANROAD" — a place name fused with its suffix, sharing
                        # the line after the father's two-token name
                        return " ".join(toks[:idx + 3]), after[-1]
                    if len(after) >= 4:
                        tail = after[2:]
                        while tail and (tariff_code_re.match(tail[-1].replace(" ", ""))
                                        or tariff_word_re.match(tail[-1])):
                            tail = tail[:-1]
                        return " ".join(toks[:idx + 3]), (" ".join(tail) or None)
                    return segment, None
            return segment, None

        for i, line in enumerate(self.lines):
            m = label_re.search(line)
            if not m:
                continue
            remainder = line[m.end():].strip(" :.-|")
            following = [ln.strip() for ln in self.lines[i + 1:i + 6] if ln.strip()]
            name: Optional[str] = None
            address: Optional[str] = None
            subdivision: Optional[str] = None
            used_following = -1

            candidate: Optional[str] = None
            if remainder and not other_label_re.match(remainder):
                candidate = remainder            # value follows its label on one line
            else:
                for j, cand in enumerate(following):
                    if "|" not in cand and (skip_re.search(cand) or date_label_re.match(cand)):
                        if j <= 1:
                            continue           # an intervening label row — values are lower
                        break
                    candidate = cand
                    used_following = j
                    break

            if candidate:
                segments = [_clean_segment(seg) for seg in candidate.split("|")]
                text_segments = [seg for seg in segments
                                 if len(seg) >= 3
                                 and not tariff_code_re.match(seg.replace(" ", ""))
                                 and not tariff_word_re.match(seg)]
                if text_segments:
                    first = text_segments[0]
                    dm = re.search(r"\b\d{1,4}-[A-Z]\b|\b\d{1,4}\s+[A-Z]{1,3}\s+(?:ROAD|STREET|ST|LANE|BAZAR|MARKET)\b", first)
                    head = first[:dm.start()].strip(" ,.-") if dm else first
                    name, subdivision = _split_so(head)
                    if dm and not subdivision:
                        address = first[dm.start():].strip(" ,.-")
                    if len(text_segments) > 1 and not subdivision and re.search(r"SUB\s*DIVISION", line):
                        subdivision = text_segments[1]

            address_idx = -1
            if name and not address:
                for k, cand in enumerate(following[used_following + 1:], start=used_following + 1):
                    for seg in cand.split("|"):
                        seg = seg.strip()
                        if not seg or skip_re.search(seg) or date_label_re.match(seg) \
                                or re.search(r"DUE\s*DATE|ISSUE\s*DATE|PAYABLE", seg):
                            continue
                        cleaned = _clean_segment(seg)
                        if len(cleaned) >= 6 and (re.search(r"\d", cleaned) or len(cleaned.split()) >= 4):
                            address = cleaned
                            address_idx = k
                            break
                    if address:
                        break

            # Wrapped lines: the father's second name often opens the next OCR
            # line ("…S/O IMTIAZ" / "HUSSAIN, 161-D …"), and the city tail of the
            # address sits alone on the line after ("LAHORE"). Complete both.
            if name and address:
                _toks = name.upper().split()
                for _marker in ("S/O", "D/O", "W/O", "C/O"):
                    if _marker in _toks and len(_toks) - _toks.index(_marker) - 1 == 1:
                        _mm = re.match(r"^([A-Z][A-Z]+(?: [A-Z]+){0,2}),\s+(?=\d)", address.upper())
                        if _mm:
                            name = name + " " + _mm.group(1)
                            address = address[_mm.end():].strip(" ,.-")
                        break
                if 0 <= address_idx + 1 < len(following):
                    _nxt = following[address_idx + 1].split("|")[0].strip()
                    if (re.fullmatch(r"[A-Z][A-Z ]{2,24}", _nxt)
                            and not skip_re.search(_nxt) and not date_label_re.match(_nxt)
                            and not re.search(r"PAYABLE|DUE\s*DATE|ISSUE\s*DATE|METER\s*INFO|BILL\s*HISTORY|BILL\s*CHARGES", _nxt)):
                        address = address + " " + _nxt
            return (name.title() if name else None,
                    address.title() if address else None,
                    subdivision.title() if subdivision else None)
        return None, None, None

    def _scan_strip_values(self, values_line: str) -> tuple[list, Optional[tuple[str, str]], list[float]]:
        """Tokenise a header-strip values line left to right.

        Pattern-matching across the whole line misreads at token boundaries:
        in "DEC 26 DEC 12, 2026" a regex happily matches "26 DEC 12" as a date.
        A scanner that consumes tokens in order cannot do that: DEC+26 is the
        billing month, then DEC 12, 2026 is the reading date.
        Returns (dates, (month, year)|None, leftover pure numbers)."""
        tokens = [t for t in values_line.split() if t.strip("():,;|")]
        dates: list = []
        month_year: Optional[tuple[str, str]] = None
        leftover: list[float] = []
        i = 0
        month_first_re = re.compile(
            r"^([A-Z]{3,9})[-/\s](\d{1,2}),(?:\s*)[-/\s]?(\d{2,4})$"
            r"|^([A-Z]{3,9})[-/\s](\d{1,2})[-/\s](\d{4})$")
        day_first_re = re.compile(r"^\d{1,2}[-/.\s]?[A-Z]{3,9}[-/.\s]?\d{2,4}$")
        numeric_re = re.compile(r"^(\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{4}-\d{2}-\d{2})$")
        while i < len(tokens):
            matched = False
            for span in (3, 2, 1):
                if i + span > len(tokens):
                    continue
                cand = " ".join(tokens[i:i + span])
                if month_first_re.match(cand) or day_first_re.match(cand) or numeric_re.match(cand):
                    parsed = _date(cand)
                    if parsed:
                        dates.append(parsed)
                        i += span
                        matched = True
                        break
            if matched:
                continue
            tok = tokens[i].strip("():,;")
            my = re.match(r"^([A-Z]{3,9})[-']?(\d{2,4})$", tok)
            if my and my.group(1)[:3] in MONTHS and len(my.group(1)) >= 3 and my.group(2) and not re.search(r"\d", my.group(1)):
                # single-token month-year like DEC-26 (only when it has a separator
                # or is exactly MON+YY merged) — a bare month word is handled below
                if "-" in tok or "'" in tok:
                    if month_year is None:
                        month_year = (my.group(1), my.group(2))
                    i += 1
                    continue
            pair = re.match(r"^([A-Z]{3,9})$", tok)
            if (pair and pair.group(1)[:3] in MONTHS and i + 1 < len(tokens)
                    and re.fullmatch(r"\d{2}", tokens[i + 1])):
                if month_year is None:
                    month_year = (pair.group(1), tokens[i + 1])
                i += 2
                continue
            if re.fullmatch(r"-?[\d][\d.,]*", tok):
                val = _num(tok)
                if val is not None:
                    leftover.append(val)
            i += 1
        return dates, month_year, leftover

    def _top_strip(self) -> dict[str, Any]:
        """The classic LESCO header strip: labels in one row, values in the next.

        CONNECTION DATE | CONNECTED LOAD | ED@ | BILL MONTH | READING DATE | ISSUE DATE | DUE DATE
        15 OCT 24       | 1              | 1.5%| DEC 26     | 12 DEC 26    | 14 DEC 26  | 31 DEC 26

        Values belong to the label above them, in order. Reading them that way —
        instead of searching forward from each label — is what stops the issue
        date being read as the connection date.
        """
        date_labels = [
            ("connection", re.compile(r"CONNECTION\s*DATE")),
            ("reading_date_previous", re.compile(r"PREV(?:IOUS)?\.?\s*(?:METER\s*)?READ(?:ING)?\s*DATE")),
            ("reading_date_current", re.compile(r"(?:PRESENT\s*|CURRENT\s*)?(?:METER\s*)?READ(?:ING)?\s*DATE")),
            ("issue_date", re.compile(r"ISSUE\s*DATE")),
            ("due_date", re.compile(r"DUE\s*DATE")),
        ]
        for idx, line in enumerate(self.lines):
            # tolerant of OCR merging words ("READINGDATE", "CONNECTIONDATE...")
            if not re.search(r"READ(?:ING)?\s*DATE", line) or ("ISSUE" not in line and "DUE" not in line):
                continue
            found_labels: list[tuple[int, str]] = []
            prev_span = None
            for name, pattern in date_labels:
                m = pattern.search(line)
                if not m:
                    continue
                if name == "reading_date_current" and prev_span and m.start() < prev_span[1] and m.end() > prev_span[0]:
                    continue    # this "READING DATE" is half of "PREVIOUS READING DATE"
                if name == "reading_date_previous":
                    prev_span = m.span()
                found_labels.append((m.start(), name))
            found_labels.sort()
            ordered = [name for _, name in found_labels]

            # Values normally sit on the next line; if the row wrapped, take the
            # following line too — but stop at the next strip of labels.
            value_parts: list[str] = []
            skipped_label_row = False
            for nxt in self.lines[idx + 1:idx + 4]:
                if not nxt.strip():
                    continue
                # The newer LESCO grid puts the NAME & ADDRESS label row between
                # the date labels and their values. Skip one such row — but only
                # before any values, so the classic strip still stops at the
                # identity section printed below its values.
                label_hits = len(re.findall(
                    r"CONSUMER\s*ID|REFERENCE\s*NO|NAME\s*(?:&|AND)\s*ADDRESS|SUB\s*DIVISION|TARIFF|FEEDER|TRANSFORMER",
                    nxt))
                if label_hits >= 2 and not re.search(DATE_PAT, nxt):
                    if value_parts or skipped_label_row:
                        break
                    skipped_label_row = True
                    continue
                value_parts.append(nxt.strip())
                scanned_dates, _, _ = self._scan_strip_values(" ".join(value_parts))
                if len(scanned_dates) >= len(found_labels):
                    break
            if not value_parts:
                return {}

            dates, month_year, leftover = self._scan_strip_values(" ".join(value_parts))
            result: dict[str, Any] = {}
            label_names = list(ordered)
            if len(dates) == len(label_names) - 1 and "connection" in label_names:
                label_names.remove("connection")     # connection date cell was blank
            if len(dates) == len(label_names):
                for name, parsed in zip(label_names, dates):
                    if name != "connection":
                        result[name] = parsed
            if month_year:
                mon, yr = month_year
                yr = yr if len(yr) == 4 else "20" + yr
                result["billing_month"] = f"{mon.title()}-{yr}"
            for val in leftover:
                if 0 < val <= 30:
                    result["sanctioned_load_kw"] = val
                    break
            return result
        return {}

    def _register_rows(self) -> list[tuple[float, float, float, bool]]:
        """Meter rows on the newer LESCO bill: MF | PREVIOUS | PRESENT | UNITS.

        A time-of-use meter prints two rows (peak and off-peak), and the bill's
        units are both added together. The first number is MF, the multiplier,
        never a reading. Returns (previous, present, units, repaired) per row."""
        def leading(line: str) -> list[float]:
            out: list[float] = []
            for tok in line.replace("|", " ").split():
                if not re.fullmatch(r"\d[\d,]*(?:\.\d+)?", tok):
                    break
                val = _num(tok)
                if val is None:
                    break
                out.append(val)
            return out

        for i, line in enumerate(self.lines):
            if not (re.search(r"\bMF", line) and "PREVIOUS" in line and "PRESENT" in line):
                continue
            self.mf_table = True
            rows: list[tuple[float, float, float, bool]] = []
            window = self.lines[i + 1:i + 7]
            for j, nxt in enumerate(window):
                if re.search(r"METER\s*NO|BILL\s*CHARGES", nxt):
                    break
                nums = leading(nxt)
                if len(nums) == 2 and j + 1 < len(window):
                    below = leading(window[j + 1])
                    if len(below) == 1:            # present reading slipped to the next line
                        nums.append(below[0])
                if len(nums) < 3 or not nums[0].is_integer() or not 1 <= nums[0] <= 400:
                    continue
                mf, prev, cur = nums[:3]
                printed = nums[3] if len(nums) > 3 else None
                worked_out = (cur - prev) * mf
                if printed is not None and abs(worked_out - printed) > 1:
                    # one digit misread: trust the printed units and repair the reading
                    fixed = prev + printed / mf
                    a, b = f"{fixed:g}", f"{cur:g}"
                    if (0 <= printed <= 20000 and len(a) == len(b)
                            and sum(x != y for x, y in zip(a, b)) == 1):
                        rows.append((prev, fixed, printed, True))
                        continue
                    if printed not in (prev, cur):
                        continue
                    printed = None                 # the same reading was picked up twice
                if 0 <= worked_out <= 20000:
                    rows.append((prev, cur, worked_out if printed is None else printed, False))
            if rows:
                return rows
        return []

    def _readings_table(self) -> dict[str, Any]:
        """The meter table: PREVIOUS / PRESENT (/ MF) headers, values underneath.

        The meter number sits in the same row and contains digits — a naive
        forward search reads the present reading as part of the meter number.
        Mapping by column order (and dropping alphanumeric tokens) avoids that.
        """
        result: dict[str, Any] = {}
        rows = self._register_rows()
        if rows:
            result["meter_reading_previous"] = sum(r[0] for r in rows)
            result["meter_reading_current"] = sum(r[1] for r in rows)
            result["units_billed"] = sum(r[2] for r in rows)
            self.meter_rows = rows
            return result
        for i, line in enumerate(self.lines):
            if "PREVIOUS" not in line or ("READING" not in line and "READIN" not in line):
                continue
            if not any(word in line for word in ("PRESENT", "PRES", "RESENT")):
                continue
            for offset, nxt in enumerate(self.lines[i + 1:i + 3], start=1):
                nums = self._pure_numbers(nxt)
                if len(nums) >= 2:
                    # Rows often carry extra leading cells (MF multiplier, meter
                    # number) before the readings. Prefer the consecutive triple
                    # that satisfies present - previous == units; it cannot be a
                    # coincidence, and it self-corrects column shifts between
                    # OCR engines. Fall back to the first two numbers otherwise.
                    chosen = None
                    for k in range(len(nums) - 2):
                        a, b, c = nums[k], nums[k + 1], nums[k + 2]
                        if (0 < a <= 99_999_999 and b > a and 0 < c <= 20000
                                and abs((b - a) - c) <= 1):
                            chosen = (a, b, c)
                            break
                    if chosen is not None:
                        result["meter_reading_previous"] = chosen[0]
                        result["meter_reading_current"] = chosen[1]
                        result["units_billed"] = chosen[2]
                    else:
                        result["meter_reading_previous"] = nums[0]
                        result["meter_reading_current"] = nums[1]
                        if "UNITS" in line and "MF" not in line and len(nums) >= 3:
                            result["units_billed"] = nums[2]
                        elif len(nums) >= 3 and abs(nums[2] - (nums[1] - nums[0])) <= 1:
                            result["units_billed"] = nums[2]   # third column equals the difference: it is the units
                    # dates are often printed in a row under the readings
                    for dline in self.lines[i + offset + 1:i + offset + 3]:
                        found_dates = []
                        for dm in re.finditer(DATE_PAT, dline):
                            parsed = _date(dm.group(1))
                            if parsed:
                                found_dates.append(parsed)
                        if len(found_dates) >= 2:
                            result["reading_date_previous"] = found_dates[0]
                            result["reading_date_current"] = found_dates[1]
                            break
                    return result
        return result

    def _billing_month_window(self) -> Optional[str]:
        """'BILL MONTH' with its value a line or two below, possibly merged into
        one token ('SEP2026'). The strict label search misses both, so scan a
        small window after each BILL MONTH label for a month+year token."""
        month_re = re.compile(r"^(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[-']?(20\d{2}|\d{2})$")
        bare_month_re = re.compile(r"^(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)$")
        for i, line in enumerate(self.lines):
            if not re.search(r"BILL(?:ING)?\s*MONTH", line):
                continue
            for j in range(i, min(i + 4, len(self.lines))):
                tokens = [t.strip("():,;|") for t in self.lines[j].split()]
                tokens = [t for t in tokens if t]
                for k, tok in enumerate(tokens):
                    mm = month_re.match(tok)
                    if mm:
                        yr = mm.group(2)
                        return f"{mm.group(1).title()}-{'20' + yr if len(yr) == 2 else yr}"
                    if (bare_month_re.match(tok) and k + 1 < len(tokens)
                            and re.fullmatch(r"20\d{2}|\d{2}", tokens[k + 1])):
                        yr = tokens[k + 1]
                        return f"{tok.title()}-{'20' + yr if len(yr) == 2 else yr}"
        return None

    def _date_field(self, field: str, labels: list[str], conf: float = 0.9) -> Optional[date]:
        for label in labels:
            m = re.search(label + r"[^\d]{0,16}" + DATE_PAT, self.upper)
            if m:
                parsed = _date(m.group(1))
                if parsed:
                    self.found[field] = (parsed, conf)
                    return parsed
        # Grid layouts print the label on one line and its date one or two
        # lines down, past other columns' headings — the strict gap can't span
        # that. Take the first date after the label within the next two lines.
        for label in labels:
            try:
                pattern = re.compile(label)
            except re.error:
                continue
            for i, line in enumerate(self.lines):
                m = pattern.search(line)
                if not m:
                    continue
                windows = [line[m.end():]] + self.lines[i + 1:i + 3]
                for window in windows:
                    for dm in re.finditer(DATE_PAT, window):
                        parsed = _date(dm.group(1))
                        if parsed:
                            self.found[field] = (parsed, conf - 0.08)
                            return parsed
        return None

    # -- the bill --------------------------------------------------------
    def parse(self) -> tuple[BillData, FieldConfidence, list[str]]:
        u = self.upper
        data: dict[str, Any] = {}
        warnings: list[str] = []

        # ── identity ────────────────────────────────────────────────────
        m = self._search(
            [r"REF(?:ERENCE)?\.?\s*(?:NO|NUMBER|#)\.?", r"REF\.?\s*NO", r"ریفرنس\s*نمبر"],
            r"(\d[\d \-]{8,22}\d?\s?[UR]?)", 0.95, text=True)
        if m:
            raw_ref = m.group(1)
            digits = re.sub(r"\D", "", raw_ref)
            suffix = "U" if raw_ref.strip().endswith("U") else ("R" if raw_ref.strip().endswith("R") else "")
            if 10 <= len(digits) <= 16:
                data["reference_number"] = digits + suffix
                self.found["reference_number"] = (digits + suffix, 0.95 if len(digits) == 14 else 0.6)
                if suffix == "U":
                    data["connection_class"] = "urban"
                elif suffix == "R":
                    data["connection_class"] = "rural"

        if not re.fullmatch(r"\d{14}[UR]", data.get("reference_number") or ""):
            # The label and its number often land in different columns or lines,
            # so the strict search above misses. A 14-digit token ending U/R is
            # unmistakable wherever it appears — transformer numbers have no
            # suffix. (Footers also print the number bare; then only borrow the
            # U/R suffix from a matching token, e.g. the barcode line.)
            for _ref_pat in (r"(?<![\dA-Z])(\d{14}[UR])(?![\dA-Z])",
                             r"(?<![\dA-Z])(\d{2} \d{5} \d{7}[UR])(?![\dA-Z])"):
                _rm = re.search(_ref_pat, u)
                if _rm:
                    _digits = re.sub(r"\D", "", _rm.group(1))
                    _suffix = _rm.group(1).strip()[-1]
                    _existing = re.sub(r"\D", "", data.get("reference_number") or "")
                    if len(_existing) == 14 and _existing != _digits:
                        continue
                    data["reference_number"] = _digits + _suffix
                    self.found["reference_number"] = (_digits + _suffix, 0.9)
                    data.setdefault("connection_class", "urban" if _suffix == "U" else "rural")
                    break

        m = self._search([r"CONSUMER\s*(?:ID|NO|NUMBER)", r"CUSTOMER\s*ID"], r"(\d{5,12})", 0.9, text=True)
        if not m:
            m = self._following_line_value([r"CONSUMER\s*(?:ID|NO|NUMBER)", r"CUSTOMER\s*ID"],
                                           r"(\d{5,12})(?!\d)")
            if m:
                self.found["consumer_id"] = (re.sub(r"\D", "", m.group(1)), 0.8)
        if m:
            data["consumer_id"] = re.sub(r"\D", "", m.group(1))
            self.found.setdefault("consumer_id", (data["consumer_id"], 0.9))

        m = self._search(
            [r"SUB[\s\-]*DIVISION", r"SUBDIV\.?", r"S/DIV", r"سب\s*ڈویژن"],
            r"([A-Z][A-Z \.]{2,28})", 0.85, text=True)
        if m:
            name = re.split(r"\b(REF|REFERENCE|CONSUMER|METER|LOAD|TARIFF|BILLING|CATEGORY|FEEDER)\b",
                            m.group(1))[0].strip(" .,-")
            if len(name) >= 3:
                data["sub_division"] = name.title()
                self.found["sub_division"] = (data["sub_division"], 0.8)

        m = self._search([r"METER\s*(?:NO|NUMBER|#)\.?", r"METER\s*SERIAL", r"میٹر\s*نمبر"],
                         r"([A-Z0-9][A-Z0-9\-]{4,15})", 0.9, gap=r"[\s:\.\-|]{0,6}")
        if m and not any(ch.isdigit() for ch in m.group(1)):
            m = None   # captured a word such as PREVIOUS — not a meter number
        if not m:
            fm = self._following_line_value([r"METER\s*(?:NO|NUMBER|#)\.?", r"METER\s*SERIAL"],
                                            r"\b(\d{1,3}-[A-Z0-9]{5,12}|\d{5,12}|[A-Z]{1,4}\d{4,10})\b")
            if fm:
                m = fm
                self.found["meter_number"] = (fm.group(1), 0.8)
        if m:
            meter = re.sub(r"[^A-Z0-9]", "", m.group(1))
            meter = re.sub(r"(?<=\d)[A-Z](?=\d)", "", meter)   # "3P2998…" -> "32998…"
            if any(ch.isdigit() for ch in meter):
                data["meter_number"] = meter
                self.found["meter_number"] = (meter, 0.9)

        m = self._search([r"(?:CONSUMER\s*NAME|NAME\s*(?:&|AND)?\s*ADDRESS?)", r"NAME\s*OF\s*CONSUMER"],
                         r"([A-Z][A-Z \.]{3,40})", 0.8, text=True)
        if m:
            name = re.sub(r"\s{2,}", " ", m.group(1)).strip()
            name = re.split(r"\b(ADDRESS|ADDR|REF|REFERENCE|METER|LOAD|TARIFF|CONSUMER)\b", name)[0].strip()
            if len(name) >= 3 and re.match(
                    r"(SUB\s*DIVISION|TARIFF|REFERENCE|CONSUMER\s*ID|METER\s*(?:NO|NUMBER)|FEEDER|TRANSFORMER|CATEGORY|BILL\s*MONTH)\b",
                    name.upper()):
                name = ""      # that was the next column's label, not a name
            if len(name) >= 3:
                data["consumer_name"] = name.title()
                self.found["consumer_name"] = (data["consumer_name"], 0.8)

        m = self._search([r"ADDRESS", r"ADDR\.?", r"پتہ"], r"([A-Z0-9][A-Z0-9 ,\.\-#]{8,80})", 0.75, text=True)
        if m:
            addr = re.split(r"\b(REF|REFERENCE|METER|LOAD|TARIFF|BILLING|CONSUMER|SUB)\b", m.group(1))[0].strip(" ,.-")
            if len(addr) >= 6:
                data["address"] = re.sub(r"\s{2,}", " ", addr).title()
                nm = data.get("consumer_name")
                if nm and data["address"].lower().startswith(nm.lower()):
                    data["address"] = data["address"][len(nm):].lstrip(" ,.-") or data["address"]
                self.found["address"] = (data["address"], 0.75)

        # stacked name/address lines (generic searches often miss these)
        if (not data.get("consumer_name") or not data.get("address")
                or not data.get("sub_division")
                or data.get("address") == data.get("consumer_name")):
            _nm, _ad, _sd = self._name_address_block()
            if _nm and not data.get("consumer_name"):
                data["consumer_name"] = _nm
                self.found["consumer_name"] = (_nm, 0.8)
            if _ad and (not data.get("address") or data.get("address") == data.get("consumer_name")):
                data["address"] = _ad
                self.found["address"] = (_ad, 0.78)
            if _sd and not data.get("sub_division"):
                data["sub_division"] = _sd
                self.found["sub_division"] = (_sd, 0.7)

        # Rescue: an "S/O" line is unambiguously the consumer's name line on
        # LESCO bills. Prefer it over a mis-grabbed column header (some OCR
        # engines merge the NAME & ADDRESS header row across columns).
        if not re.search(r"\bS/O\b", data.get("consumer_name") or ""):
            for _line in self.lines:
                _sm = re.search(r"([A-Z][A-Z .]{2,40}?)\s+S/O\b", _line.upper())
                if _sm and not re.search(r"(SUB DIVISION|TARIFF|FEEDER|CATEGORY)", _sm.group(1)):
                    if (not data.get("consumer_name")
                            or re.search(r"(Sub Division|Tariff|Feeder|Category)", data["consumer_name"], re.I)):
                        _candidate = _sm.group(1).strip().title()
                        data["consumer_name"] = _candidate
                        self.found["consumer_name"] = (_candidate, 0.82)
                    break

        # The line holding "S/O" is the consumer's name, and the next line is the
        # address. Without this, the sub-division above it was read as the name.
        if not re.search(r"\b[SDWC]/O\b", (data.get("consumer_name") or "").upper()):
            for _i, _line in enumerate(self.lines):
                _cell = _line.split("|")[0].strip()
                if not re.match(r"[A-Z][A-Z .]{2,40}\s[SDWC]/O\s+[A-Z]", _cell):
                    continue
                _old = data.get("consumer_name")
                if _old and not data.get("sub_division"):
                    data["sub_division"] = _old
                    self.found["sub_division"] = (_old, 0.7)
                data["consumer_name"] = _cell.title()
                self.found["consumer_name"] = (data["consumer_name"], 0.82)
                _next = self.lines[_i + 1].split("|")[0].strip() if _i + 1 < len(self.lines) else ""
                if re.search(r"\d", _next) and re.search(r"[A-Z]{3}", _next) and not re.search(DATE_PAT, _next):
                    data["address"] = _next.title()
                    self.found["address"] = (data["address"], 0.78)
                break
        if re.search(r"TARIFF|CATEGORY", (data.get("sub_division") or "").upper()):
            del data["sub_division"]
            self.found.pop("sub_division", None)

        # ── tariff and connection ────────────────────────────────────────
        m = self._search([r"TARIFF\s*(?:CODE|CATEGORY)?", r"TARIFF"],
                         r"([A-Z] ?-?\d{1,2} ?[A-Z]? ?\(?\d{0,2}\)?T?)", 0.9, text=True)
        if not m:
            fm = self._following_line_value([r"TARIFF\s*(?:CODE|CATEGORY)?", r"TARIFF"],
                                            r"([A-Z] ?-?\d{1,2} ?[A-Z]? ?\(?\d{0,2}\)?T?)")
            if fm and re.search(r"\d", fm.group(1)):
                m = fm
                self.found["tariff_code"] = (re.sub(r"\s+", "", fm.group(1)), 0.8)
        if m and re.search(r"\d", m.group(1)):
            data["tariff_code"] = re.sub(r"\s+", "", m.group(1))
            self.found.setdefault("tariff_code", (data["tariff_code"], 0.85))

        # the header strip (load / bill month / dates) is mapped by column order first
        top = self._top_strip()
        for strip_field, strip_conf in (
                ("sanctioned_load_kw", 0.85), ("billing_month", 0.88),
                ("reading_date_previous", 0.88), ("reading_date_current", 0.88),
                ("issue_date", 0.88), ("due_date", 0.88)):
            if strip_field in top:
                data[strip_field] = top[strip_field]
                self.found[strip_field] = (top[strip_field], strip_conf)

        # Newer grid: SAN LOAD sits above a cell holding only the load. The strip
        # reader could pick up a stray digit from an Urdu label instead.
        for _i, _line in enumerate(self.lines):
            if not re.search(r"\bSAN\w*\.?\s*LOAD", _line):
                continue
            _cells = [c.strip() for ln in self.lines[_i + 1:_i + 3] for c in ln.split("|")]
            _load = next((float(c) for c in _cells if re.fullmatch(r"\d{1,3}(?:\.\d+)?", c) and float(c) > 0), None)
            if _load is not None:
                data["sanctioned_load_kw"] = _load
                self.found["sanctioned_load_kw"] = (_load, 0.85)
            break

        load = None
        if "sanctioned_load_kw" not in data:
            load = self._number_field("sanctioned_load_kw",
                                      [r"CONNECTED\s*LOAD", r"SANCTIONED\s*LOAD", r"(?:SANCTIONED\s*)?LOAD"],
                                      0.9, gap=r"[\s:.,\-|]{0,6}(?:KW|KWH)?[\s:.,\-|]{0,6}")
            if load is not None:
                data["sanctioned_load_kw"] = load
        if re.search(r"\bTHREE[\s\-]*PHASE\b|\b3[\s\-]*PHASE\b|\b3\s*Ø\b", u):
            data["connection_phase"] = "three"
        elif re.search(r"\bSINGLE[\s\-]*PHASE\b|\b1[\s\-]*PHASE\b|\b1\s*Ø\b", u):
            data["connection_phase"] = "single"

        m = None
        if "billing_month" not in data:
            m = self._search([r"BILL(?:ING)?\s*MONTH", r"BILL\s*FOR\s*THE\s*MONTH\s*OF", r"بلنگ\s*کا\s*مہینہ"],
                             r"([A-Z]{3,9} ?[\-']?\d{2,4})", 0.9, text=True)
        if m:
            label = re.sub(r"\s+", "-", m.group(1).strip())
            data["billing_month"] = label.title().replace("--", "-")
            self.found["billing_month"] = (data["billing_month"], 0.9)
        if "billing_month" not in data:
            _bm = self._billing_month_window()
            if _bm:
                data["billing_month"] = _bm
                self.found["billing_month"] = (_bm, 0.82)

        # ── dates (header-strip values above win over forward searches) ────
        if "reading_date_previous" not in data:
            prev_date = self._date_field("reading_date_previous", [
                r"PREV(?:IOUS)?\.?\s*(?:METER\s*)?READ(?:ING)?\s*DATE",
                r"LAST\s*(?:METER\s*)?READ(?:ING)?\s*DATE",
                r"PREV\.?\s*READING\s*DATE",
            ])
            if prev_date:
                data["reading_date_previous"] = prev_date

        if "reading_date_current" not in data:
            cur_date = self._date_field("reading_date_current", [
                r"PRESENT\s*(?:METER\s*)?READ(?:ING)?\s*DATE",
                r"CURRENT\s*(?:METER\s*)?READ(?:ING)?\s*DATE",
                r"(?<!PREVIOUS\s)(?<!PREV\s)(?<!LAST\s)(?<!PREVIOUS\sMETER\s)READ(?:ING)?\s*DATE",
            ])
            if cur_date:
                data["reading_date_current"] = cur_date

        if "issue_date" not in data:
            issue = self._date_field("issue_date", [r"ISSUE\s*DATE", r"BILL\s*(?:ISSUE\s*)?DATE"])
            if issue:
                data["issue_date"] = issue
        if "due_date" not in data:
            due = self._date_field("due_date", [r"DUE\s*DATE", r"PAYABLE\s*(?:BY|UNTIL)", r"آخری\s*تاریخ"])
            if due:
                data["due_date"] = due

        # ── readings and units (meter table by column order first) ─────────
        table_readings = self._readings_table()
        if self.mf_table and not self.meter_rows:
            # Other layouts with an MF column are read by position. Keep that only
            # when the numbers agree with each other: ask, never guess.
            _p = table_readings.get("meter_reading_previous")
            _c = table_readings.get("meter_reading_current")
            _u = table_readings.get("units_billed")
            if (_p is not None and _c is not None and _c >= _p and not (_p < 10 and _c > 1000)
                    and (_u is None or abs((_c - _p) - _u) <= 1)):
                self.mf_table = False
            else:
                table_readings = {}
        for table_field, table_val in table_readings.items():
            if table_field.startswith("reading_date"):
                data[table_field] = table_val
                self.found[table_field] = (table_val, 0.88)
            elif table_field not in data:
                data[table_field] = table_val
                self.found[table_field] = (table_val, 0.88)

        if len(self.meter_rows) > 1:
            warnings.append(
                "This meter has " + str(len(self.meter_rows)) + " rows of readings (peak and off-peak): "
                + "; ".join(f"{r[0]:g} to {r[1]:g}" for r in self.meter_rows)
                + ". BillSahi added them together, so the readings shown here are totals.")
        if any(r[3] for r in self.meter_rows):
            for _f in ("meter_reading_previous", "meter_reading_current"):
                self.found[_f] = (data[_f], 0.6)
            warnings.append("One meter reading was unclear, so it was worked out from the printed units. Please check it.")

        if len(self.meter_rows) == 1 and re.match(r"A-?1B", (data.get("tariff_code") or "").upper()):
            for _f in ("units_billed", "meter_reading_previous", "meter_reading_current"):
                self.found[_f] = (data[_f], 0.6)
            warnings.append("This tariff usually has two rows of meter readings (peak and off-peak), but only one "
                            "could be read. Please check the units.")
        if self.mf_table and not self.meter_rows:
            warnings.append("The meter table could not be read clearly. Please type the two readings and the units.")

        if "meter_reading_previous" not in data and not self.mf_table:
            prev_read = self._number_field("meter_reading_previous", [
                r"PREV(?:IOUS)?\.?\s*(?:METER\s*)?READING(?!\s*DATE)(?!\s*DT)",
                r"PREV\.?\s*READ(?:ING)?(?!\s*DATE)",
                r"LAST\s*READING(?!\s*DATE)",
            ])
            if prev_read is not None:
                data["meter_reading_previous"] = prev_read

        if "meter_reading_current" not in data and not self.mf_table:
            cur_read = self._number_field("meter_reading_current", [
                r"(?:PRESENT|CURRENT|PRES\.?)\s*(?:METER\s*)?READING(?!\s*DATE)(?!\s*DT)",
                r"PRES\.?\s*READ(?:ING)?(?!\s*DATE)",
            ])
            if cur_read is not None:
                data["meter_reading_current"] = cur_read

        if "units_billed" not in data and not self.mf_table:
            units = self._number_field("units_billed", [
                r"(?:TOTAL\s*)?UNITS\s*(?:CONSUMED|BILLED|USED)?",
                r"CONSUMPTION\s*(?:UNITS)?",
                r"یونٹس",
            ])
            if units is not None:
                data["units_billed"] = units

        # A "units" figure wildly above the difference of the two readings is
        # almost always a mis-grab (an MF code, a meter number). Drop it so the
        # validator derives units from the readings instead of showing nonsense.
        if ("units_billed" in data and "meter_reading_previous" in data
                and "meter_reading_current" in data):
            _diff = float(data["meter_reading_current"]) - float(data["meter_reading_previous"])
            _units = float(data["units_billed"])
            if 0 <= _diff <= 20000 and _units > 9999 and _units > _diff * 3:
                del data["units_billed"]
                self.found.pop("units_billed", None)

        m = self._search([r"BILL(?:ING)?\s*(?:DAYS|PERIOD)", r"NO\.?\s*OF\s*DAYS"], r"(\d{1,3})", 0.85,
                         gap=r"[^\d]{0,10}")
        if m:
            data["billing_days_printed"] = int(m.group(1))
            self.found["billing_days_printed"] = (int(m.group(1)), 0.85)

        # ── category (scoped: footers mention every category there is) ─────
        def _category_in(text: str) -> Optional[tuple[Category, str, str]]:
            if re.search(r"LIFE[\s\-]*LINE|لائف\s*لائن", text):
                return Category.LIFELINE, "LIFELINE", "lifeline"
            if re.search(r"UN[\s\-]*PROTECT(?:ED)?|NON[\s\-]*PROTECT(?:ED)?|غیر\s*محفوظ", text):
                return Category.UNPROTECTED, "UN-PROTECTED", "unprotected"
            if re.search(r"PROTECT(?:ED)?|محفوظ", text):
                return Category.PROTECTED, "PROTECTED", "protected"
            return None

        category_hit = _category_in(self._window_for(r"\bCATEGORY|\bSTATUS", after=2))
        if category_hit is None:
            for _line in self.lines:
                _t = _line.strip()
                if len(_t) <= 25:
                    category_hit = _category_in(_t)
                    if category_hit:
                        break
        if category_hit is None:
            _cat_window = self._window_for(r"\bCATEGORY", after=2)
            if _cat_window and re.search(r"\bNORMAL\b", _cat_window):
                category_hit = (Category.UNPROTECTED, "NORMAL", "unprotected")
        if category_hit is not None:
            data["category_applied"], data["category_applied_raw"], _key = category_hit
            self.found["category_applied"] = (_key, 0.9)
        else:
            data["category_applied"] = Category.UNKNOWN

        # ── how the bill was produced (scoped to the reading-type window) ──
        _type_text = self._window_for(
            r"READING\s*TYPE|BILL\s*TYPE|TYPE\s*OF\s*(?:READING|BILL)|METER\s*READING\s*TYPE", after=2)
        if _type_text and re.search(r"\bDEFECTIVE\b|\bBURNT\b|\bAVERAGE\b", _type_text):
            data["billing_type"] = "defective_average"
            data["billing_type_raw"] = "DEFECTIVE / AVERAGE"
            self.found["billing_type"] = ("defective_average", 0.8)
        elif _type_text and re.search(r"\bESTIMATED\b|\bEST\.?\s*READING\b|\bAVG\b", _type_text):
            data["billing_type"] = "estimated"
            data["billing_type_raw"] = "ESTIMATED"
            self.found["billing_type"] = ("estimated", 0.85)
        elif _type_text and re.search(r"\bACTUAL\b", _type_text):
            data["billing_type"] = "actual"
            data["billing_type_raw"] = "ACTUAL"
            self.found["billing_type"] = ("actual", 0.85)
        elif re.search(r"DEFECTIVE\s*METER|METER\s*(?:IS\s*)?DEFECTIVE|BURNT\s*METER", u):
            data["billing_type"] = "defective_average"
            data["billing_type_raw"] = "DEFECTIVE / AVERAGE"
            self.found["billing_type"] = ("defective_average", 0.75)
        elif re.search(r"\bESTIMATED\s*BILL", u):
            data["billing_type"] = "estimated"
            data["billing_type_raw"] = "ESTIMATED"
            self.found["billing_type"] = ("estimated", 0.75)
        m = re.search(r"ESTIMATED\s*BILLS?\s*(?:IN\s*A\s*ROW)?[^0-9\n]{0,12}(\d{1,2})"
                      r"|(\d{1,2})\s*(?:CONSECUTIVE\s*)?ESTIMATED\s*BILLS?", u)
        if m:
            val = int(m.group(1) or m.group(2))
            data["consecutive_estimated_bills"] = val
            self.found["consecutive_estimated_bills"] = (val, 0.8)

        # ── meter snapshot (CSM 6.1.3) ───────────────────────────────────
        absent = re.search(
            r"NO\s*(?:METER\s*)?SNAP\s*SHOT"
            r"|SNAP\s*SHOT[^A-Z0-9]{0,3}(?:NOT|NONE|N/?A)\b"
            r"|SNAP\s*SHOT[^\n]{0,20}NOT\s*(?:PRINTED|AVAILABLE|ATTACHED)"
            r"|SNAP\s*SERVICE[^\n]{0,30}UNAVAILABLE|SNAP\w*[^\n]{0,20}TEMPORARILY\s*UNAVAILABLE", u)
        if absent:
            data["meter_snapshot_present"] = False
            self.found["meter_snapshot_present"] = (False, 0.85)
        else:
            _snap_idx = next((i for i, ln in enumerate(self.lines)
                              if re.search(r"SNAP\s*SHOT|METER\s*IMAGE", ln)), None)
            if _snap_idx is not None:
                _ctx_lines = self.lines[_snap_idx:_snap_idx + 3]
                _ctx = "\n".join(_ctx_lines)
                if re.search(r"\d", _ctx) or (
                        re.search(r"PRINTED|ATTACHED|AVAILABLE", _ctx_lines[0]) and "NOT" not in _ctx_lines[0]):
                    data["meter_snapshot_present"] = True
                    self.found["meter_snapshot_present"] = (True, 0.85)
                    # A meter reading is a whole number. Amounts with paisa in them
                    # (the energy charge often lands here when OCR scrambles the
                    # columns) are not readings and must never be taken as one.
                    for _cand in self._pure_numbers("\n".join(self.lines[_snap_idx + 1:_snap_idx + 6])):
                        if _cand >= 100 and float(_cand).is_integer() and (data.get("meter_reading_current") is None
                                              or _cand <= float(data["meter_reading_current"]) + 1):
                            data["meter_snapshot_reading"] = _cand
                            self.found["meter_snapshot_reading"] = (_cand, 0.7)
                            break

        # ── money ────────────────────────────────────────────────────────
        money_fields = (
            ("energy_charges", [r"ELECT\w*\s*CHARGES?", r"ENERGY\s*CHARGES?", r"COST\s*OF\s*ELECTRICITY", r"انرجی\s*چارجز"]),
            ("fixed_charges", [r"FIXED\s*CHARGES?"]),
            # "ELECTRICITY" alone appears in the bill's own header — the full label is required
            ("electricity_duty", [r"ELECTRICITY\s*DUTY", r"E\.?\s*DUTY", r"الیکٹرسٹی\s*ڈیوٹی"]),
            ("gst", [r"GENERAL\s*SALES\s*TAX", r"G\.?S\.?T\.?(?!\s*NO)(?!\s*#)"]),
            ("taxes_total", [r"\bTAXES\b"]),
            ("ptv_fee", [r"P\.?\s*T\.?\s*V\.?\s*(?:LICEN[CS]E)?\s*FEE", r"T\.?\s*V\.?\s*FEE"]),
            ("arrears", [r"ARREARS?", r"PAST\s*DUES?", r"DEFERRED\s*AMOUNT"]),
            ("installments", [r"INSTAL{1,2}MENTS?"]),
            ("late_payment_surcharge", [r"LATE\s*(?:PAYMENT\s*)?SURCHARGE", r"L\.?P\.?\s*SURCHARGE"]),
            ("total_payable", [r"TOTAL\s*PAYABLE\s*WITHIN\s*DUE\s*DATE", r"TOTAL\s*AMOUNT\s*PAYABLE",
                               r"BILL\s*PAYABLE(?:\s*WITHIN\s*DUE\s*DATE)?", r"AMOUNT\s*PAYABLE",
                               r"TOTAL\s*(?:PAYABLE|AMOUNT|BILL|DUE)", r"PAYABLE\s*AMOUNT",
                               r"GRAND\s*TOTAL", r"CURRENT\s*BILL",
                               r"واجب\s*الادا\s*رقم"]),
            ("payable_within_due_date", [r"TOTAL\s*PAYABLE\s*WITHIN\s*DUE\s*DATE",
                                         r"PAYABLE\s*(?:WITHIN|BY)\s*DUE\s*DATE", r"WITHIN\s*DUE\s*DATE"]),
            ("adjustments_total", [r"\bFFCA\b", r"F\.?F\.?C\.?A\.?(?:\s*ADJUSTMENT)?",
                                   r"FUEL\s*(?:PRICE\s*)?ADJUSTMENT", r"FUEL\s*(?:PRICE\s*)?ADJ\.?\b",
                                   r"FUEL\s*COST\s*(?:ADJUSTMENT|ADJ\.?)", r"FCA\s*(?:ADJUSTMENT|ADJ\.?)",
                                   r"FPA\s*(?:ADJUSTMENT|ADJ\.?)", r"\bFPA\b"]),
        )
        for field, labels in money_fields:
            val = None
            if field in ("energy_charges", "adjustments_total", "taxes_total"):
                val = self._money_after_label(labels)
                if val is not None:
                    self.found[field] = (val, 0.8)
            if val is None:
                val = self._number_field(field, labels, 0.88, gap=r"[\s:.,\-|]{0,6}(?:RS\.?|PKR)?[\s:.,\-|]{0,6}")
            if val is not None and val > 2_000_000:
                val = None    # an 11+ digit registration number (the GST # in the
                self.found.pop(field, None)   # letterhead) is not an amount of money
            if val is None:
                val = self._money_on_following_line(labels)
                if val is not None:
                    self.found[field] = (val, 0.7)   # read across lines, so less certain
            if val is not None:
                data[field] = val

        # A "taxes" figure exactly equal to the energy charges is a column
        # mis-grab (the TAXES header can sit over the energy amount in
        # two-column layouts). Drop it so tariff defaults apply instead.
        if (data.get("taxes_total") is not None and data.get("energy_charges") is not None
                and float(data["taxes_total"]) == float(data["energy_charges"])):
            del data["taxes_total"]
            self.found.pop("taxes_total", None)

        # Grand Total / Current Bill: take the cell that holds only an amount, and
        # prefer the one that equals the charges plus the taxes.
        _printed_sum = float(data.get("energy_charges") or 0) + float(data.get("taxes_total") or 0)
        if "total_payable" not in data or (_printed_sum and "arrears" not in data
                                           and abs(float(data["total_payable"]) - _printed_sum) > 2):
            _amounts = [float(c.strip().replace(",", ""))
                        for ln in self.lines if re.search(r"GRAND\s*TOTAL|CURRENT\s*BILL", ln)
                        for c in ln.split("|") if re.fullmatch(r"\d[\d,]*(?:\.\d{1,2})?", c.strip())]
            _sum = float(data.get("energy_charges") or 0) + float(data.get("taxes_total") or 0)
            _pick = next((a for a in _amounts if _sum and abs(a - _sum) <= 2), None)
            if _pick is None and len(_amounts) >= 2 and _amounts[0] == _amounts[1]:
                _pick = _amounts[0]
            if _pick:
                data["total_payable"] = _pick
                self.found["total_payable"] = (_pick, 0.82)

        if "total_payable" not in data and "payable_within_due_date" in data:
            data["total_payable"] = data["payable_within_due_date"]
            self.found["total_payable"] = (data["total_payable"], 0.82)

        for field, labels in (
            ("fca_per_unit_printed", [r"(?:FPA|FCA|FUEL\s*(?:PRICE\s*)?ADJUSTMENT)[^\d\n\-]{0,25}(-?\d+(?:\.\d+)?)\s*(?:PER\s*UNIT|/\s*UNIT|PKR\s*/?\s*KWH)"]),
            ("qta_per_unit_printed", [r"(?:QTA|QUARTERLY\s*(?:TARIFF\s*)?ADJUSTMENT)[^\d\n\-]{0,25}(-?\d+(?:\.\d+)?)\s*(?:PER\s*UNIT|/\s*UNIT)"]),
            ("energy_rate_printed", [r"(?:RATE\s*PER\s*UNIT|PER\s*UNIT\s*RATE|TARIFF\s*RATE)[^\d\n]{0,12}(\d+(?:\.\d+)?)"]),
        ):
            for label in labels:
                m = re.search(label, u)
                if m:
                    data[field] = float(m.group(1))
                    self.found[field] = (float(m.group(1)), 0.85)
                    break

        # ── twelve-month history (CSM 6.4.1) ─────────────────────────────
        history: dict[str, float] = {}
        hist_text = u
        hist_start = re.search(r"BILL(?:ING)?\s*HISTORY", u)
        if hist_start:
            hist_text = u[hist_start.start():]
            hist_end = re.search(r"DEFERRED\s*AMOUNT|OUTSTANDING\s*INSTALLMENTS", hist_text)
            if hist_end:
                hist_text = hist_text[:hist_end.start()]
        _bm_key = None
        _bm_match = re.match(r"([A-Za-z]{3})[A-Za-z]*[-']?(\d{4}|\d{2})", data.get("billing_month") or "")
        if _bm_match:
            _yr = _bm_match.group(2)
            _bm_key = f"{_bm_match.group(1).title()}-{_yr if len(_yr) == 4 else '20' + _yr}"
        for mon in MONTHS:
            for m in re.finditer(rf"\b({mon})[-\s']?(\d{{4}}|\d{{2}})(?!\d)[\s:\-|]*(?:[A-Z]{{2}}\b[\s|]*)?(\d[\d,]*)", hist_text):
                year = m.group(2)
                year = year if len(year) == 4 else "20" + year
                key = f"{mon.title()}-{year}"
                if key == _bm_key:
                    continue    # footer strips pair the current month with the due day — not history
                _units = _num(m.group(3))
                if _units is None:
                    continue
                if _units > 5000:
                    continue    # no domestic month burns 5,000 units — a bill amount was captured
                _ahead = re.match(r"[\s:\-|]*(\d[\d.,]*)", hist_text[m.end():])
                if _ahead and re.sub(r"\D", "", _ahead.group(1)) == re.sub(r"\D", "", m.group(3)):
                    continue    # units illegible here; the same figure repeats as the bill amount
                if key not in history:
                    history[key] = _units
        if len(history) >= 3:
            data["units_history_12m"] = history
            self.found["units_history_12m"] = (history, 0.7)
            if _bm_match:
                _y4 = int(_bm_match.group(2)) if len(_bm_match.group(2)) == 4 else 2000 + int(_bm_match.group(2))
                _prev_key = f"{_bm_match.group(1).title()}-{_y4 - 1}"
                if _prev_key in history and "previous_year_same_month_units" not in data:
                    data["previous_year_same_month_units"] = history[_prev_key]
                    self.found["previous_year_same_month_units"] = (history[_prev_key], 0.75)

        # Normalise a two-digit billing-month year ("Dec-26" -> "Dec-2026") so
        # month arithmetic (same month last year, history merging) lines up.
        _bm = re.match(r"^([A-Za-z]{3,9})[- ](\d{2})$", str(data.get("billing_month") or "").strip())
        if _bm:
            data["billing_month"] = f"{_bm.group(1).title()}-20{_bm.group(2)}"

        bill = BillData(**data)
        confidence = FieldConfidence(values={k: v[1] for k, v in self.found.items()})
        if not self.found:
            warnings.append(
                "No familiar LESCO bill labels were found in this text. The photo may be too dark, too far, "
                "or not an electricity bill — try a clearer photo, or type the six key fields by hand."
            )
        return bill, confidence, warnings


def parse_bill_text(text: str) -> tuple[BillData, FieldConfidence, list[str]]:
    return BillTextParser(text).parse()
