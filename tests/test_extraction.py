from decimal import Decimal

import pymupdf

from app.checks import run_checks
from app.extraction import extract_po
from app.services import normalise_input

from .conftest import SAMPLES


def _read(name):
    return extract_po((SAMPLES / name).read_bytes())


def _checked(ex):
    return run_checks(normalise_input({"po_number": ex.po_number, "po_date": ex.po_date_raw,
                                       "vendor_name": ex.vendor_name, "document_total": ex.total_raw,
                                       "line_items": ex.line_items}))


def test_sample1_digital_header_and_lines():
    ex = _read("sample_1_digital.pdf")
    assert ex.readable and ex.method == "text_layer"
    assert ex.po_number == "PO-2026-001"
    assert ex.po_date_raw == "15-11-2026"
    assert ex.vendor_name == "ABC Industries"
    assert len(ex.line_items) == 5
    # description that wraps onto a second line is joined back together
    assert ex.line_items[3]["description"] == "Coffee Body Scrub with Arabica Extract and Walnut Shell 250g"
    assert ex.line_items[4] == {"sku": "HY-118", "description": "Vitamin C Face Serum 30ml",
                                "quantity": "400", "unit_price": "245.50", "line_total": "98200.00"}
    r = _checked(ex)
    assert r.ok and r.totals_match and r.calculated_total == Decimal("254200.00")


def test_sample2_mismatch_is_flagged():
    ex = _read("sample_2_mismatch.pdf")
    assert ex.po_number == "PO-2026-003"  # label "P.O. #"
    r = _checked(ex)
    assert r.calculated_total == Decimal("124500.00")
    assert r.totals_match is False and not r.ok


def test_sample3_same_po_number_other_date_format():
    ex = _read("sample_3_resent.pdf")
    assert ex.po_number == "PO-2026-001" and ex.po_date_raw == "15 Nov 2026"


def test_sample4_garbled_text_layer_is_unreadable():
    ex = _read("sample_4_garbled.pdf")
    assert not ex.readable and ex.method == "manual"
    assert "garbled" in ex.reason
    assert ex.po_number is None and ex.line_items == []  # never fill the form with garbage


def test_not_a_pdf():
    assert not extract_po(b"hello").readable


def test_blank_pdf_is_unreadable():
    doc = pymupdf.open()
    doc.new_page()
    assert not extract_po(doc.tobytes()).readable


def test_second_template_digital():
    """Sample 4's *layout* (Purchase Order No., Order Date, Sr. column, Rs., Grand Total) as a clean digital PDF."""
    doc = pymupdf.open()
    p = doc.new_page()
    rows = [
        (50, 80, "Purchase Order No."), (250, 80, "Order Date"),
        (50, 100, "PO-2026-005"), (250, 100, "22/11/2026"),
        (50, 140, "SUPPLIER"), (50, 160, "Green Leaf Naturals"),
        (50, 200, "Sr."), (80, 200, "Item Code"), (160, 200, "Item Description"), (380, 200, "Qty"),
        (430, 200, "Rate (Rs.)"), (500, 200, "Amount (Rs.)"),
        (50, 220, "1"), (80, 220, "HY-305"), (160, 220, "Niacinamide Face Toner 150ml"), (380, 220, "600"),
        (430, 220, "88.00"), (500, 220, "52,800.00"),
        (50, 240, "2"), (80, 240, "MC-042"), (160, 240, "Coffee Lip Balm 4.5g"), (380, 240, "1,200"),
        (430, 240, "28.50"), (500, 240, "34,200.00"),
        (380, 280, "Grand Total"), (480, 280, "Rs. 87,000.00"),
    ]
    for x, y, t in rows:
        p.insert_text((x, y), t, fontsize=9)
    ex = extract_po(doc.tobytes())
    assert ex.readable
    assert ex.po_number == "PO-2026-005"
    assert ex.po_date_raw == "22/11/2026"
    assert ex.total_raw == "Rs. 87,000.00"
    assert [li["sku"] for li in ex.line_items] == ["HY-305", "MC-042"]
    assert ex.line_items[1]["quantity"] == "1200"
    assert ex.vendor_name == "Green Leaf Naturals"  # name under a "SUPPLIER" heading
    r = _checked(ex)
    assert r.ok and r.totals_match is True
