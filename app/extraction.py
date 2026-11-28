"""Read a PO out of a digital PDF's text layer.

Pipeline:
  1. Open the PDF with PyMuPDF and pull words with their positions.
  2. Decide if the text layer is *usable* (not just present): a scan has no text,
     and a garbled layer has text that isn't language. If unusable we stop and say why;
     we never fill the form with garbage.
  3. Rebuild visual lines by grouping words on the same baseline (PDFs store text in
     drawing order, so "PO TOTAL :" and its amount can come out on different lines).
  4. Header fields by label regexes (several label spellings); line items from the rows
     between the table header and the total line.

The result is only a suggestion: every value then goes through checks.run_checks.
"""
import re
from dataclasses import dataclass, field

import pymupdf

from .parsing import parse_date, parse_money, parse_quantity


@dataclass
class Extraction:
    readable: bool
    method: str  # "text_layer" or "manual"
    reason: str = ""  # why it was unreadable, shown to the user
    po_number: str | None = None
    po_date_raw: str | None = None
    vendor_name: str | None = None
    total_raw: str | None = None
    line_items: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------- 1/2. text layer and readability ----------

_WORDLIKE = re.compile(r"^[A-Za-z0-9₹$%&@#'\"()\[\]{}.,:;/\\+\-_=*|!?~<>]+$")
_KNOWN_WORDS = {
    "po", "p.o.", "purchase", "order", "date", "vendor", "supplier", "total", "qty", "quantity",
    "amount", "price", "rate", "description", "sku", "item", "grand", "number", "no.", "gst", "gstin",
}


def _text_quality(words: list[str]) -> tuple[float, int]:
    """Share of tokens that look like normal printable words, and count of PO vocabulary hits."""
    if not words:
        return 0.0, 0
    good = sum(1 for w in words if _WORDLIKE.match(w) and "�" not in w)
    vocab = sum(1 for w in words if w.lower().strip(":#") in _KNOWN_WORDS)
    return good / len(words), vocab


def assess_readability(words: list[str], page_has_images: bool) -> tuple[bool, str]:
    alnum = sum(ch.isalnum() for w in words for ch in w)
    if alnum < 20:
        if page_has_images:
            return False, "This looks like a scanned PDF (an image with no text layer)."
        return False, "This PDF has no readable text."
    ratio, vocab = _text_quality(words)
    # A healthy digital PO is ~100% word-like and uses words like 'PO', 'Total', 'Qty'.
    # Sample 4 has plenty of text, but it is replacement characters and random glyphs.
    if ratio < 0.85 or vocab < 2:
        return False, (
            "The PDF has a text layer, but it is garbled (it does not contain readable words). "
            "It looks normal on screen but the hidden text is unusable."
        )
    return True, ""


# ---------- 3. rebuild lines ----------

@dataclass
class Line:
    text: str
    words: list  # (char_offset, x0, x1, text) so a regex match can be mapped back to a position


def _visual_lines(page) -> list[Line]:
    words = page.get_text("words")  # x0, y0, x1, y1, text, block, line, word_no
    words.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    groups: list[list] = []
    for w in words:
        mid = (w[1] + w[3]) / 2
        if groups and abs(groups[-1][0] - mid) <= 3.0:
            groups[-1][1].append(w)
        else:
            groups.append([mid, [w]])
    out = []
    for _, ws in groups:
        ws.sort(key=lambda w: w[0])
        parts, pos, text = [], 0, ""
        for w in ws:
            if text:
                text += " "
            pos = len(text)
            text += w[4]
            parts.append((pos, w[0], w[2], w[4]))
        out.append(Line(text, parts))
    return out


def _x_at(line: Line, char_offset: int) -> float:
    for start, x0, _x1, t in line.words:
        if start <= char_offset < start + len(t) + 1:
            return x0
    return line.words[0][1]


def _value_below(lines: list[Line], i: int, x: float) -> str | None:
    """Boxed header grids put the value under its label: take the words in the next
    line or two that start near the label's x position."""
    for line in lines[i + 1:i + 3]:
        picked, last_x1 = [], None
        for _s, x0, x1, t in line.words:
            if not picked and abs(x0 - x) <= 12:
                picked.append(t)
                last_x1 = x1
            elif picked and x0 - last_x1 <= 8:
                picked.append(t)
                last_x1 = x1
            elif picked:
                break
        if picked:
            return " ".join(picked)
    return None


# ---------- 4. fields ----------

