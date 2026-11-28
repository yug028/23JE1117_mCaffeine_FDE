from .checks import run_checks
from .models import PurchaseOrder
from .services import po_to_check_input


def _num(v):
    return float(v) if v is not None else None  # JSON output only; storage stays Decimal


def po_to_dict(po: PurchaseOrder, full: bool = True) -> dict:
    check = run_checks(po_to_check_input(po))
    d = {
        "id": po.id,
        "po_number": po.po_number,
        "po_date": po.po_date.isoformat() if po.po_date else None,
        "vendor_name": po.vendor_name,
        "status": po.status,
        "created_by": po.creator.username,
        "document_total": _num(po.document_total),
        "calculated_total": _num(check.calculated_total),
        "totals_match": check.totals_match,
        "extraction_method": po.extraction_method,
    }
    if full:
        d["line_items"] = [
            {"sku": li.sku, "description": li.description, "quantity": _num(li.quantity),
             "unit_price": _num(li.unit_price), "line_total": _num(li.line_total)}
            for li in po.line_items
        ]
        d["extraction_note"] = po.extraction_note
        d["checks"] = check.to_dict()
        d["has_pdf"] = bool(po.pdf_key)
        d["history"] = [
            {"action": h.action, "by": h.actor.username, "from": h.from_status, "to": h.to_status,
             "remark": h.remark, "at": h.created_at.isoformat()}
            for h in po.history
        ]
    return d
