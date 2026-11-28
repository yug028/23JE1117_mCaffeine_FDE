from datetime import date
from decimal import Decimal

import pytest

from app.checks import run_checks
from app.parsing import format_inr, parse_date, parse_money
from app.services import normalise_input


@pytest.mark.parametrize("raw", ["₹1,24,500.00", "Rs. 124500", "INR 1,24,500", "124,500", "Rs.1,24,500/-", " 124500.0 "])
def test_money_formats_parse_to_same_value(raw):
    assert parse_money(raw) == Decimal("124500.00")


@pytest.mark.parametrize("raw", ["", "abc", "1.2.3", "₹", None])
def test_bad_money_is_none(raw):
    assert parse_money(raw) is None


@pytest.mark.parametrize("raw", ["15-11-2026", "15/11/2026", "15.11.2026", "15 Nov 2026", "2026-11-15", "15th November 2026"])
def test_dates_day_month_year(raw):
    assert parse_date(raw) == date(2026, 11, 15)


def test_indian_grouping():
    assert format_inr(Decimal("124500")) == "₹1,24,500.00"
    assert format_inr(Decimal("254200.5")) == "₹2,54,200.50"
    assert format_inr(Decimal("95")) == "₹95.00"


def _po(total, lines):
    return normalise_input({"po_number": "PO-1", "po_date": "15-11-2026", "vendor_name": "V",
                            "document_total": total, "line_items": lines})


LINES = [
    {"sku": "MC-001", "description": "Body Wash", "quantity": "500", "unit_price": "120", "line_total": "60000"},
    {"sku": "MC-014", "description": "Scrub", "quantity": "300", "unit_price": "95", "line_total": "28500"},
    {"sku": "HY-203", "description": "Sunscreen", "quantity": "200", "unit_price": "180", "line_total": "36000"},
]


def test_matching_totals_pass():
    r = run_checks(_po("₹1,24,500.00", LINES))
    assert r.ok and r.totals_match is True and r.calculated_total == Decimal("124500.00")


def test_printed_total_mismatch_flagged():
    r = run_checks(_po("₹1,42,500.00", LINES))
    assert not r.ok and r.totals_match is False
    assert "document_total" in r.fields


def test_within_one_rupee_tolerance():
    assert run_checks(_po("124500.80", LINES)).ok


def test_line_maths_flagged():
    lines = [dict(LINES[0], line_total="6000")]  # ₹60,000 typed as ₹6,000
    r = run_checks(_po("6000", lines))
    assert "line_items.0.line_total" in r.fields


def test_non_positive_quantity_and_price():
    lines = [dict(LINES[0], quantity="0", unit_price="-5")]
    r = run_checks(_po("60000", lines))
    assert {"line_items.0.quantity", "line_items.0.unit_price"} <= r.fields


def test_no_lines_is_not_silently_passed():
    r = run_checks(_po("100", []))
    assert r.line_items_checked is False and r.totals_match is None
    assert any("Line items not checked" in i.message for i in r.issues)


def test_required_fields():
    r = run_checks(normalise_input({}))
    assert {"po_number", "po_date", "vendor_name", "document_total"} <= r.fields
    assert not r.ok
