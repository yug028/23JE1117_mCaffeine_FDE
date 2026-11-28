"""PO workflow: create, edit, submit, approve, reject.

Both the JSON API and the HTML pages call these functions, so every rule is enforced once,
on the server, no matter which way the request came in.
"""
import logging
import re

from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import checks, permissions
from .extraction import extract_po
from .models import ActionHistory, LineItem, PurchaseOrder, Status, User, utcnow
from .parsing import parse_date, parse_money, parse_quantity
from .storage import StorageError, get_storage, new_key

log = logging.getLogger("po.services")
INVALID = "__invalid__"


# ---------- input normalisation ----------

def _clean_text(v) -> str | None:
    if v is None:
        return None
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s or None


def normalise_po_number(v) -> str | None:
    s = _clean_text(v)
    return s.upper().replace(" ", "") if s else None


def _parse_or_invalid(raw, parser):
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    val = parser(raw)
    return INVALID if val is None else val


def normalise_input(raw: dict) -> dict:
    """Raw strings from a form/JSON -> typed values (or INVALID markers for the checks to report)."""
    lines = []
    for li in raw.get("line_items") or []:
        row = {
            "sku": _clean_text(li.get("sku")),
            "description": _clean_text(li.get("description")),
            "quantity": _parse_or_invalid(li.get("quantity"), parse_quantity),
            "unit_price": _parse_or_invalid(li.get("unit_price"), parse_money),
            "line_total": _parse_or_invalid(li.get("line_total"), parse_money),
        }
        if any(v is not None for v in row.values()):  # skip completely blank rows from the form
            lines.append(row)
    return {
        "po_number": normalise_po_number(raw.get("po_number")),
        "po_date": _parse_or_invalid(raw.get("po_date"), parse_date),
        "vendor_name": _clean_text(raw.get("vendor_name")),
        "document_total": _parse_or_invalid(raw.get("document_total"), parse_money),
        "line_items": lines,
    }


def po_to_check_input(po: PurchaseOrder) -> dict:
    return {
        "po_number": po.po_number,
        "po_date": po.po_date,
        "vendor_name": po.vendor_name,
        "document_total": po.document_total,
        "line_items": [
            {"sku": li.sku, "description": li.description, "quantity": li.quantity,
             "unit_price": li.unit_price, "line_total": li.line_total}
            for li in po.line_items
        ],
    }


def _ok(v):
    return None if v == INVALID else v


def _apply(po: PurchaseOrder, data: dict) -> None:
    po.po_number = data["po_number"]
    po.po_date = _ok(data["po_date"])
    po.vendor_name = data["vendor_name"]
    po.document_total = _ok(data["document_total"])
    po.line_items.clear()
    for i, li in enumerate(data["line_items"]):
        po.line_items.append(LineItem(
            position=i, sku=li["sku"], description=li["description"],
            quantity=_ok(li["quantity"]), unit_price=_ok(li["unit_price"]), line_total=_ok(li["line_total"]),
        ))


def _history(db: Session, po: PurchaseOrder, user: User, action: str, frm, to, remark=None) -> None:
    db.add(ActionHistory(po_id=po.id, actor_id=user.id, action=action, from_status=frm, to_status=to, remark=remark))


def _flush_or_duplicate(db: Session, po_number: str | None) -> None:
    """The UNIQUE constraint is the real duplicate check (it also wins races between two uploads).
    The message never says whose PO it is or what is in it."""
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"PO number {po_number} already exists. Duplicate POs cannot be entered twice.",
        )


# ---------- operations ----------

