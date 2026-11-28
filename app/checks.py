"""The PO checks. Run on the server on every save and again on submit, whatever the browser sent."""
from dataclasses import dataclass, field
from decimal import Decimal

from .parsing import format_inr as inr

TOLERANCE = Decimal("1.00")  # ₹1


@dataclass
class Issue:
    field: str  # e.g. "po_number", "document_total", "line_items.2.line_total"
    message: str
    blocking: bool = True


@dataclass
class CheckResult:
    issues: list[Issue] = field(default_factory=list)
    calculated_total: Decimal | None = None
    totals_match: bool | None = None  # None = line items not checked
    line_items_checked: bool = False

    @property
    def ok(self) -> bool:
        return not any(i.blocking for i in self.issues)

    @property
    def fields(self) -> set[str]:
        return {i.field for i in self.issues}

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "issues": [i.__dict__ for i in self.issues],
            "calculated_total": str(self.calculated_total) if self.calculated_total is not None else None,
            "totals_match": self.totals_match,
            "line_items_checked": self.line_items_checked,
        }


def run_checks(po: dict) -> CheckResult:
    """po is the normalised dict from services.normalise_input (Decimals/dates already parsed).

    Unparseable values arrive as the sentinel "__invalid__" so we can say *why* a field failed.
    """
    r = CheckResult()
    bad = "__invalid__"

    # 1. Required fields
    if not po.get("po_number"):
        r.issues.append(Issue("po_number", "PO number is required."))
    if po.get("po_date") == bad:
        r.issues.append(Issue("po_date", "Date not recognised. Use DD-MM-YYYY."))
    elif not po.get("po_date"):
        r.issues.append(Issue("po_date", "PO date is required."))
    if not po.get("vendor_name"):
        r.issues.append(Issue("vendor_name", "Vendor is required."))
    total = po.get("document_total")
    if total == bad:
        r.issues.append(Issue("document_total", "PO total is not a valid amount."))
        total = None
    elif total is None:
        r.issues.append(Issue("document_total", "PO total is required."))
    elif total <= 0:
        r.issues.append(Issue("document_total", "PO total must be greater than zero."))

    # 2 + 3. Valid numbers and line maths
    lines = po.get("line_items") or []
    calc = Decimal("0.00")
    lines_valid = True
    for i, li in enumerate(lines):
        p = f"line_items.{i}"
        qty, price, lt = li.get("quantity"), li.get("unit_price"), li.get("line_total")
        if not li.get("description") and not li.get("sku"):
            r.issues.append(Issue(f"{p}.description", f"Line {i + 1}: SKU or description is required."))
        if qty in (None, bad) or qty <= 0:
            r.issues.append(Issue(f"{p}.quantity", f"Line {i + 1}: quantity must be a positive number."))
            qty = None
        if price in (None, bad) or price <= 0:
            r.issues.append(Issue(f"{p}.unit_price", f"Line {i + 1}: unit price must be a positive amount."))
            price = None
        if lt in (None, bad):
            r.issues.append(Issue(f"{p}.line_total", f"Line {i + 1}: line total is missing or invalid."))
            lt = None
        if qty is not None and price is not None and lt is not None:
            expected = (qty * price).quantize(Decimal("0.01"))
            if abs(expected - lt) > TOLERANCE:
                r.issues.append(Issue(
                    f"{p}.line_total",
                    f"Line {i + 1}: {qty.normalize():f} × {inr(price)} = {inr(expected)}, but line total says {inr(lt)}.",
                ))
        if lt is None:
            lines_valid = False
        else:
            calc += lt

    # 4. PO maths
    if not lines:
        r.issues.append(Issue("line_items", "Line items not checked: this PO has no line items.", blocking=False))
    else:
        r.line_items_checked = True
        if lines_valid:
            r.calculated_total = calc
            if total is not None:
                r.totals_match = abs(calc - total) <= TOLERANCE
                if not r.totals_match:
                    r.issues.append(Issue(
                        "document_total",
                        f"Lines add up to {inr(calc)}, but the PO total says {inr(total)} (difference {inr(total - calc)}).",
                    ))
    # 5. Duplicates are enforced by the database unique constraint (see services.save_po).
    return r
