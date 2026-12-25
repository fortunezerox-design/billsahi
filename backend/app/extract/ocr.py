"""Local OCR + PDF text extraction — the readers that work with no AI and no key."""

from __future__ import annotations

import io
import os
import re
from typing import Optional

from ..schemas import BillData, ExtractionResult, FieldConfidence
from . import parser

_ocr_engine = None
_ocr_failed = False


def ocr_available() -> bool:
    if os.getenv("BILLSAHI_DISABLE_OCR") == "1":
        return False
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        pass
    try:
        import rapidocr  # noqa: F401  (v3 package, used in the Vercel bundle)
        return True
    except Exception:
        return False


class _RapidOCRV3Adapter:
    """rapidocr v3 returns an output object (.boxes/.txts/.scores); v1 returns
    a list of [box, text, score]. Normalise v3 to the v1 shape for _engine_boxes."""

    def __init__(self):
        from rapidocr import RapidOCR
        self._engine = RapidOCR()

    def __call__(self, image):
        result = self._engine(image)
        if result is None:
            return None, None
        boxes = getattr(result, "boxes", None)
        txts = getattr(result, "txts", None)
        scores = getattr(result, "scores", None)
        boxes = [] if boxes is None else boxes
        txts = [] if txts is None else txts
        scores = [] if scores is None else scores
        return [[b, t, s] for b, t, s in zip(boxes, txts, scores)], None


def _engine():
    global _ocr_engine, _ocr_failed
    if _ocr_engine is None and not _ocr_failed:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engine = RapidOCR()
        except Exception:
            try:
                _ocr_engine = _RapidOCRV3Adapter()
            except Exception:
                _ocr_failed = True
                raise
    return _ocr_engine