_MONEY = r"(?:₹|Rs\.?|INR)?\s*\d[\d,]*(?:\.\d{1,2})?(?:/-)?"
_PO_LABEL = (
    r"(?:P\.?\s?O\.?\s*(?:Number|No\.?|#)|Purchase\s+Order\s+(?:Number|No\.?|#)|Order\s+(?:Number|No\.?|#)|PO\s*#)"
)
_PO_NUMBER_RE = re.compile(_PO_LABEL + r"\s*[:#.\-]?\s*([A-Z0-9][A-Z0-9\-/_.]{2,})", re.IGNORECASE)
_DATE_VALUE = r"(\d{1,2}[\-/.]\d{1,2}[\-/.]\d{2,4}|\d{1,2}(?:st|nd|rd|th)?[\s\-][A-Za-z]{3,9}[\s\-,]+\d{4}|\d{4}-\d{2}-\d{2})"
_DATE_RE = re.compile(r"(?:P\.?O\.?\s*Date|Order\s+Date|Date)\s*[:.\-]?\s*" + _DATE_VALUE, re.IGNORECASE)
_VENDOR_RE = re.compile(r"^\s*(?:Vendor|Supplier)(?:\s+Name)?\s*[:\-]?\s*(.*)$", re.IGNORECASE)
_TOTAL_RE = re.compile(
    r"(?:PO\s+Total|Grand\s+Total|Total\s+Amount|Net\s+Total|Order\s+Total|Total)\s*(?:\(.*?\))?\s*[:\-]?\s*(" + _MONEY + r")\s*$",
    re.IGNORECASE,
)
_TABLE_HEADER_RE = re.compile(r"\b(Qty|Quantity)\b.*\b(Amount|Total|Value)\b", re.IGNORECASE)
_TOTAL_LINE_RE = re.compile(r"\b(total|sub-?total)\b", re.IGNORECASE)
_ITEM_RE = re.compile(
    r"^(?:(?P<sr>\d{1,3})\.?\s+)?"
    r"(?P<sku>[A-Z]{1,6}[\-/]?[A-Z0-9]*\d[A-Z0-9\-/]*)\s+"
    r"(?P<desc>.+?)\s+"
    r"(?P<qty>\d[\d,]*(?:\.\d+)?)\s*(?:pcs|nos|units|ea)?\.?\s+"
    r"(?P<price>" + _MONEY + r")\s+"
    r"(?P<amount>" + _MONEY + r")\s*$",
    re.IGNORECASE,
)
_STOP_WORDS_FOR_WRAP = re.compile(r"^(terms|note|notes|amount in words|authori[sz]ed|for\s)", re.IGNORECASE)


_PO_LABEL_RE = re.compile(_PO_LABEL, re.IGNORECASE)
_DATE_LABEL_RE = re.compile(r"(?:P\.?O\.?\s*Date|Order\s+Date)", re.IGNORECASE)
_DATE_ONLY_RE = re.compile(_DATE_VALUE)


def _find_header(objs: list[Line], ex: Extraction) -> None:
    lines = [l.text for l in objs]
    for i, line in enumerate(lines):
        if ex.po_number is None:
            m = _PO_NUMBER_RE.search(line)
            if m and re.search(r"\d", m.group(1)):  # a PO number has digits; "ORDER" is the next label
                ex.po_number = m.group(1).rstrip(".").upper()
            else:
                lab = _PO_LABEL_RE.search(line)
                if lab:
                    below = _value_below(objs, i, _x_at(objs[i], lab.start()))
                    if below and re.search(r"\d", below):
                        ex.po_number = below.split()[0].upper()
        if ex.po_date_raw is None:
            m = _DATE_RE.search(line)
            if m:
                ex.po_date_raw = m.group(1)
            else:
                lab = _DATE_LABEL_RE.search(line)
                if lab:
                    below = _value_below(objs, i, _x_at(objs[i], lab.start()))
                    d = _DATE_ONLY_RE.search(below or "")
                    if d:
                        ex.po_date_raw = d.group(1)
        if ex.vendor_name is None:
            m = _VENDOR_RE.match(line)
            if m:
                value = m.group(1).strip()
                if (not value or value.isupper()) and i + 1 < len(lines):
                    # "SUPPLIER" heading (maybe beside another heading like "DELIVER TO"):
                    # the name is the text under the heading
                    value = _value_below(objs, i, objs[i].words[0][1]) or ""
                # stop at a column gap, e.g. "Vendor : ABC Industries    Delivery : ..."
                value = re.split(r"\s{2,}|\s+(?:Delivery|Payment|GSTIN)\s*:", value)[0].strip(" :")
                ex.vendor_name = value or None
    # The last total-looking line on the page is the PO total (sub-totals come before it).
    for line in lines:
        m = _TOTAL_RE.search(line)
        if m and not re.search(r"sub-?total", line, re.IGNORECASE):
            ex.total_raw = m.group(1).strip()


def _find_line_items(lines: list[str], ex: Extraction) -> None:
    start = next((i for i, l in enumerate(lines) if _TABLE_HEADER_RE.search(l)), None)
    if start is None:
        ex.warnings.append("No line-item table found; enter line items by hand if the PO has them.")
        return
    items: list[dict] = []
    for line in lines[start + 1:]:
        if _TOTAL_LINE_RE.search(line) or _STOP_WORDS_FOR_WRAP.match(line):
            break
        m = _ITEM_RE.match(line.strip())
        if m:
            items.append({
                "sku": m.group("sku").upper(),
                "description": m.group("desc").strip(),
                "quantity": str(parse_quantity(m.group("qty"))),
                "unit_price": str(parse_money(m.group("price"))),
                "line_total": str(parse_money(m.group("amount"))),
            })
        elif items and line.strip() and not re.search(r"\d[\d,]*\.\d{2}\s*$", line):
            # A row with no numbers right after an item: the description wrapped onto a second line.
            items[-1]["description"] += " " + line.strip()
        elif line.strip():
            ex.warnings.append(f"Could not read table row: {line.strip()[:80]}")
    ex.line_items = items


def extract_po(pdf_bytes: bytes) -> Extraction:
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return Extraction(False, "manual", "This file could not be opened as a PDF.")
    if doc.needs_pass:
        return Extraction(False, "manual", "This PDF is password-protected.")

    lines: list[Line] = []
    all_words: list[str] = []
    has_images = False
    for page in doc:
        all_words += [w[4] for w in page.get_text("words")]
        has_images = has_images or bool(page.get_images())
        lines += _visual_lines(page)
    doc.close()

    readable, reason = assess_readability(all_words, has_images)
    if not readable:
        return Extraction(False, "manual", reason)

    ex = Extraction(True, "text_layer")
    _find_header(lines, ex)
    _find_line_items([l.text for l in lines], ex)
    if ex.po_date_raw and parse_date(ex.po_date_raw) is None:
        ex.warnings.append(f"Date '{ex.po_date_raw}' was found but not understood.")
    return ex