def create_from_upload(db: Session, user: User, filename: str, data: bytes) -> tuple[PurchaseOrder, object]:
    permissions.ensure_can_create(user)
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="That file is not a PDF.")
    ex = extract_po(data)
    po = PurchaseOrder(creator_id=user.id, status=Status.DRAFT, pdf_filename=(filename or "upload.pdf")[:255])
    if ex.readable:
        po.extraction_method = "text_layer"
        raw = {"po_number": ex.po_number, "po_date": ex.po_date_raw, "vendor_name": ex.vendor_name,
               "document_total": ex.total_raw, "line_items": ex.line_items}
        _apply(po, normalise_input(raw))
        po.extraction_note = "; ".join(ex.warnings) or None
    else:
        # Never fill the form with garbage: an unreadable PDF gives an empty form to fill by hand.
        po.extraction_method = "manual"
        po.extraction_note = ex.reason + " Please enter the details by hand."
    db.add(po)
    _flush_or_duplicate(db, po.po_number)  # stops a re-sent PO before anything is stored

    key = new_key(filename)
    try:
        get_storage().put(key, data)
    except StorageError as e:
        db.rollback()
        log.error("PDF upload to storage failed for user=%s: %s", user.username, e)
        raise HTTPException(status_code=502, detail="We couldn't store the PDF right now. Please try again in a minute.")
    po.pdf_key = key
    _history(db, po, user, "CREATED", None, Status.DRAFT,
             f"From PDF '{po.pdf_filename}' ({'read automatically' if ex.readable else 'unreadable, manual entry'})")
    db.commit()
    log.info("PO created id=%s number=%s by=%s method=%s", po.id, po.po_number, user.username, po.extraction_method)
    return po, ex


def create_manual(db: Session, user: User, raw: dict) -> PurchaseOrder:
    permissions.ensure_can_create(user)
    data = normalise_input(raw)
    po = PurchaseOrder(creator_id=user.id, status=Status.DRAFT, extraction_method="manual")
    _apply(po, data)
    db.add(po)
    _flush_or_duplicate(db, po.po_number)
    _history(db, po, user, "CREATED", None, Status.DRAFT, "Entered by hand")
    db.commit()
    return po


def update_po(db: Session, user: User, po: PurchaseOrder, raw: dict) -> checks.CheckResult:
    permissions.ensure_can_edit(user, po)
    data = normalise_input(raw)
    _apply(po, data)
    po.updated_at = utcnow()
    _flush_or_duplicate(db, po.po_number)
    db.commit()
    return checks.run_checks(data)


def submit_po(db: Session, user: User, po: PurchaseOrder) -> checks.CheckResult:
    permissions.ensure_can_submit(user, po)
    # Checks run again here on what is stored, whatever the browser showed or sent.
    result = checks.run_checks(po_to_check_input(po))
    if not result.ok:
        raise HTTPException(status_code=422, detail={"message": "Fix the highlighted problems before submitting.",
                                                     **result.to_dict()})
    frm = po.status
    res = db.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.id == po.id, PurchaseOrder.status.in_(Status.EDITABLE))
        .values(status=Status.SUBMITTED, updated_at=utcnow())
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="This PO was already submitted.")
    _history(db, po, user, "RESUBMITTED" if frm == Status.REJECTED else "SUBMITTED", frm, Status.SUBMITTED)
    db.commit()
    db.refresh(po)
    return result


def decide_po(db: Session, user: User, po: PurchaseOrder, approve: bool, reason: str | None) -> None:
    permissions.ensure_can_decide(user, po)
    reason = _clean_text(reason)
    if not approve and not reason:
        raise HTTPException(status_code=400, detail="A reason is required to reject a PO.")  # rule 6
    to = Status.APPROVED if approve else Status.REJECTED
    # Atomic: the WHERE clause re-checks status and creator inside the database, so two
    # simultaneous clicks (or two approvers) cannot both succeed.
    res = db.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.id == po.id,
               PurchaseOrder.status == Status.SUBMITTED,
               PurchaseOrder.creator_id != user.id)
        .values(status=to, updated_at=utcnow())
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="This PO has already been decided.")
    _history(db, po, user, "APPROVED" if approve else "REJECTED", Status.SUBMITTED, to, reason)
    db.commit()
    db.refresh(po)
    log.info("PO %s id=%s by=%s", to, po.id, user.username)