def preprocess_image(image):
    """Makes a phone photograph of a bill readable.

    Real photos of electricity bills are taken indoors, at an angle, under a bulb,
    on paper that has been in a pocket. Greyscale, autocontrast and a mild sharpen
    consistently recover text that raw OCR misses."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    image = ImageOps.exif_transpose(image)          # respect the phone's rotation flag
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    grey = ImageOps.grayscale(image)
    grey = ImageOps.autocontrast(grey, cutoff=2)    # recover a dim or blown-out photo
    grey = ImageEnhance.Sharpness(grey).enhance(1.6)
    # upscale small photos — phone photos of bills are often low resolution
    if min(grey.size) < 1100:
        scale = 1100 / min(grey.size)
        grey = grey.resize((int(grey.width * scale), int(grey.height * scale)), Image.LANCZOS)
    return grey.convert("RGB")


def _engine_boxes(processed_rgb) -> tuple[list, list[float]]:
    """Run the OCR engine once; return (boxes, scores).

    A box is (y-centre, height, x-min, x-max, text) in the processed image's
    coordinates."""
    import numpy as np

    result, _ = _engine()(np.array(processed_rgb))
    boxes: list[tuple[float, float, float, float, str]] = []
    scores: list[float] = []
    for item in result or []:
        try:
            box, text, score = item[0], str(item[1]), float(item[2])
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            boxes.append(((min(ys) + max(ys)) / 2.0, max(ys) - min(ys), min(xs), max(xs), text))
            scores.append(score)
        except Exception:
            continue
    return boxes, scores


def _straighten(image):
    """Turn a sideways or tilted photo upright before reading it.

    The parser depends on table rows being level: even a 3 degree tilt puts a
    label and its value on different lines. The text boxes themselves show the
    tilt, so measure it on a small copy and rotate the original once."""
    import math

    import numpy as np
    from PIL import ImageOps

    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")

    def look(img):
        small = img.copy()
        small.thumbnail((1300, 1300))
        result, _ = _engine()(np.array(preprocess_image(small)))
        return [(item[0], str(item[1])) for item in result or []]

    def words(items) -> int:
        joined = " ".join(t for _, t in items).upper()
        return sum(w in joined for w in ("LESCO", "ELECTRIC", "READING", "BILL", "UNITS", "METER",
                                         "PAYABLE", "DATE", "TARIFF", "CONSUMER"))

    def right_way_up(items):
        """The reader turns single upside-down lines by itself, so only the order
        of the sections on the page shows which way up the photo is."""
        def middle(pattern):
            ys = [sum(float(p[1]) for p in b) / 4 for b, t in items if re.search(pattern, t.upper())]
            return sum(ys) / len(ys) if ys else None
        top = middle(r"CONSUMER\s*DETAIL|METER\s*INFO|PREVIOUS\s*READ")
        bottom = middle(r"BILL\s*HISTORY|GRAND\s*TOTAL|CURRENT\s*BILL")
        return None if top is None or bottom is None else top < bottom

    items = look(image)
    if len(items) < 8:
        return image

    def size(box):
        (x0, y0), (x1, y1), (x2, y2) = [(float(p[0]), float(p[1])) for p in box[:3]]
        return math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)

    upright = sum(1 for b, _ in items
                  if (max(float(p[1]) for p in b) - min(float(p[1]) for p in b))
                  > 1.3 * (max(float(p[0]) for p in b) - min(float(p[0]) for p in b)))
    if upright > 0.5 * len(items):                       # most text runs up the page
        turns = [(img, look(img)) for img in (image.rotate(90, expand=True), image.rotate(-90, expand=True))]
        image, items = max(turns, key=lambda t: (right_way_up(t[1]) is True, words(t[1])))
    elif right_way_up(items) is False:
        image = image.rotate(180, expand=True)
        items = look(image)

    angles = []
    for b, _ in items:
        w, h = size(b)
        if w > 4 * h:
            angles.append(math.degrees(math.atan2(float(b[1][1]) - float(b[0][1]), float(b[1][0]) - float(b[0][0]))))
    if len(angles) >= 6:
        tilt = sorted(angles)[len(angles) // 2]
        if 1.2 <= abs(tilt) <= 30:
            from PIL import Image
            fill = 200 if image.mode == "L" else (200, 200, 200)
            image = image.rotate(tilt, expand=True, resample=Image.BICUBIC, fillcolor=fill)
    return image


def _overlaps_existing(box, boxes) -> bool:
    """True if a box from another OCR pass covers the same patch of page:
    centres within half the smaller height and substantial x overlap.
    (Detector box heights run loose, so interval overlap alone would call
    the distinct address line under a name a duplicate of the name.)"""
    yc, h, xmin, xmax, _ = box
    width = max(1.0, xmax - xmin)
    for eyc, eh, exmin, exmax, _t in boxes:
        if abs(yc - eyc) >= 0.45 * min(h, eh):
            continue
        x_overlap = min(xmax, exmax) - max(xmin, exmin)
        if x_overlap > 0.5 * min(width, max(1.0, exmax - exmin)):
            return True
    return False


def ocr_pil_image_to_text(image) -> tuple[str, float]:
    """OCR a PIL image, reconstructing lines from box positions.

    Detector order is not reading order. On a bill — grids of labels and values —
    boxes that share a visual row must become one line, left to right, or the
    parser ends up matching labels to the wrong columns. So boxes are grouped
    by their vertical centre and sorted by their left edge within each row.
    A wide horizontal gap between neighbouring boxes becomes a " | " column
    separator, which is what lets the parser tell identity columns apart.

    A second pass OCRs horizontal bands of the page, upscaled. The detector
    regularly misses whole small lines on a full-page photo (the address line
    under a name, a charge label) that it reads perfectly when the band is
    enlarged. Band boxes are only kept where the full-page pass found nothing,
    so a band can never overwrite a reading the full page already made.
    Returns (text, mean confidence 0-1).
    """
    from PIL import ImageOps

    try:
        image = _straighten(image)
    except Exception:
        pass    # an unstraightened photo can still be read
    processed = preprocess_image(image)
    boxes, scores = _engine_boxes(processed)
    if not boxes:
        return "", 0.0

    try:
        base = ImageOps.exif_transpose(image)
        if base.mode not in ("RGB", "L"):
            base = base.convert("RGB")
        bw, bh = base.size
        full_scale = processed.width / bw if bw else 1.0
        for top, bottom in ((0.0, 0.40), (0.34, 0.70), (0.64, 1.0)):
            y0 = int(bh * top)
            crop = base.crop((0, y0, bw, int(bh * bottom)))
            if crop.height < 40 or crop.width < 40:
                continue
            band_processed = preprocess_image(crop)
            band_boxes, band_scores = _engine_boxes(band_processed)
            if not band_boxes:
                continue
            band_scale = band_processed.width / crop.width if crop.width else 1.0
            for (yc, h, xmin, xmax, text), score in zip(band_boxes, band_scores):
                mapped = (
                    (y0 + yc / band_scale) * full_scale,
                    (h / band_scale) * full_scale,
                    (xmin / band_scale) * full_scale,
                    (xmax / band_scale) * full_scale,
                    text,
                )
                if not _overlaps_existing(mapped, boxes):
                    boxes.append(mapped)
                    scores.append(score)
    except Exception:
        pass    # the full-page pass alone is still usable

    boxes.sort(key=lambda b: (b[0], b[2]))
    lines: list[str] = []
    cur: list[tuple[float, float, float, str]] = []
    cur_y = 0.0
    cur_h = 0.0

    def flush() -> None:
        if cur:
            parts: list[str] = []
            prev = None
            for item in sorted(cur):
                if prev is not None and item[0] - prev[1] > max(14.0, 0.85 * (item[2] + prev[2]) / 2.0):
                    parts.append("|")     # a new column starts here
                parts.append(item[3])
                prev = item
            lines.append(" ".join(parts))

    for yc, h, xmin, xmax, text in boxes:
        if cur and abs(yc - cur_y) <= max(10.0, 0.6 * cur_h):
            cur.append((xmin, xmax, h, text))
            n = len(cur)
            cur_y += (yc - cur_y) / n
            cur_h += (h - cur_h) / n
        else:
            flush()
            cur = [(xmin, xmax, h, text)]
            cur_y, cur_h = yc, h
    flush()
    return "\n".join(lines), (sum(scores) / len(scores) if scores else 0.0)


def ocr_image_to_text(content: bytes) -> tuple[str, float]:
    """Returns (text, mean confidence 0-1)."""
    from PIL import Image

    return ocr_pil_image_to_text(Image.open(io.BytesIO(content)))


# A scanned bill has no text layer for a parser to read. The fix is to render its
# pages as images and OCR those — the same treatment a phone photograph gets.
SCAN_READER_UNAVAILABLE = (
    "This PDF is a scanned image with no text layer, and no scanned-page reader is switched on at this "
    "address. If this is your deployment, set ANTHROPIC_API_KEY in your host's environment variables and "
    "redeploy. You can also type the six key fields below — every rule still runs."
)

MAX_SCAN_PAGES = 3
SCAN_ZOOM = 2.5          # ~180 dpi — enough for OCR, small enough to stay fast


def _pymupdf():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        import fitz
        return fitz


def scan_reader_available() -> bool:
    """Can we turn a scanned PDF page into an image here?"""
    try:
        _pymupdf()
        return True
    except Exception:
        try:
            from pypdf import PdfReader  # noqa: F401  (embedded-image fallback)
            return True
        except Exception:
            return False


def render_pdf_pages_to_images(content: bytes, max_pages: int = MAX_SCAN_PAGES,
                               zoom: float = SCAN_ZOOM):
    """Render PDF pages to PIL images (preferred path — handles any scan layout)."""
    from PIL import Image

    pymupdf = _pymupdf()
    doc = pymupdf.open(stream=content, filetype="pdf")
    images = []
    try:
        for page in list(doc)[:max_pages]:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            images.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    finally:
        doc.close()
    return images


def extract_embedded_pdf_images(content: bytes, max_images: int = MAX_SCAN_PAGES):
    """Fallback when no renderer is installed: pull the page images out of the PDF."""
    from PIL import Image

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    found = []
    for page in reader.pages:
        try:
            page_images = list(page.images)
        except Exception:
            continue
        for item in page_images:
            try:
                image = Image.open(io.BytesIO(item.data)).convert("RGB")
                image.load()
            except Exception:
                continue
            if image.width >= 300 and image.height >= 200:   # skip logos and stamps
                found.append((image.width * image.height, image))
    found.sort(key=lambda pair: pair[0], reverse=True)
    return [image for _, image in found[:max_images]]


def pdf_pages_to_images(content: bytes, max_pages: int = MAX_SCAN_PAGES):
    try:
        images = render_pdf_pages_to_images(content, max_pages=max_pages)
        if images:
            return images
    except Exception:
        pass
    return extract_embedded_pdf_images(content, max_images=max_pages)


def _scaled_confidence(confidence, score: float) -> dict:
    return {k: round(min(v, max(0.35, score)) * 0.95, 2) for k, v in confidence.values.items()}


def read_pdf_ocr(content: bytes) -> ExtractionResult:
    """Read a scanned (image-only) PDF by OCR-ing its rendered pages."""
    if not ocr_available():
        raise RuntimeError(SCAN_READER_UNAVAILABLE)
    images = pdf_pages_to_images(content)
    if not images:
        raise RuntimeError(SCAN_READER_UNAVAILABLE)

    texts, scores = [], []
    for image in images:
        page_text, page_score = ocr_pil_image_to_text(image)
        if page_text.strip():
            texts.append(page_text)
            scores.append(page_score)
    text = "\n".join(texts)
    score = sum(scores) / len(scores) if scores else 0.0

    if len(text.strip()) < 20:
        return ExtractionResult(
            fields=BillData(),
            source="pdf_ocr",
            source_detail="scanned PDF pages were rendered, but local OCR found no readable text",
            warnings=["No text could be read from the scanned PDF pages. Try a clearer scan or a straight-on "
                      "photo of the bill — or type the six key fields by hand."],
            raw_text_preview=text[:800],
        )
    fields, confidence, warnings = parser.parse_bill_text(text)
    scaled = _scaled_confidence(confidence, score)
    low = [k for k, v in scaled.items() if v < 0.75]
    return ExtractionResult(
        fields=fields,
        confidence=FieldConfidence(values=scaled),
        source="pdf_ocr",
        source_detail=f"scanned PDF pages read with local OCR (mean word confidence {score:.2f}) + deterministic label parser",
        warnings=warnings,
        unreadable_fields=[k for k in ("units_billed", "total_payable", "reading_date_current")
                           if getattr(fields, k, None) is None],
        raw_text_preview=text[:2000],
    )

def pdf_to_text(content: bytes) -> str:
    text = ""
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except Exception:
        text = ""
    if len(text.strip()) < 40:
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(content))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception:
            pass
    if len(text.strip()) >= 40:
        # Table pair lines first: two-cell rows (label | value) from ruled grids
        # are the most reliable reads on a PITC-style bill, so let the parser
        # meet them before the free-flowing text layer.
        pair_lines: list[str] = []
        seen: set[str] = set()
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(content)) as pdf:
                for page in pdf.pages:
                    for table in (page.extract_tables() or []):
                        for row in table:
                            cells = [re.sub(r"\s+", " ", (c or "")).strip() for c in row]
                            nonempty = [c for c in cells if c]
                            if (len(nonempty) == 2 and len(nonempty[0]) <= 45
                                    and re.search(r"\d", nonempty[1])
                                    and not re.search(r"\d", nonempty[0])):
                                line = f"{nonempty[0]}: {nonempty[1]}"
                                if line not in seen:
                                    seen.add(line)
                                    pair_lines.append(line)
        except Exception:
            pair_lines = []
        if pair_lines:
            text = "\n".join(pair_lines) + "\n\n" + text
    return text


def read_image_ocr(content: bytes) -> ExtractionResult:
    if not ocr_available():
        raise RuntimeError("Local OCR is not installed. Install it with: pip install rapidocr")
    text, score = ocr_image_to_text(content)
    if len(text.strip()) < 20:
        return ExtractionResult(
            fields=BillData(),
            source="ocr_image",
            source_detail="local OCR found no readable text",
            warnings=["No text could be read from this photo. Try more light, hold the camera straight above the "
                      "bill, or type the six key fields by hand."],
            raw_text_preview=text[:800],
        )
    fields, confidence, warnings = parser.parse_bill_text(text)
    # OCR text is never as trustworthy as a clean digital read — shade the confidences
    scaled = {k: round(min(v, max(0.35, score)) * 0.95, 2) for k, v in confidence.values.items()}
    low = [k for k, v in scaled.items() if v < 0.75]
    return ExtractionResult(
        fields=fields,
        confidence=FieldConfidence(values=scaled),
        source="ocr_image",
        source_detail=f"local OCR (mean word confidence {score:.2f}) + deterministic label parser",
        warnings=warnings,
        unreadable_fields=[k for k in ("units_billed", "total_payable", "reading_date_current")
                           if getattr(fields, k, None) is None],
        raw_text_preview=text[:2000],
    )


def read_pdf_text(content: bytes) -> ExtractionResult:
    text = pdf_to_text(content)
    if len(text.strip()) < 40:
        # No text layer: this is a scan. Render the pages and OCR them — a user
        # holding a scanned bill should not have to know the difference.
        return read_pdf_ocr(content)
    fields, confidence, warnings = parser.parse_bill_text(text)
    if fields.units_billed is None and ocr_available():
        # The text layer exists but did not yield a bill (scrambled columns, odd
        # encoding). The printed page is the ground truth — read that instead.
        try:
            ocr_result = read_pdf_ocr(content)
        except Exception:
            ocr_result = None
        if ocr_result is not None and ocr_result.fields.units_billed is not None:
            ocr_result.warnings = [
                "The text inside this PDF was hard to read, so BillSahi read the printed page instead."
            ] + ocr_result.warnings
            return ocr_result
    return ExtractionResult(
        fields=fields,
        confidence=confidence,
        source="pdf_text",
        source_detail="PDF text layer + deterministic label parser",
        warnings=warnings,
        unreadable_fields=[k for k in ("units_billed", "total_payable", "reading_date_current")
                           if getattr(fields, k, None) is None],
        raw_text_preview=text[:2000],
    )
