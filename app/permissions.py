"""Every authorization rule in one place. Routes never decide permissions themselves.

Status codes:
  401  not logged in                      (security.require_user)
  403  logged in, can see the PO, but this action is not yours to take
  404  the PO does not exist OR you are not allowed to see it  (we do not reveal which)
  409  the action is not allowed in the PO's current status
"""
from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import PurchaseOrder, Status, User


def can_view(user: User, po: PurchaseOrder) -> bool:
    # Rule 4: creators see their own POs.
    if po.creator_id == user.id:
        return True
    # Rule 7: approvers see POs from all creators once they have left DRAFT
    # (SUBMITTED to decide; APPROVED/REJECTED kept visible for audit).
    # Someone else's DRAFT is private work in progress.
    return user.is_approver and po.status != Status.DRAFT


def visible_pos_query(user: User):
    """The list query is built from the same rule as can_view, so the list can never leak a PO."""
    q = select(PurchaseOrder)
    conds = [PurchaseOrder.creator_id == user.id]
    if user.is_approver:
        conds.append(PurchaseOrder.status != Status.DRAFT)
    return q.where(or_(*conds))


def get_po_for(db: Session, user: User, po_id: int) -> PurchaseOrder:
    """Load a PO the caller may see, or 404.

    404 (not 403) for someone else's PO: a 403 would confirm that PO id exists,
    letting a creator enumerate other people's POs by id.
    """
    po = db.get(PurchaseOrder, po_id)
    if po is None or not can_view(user, po):
        raise HTTPException(status_code=404, detail="Purchase order not found.")
    return po


def ensure_can_edit(user: User, po: PurchaseOrder) -> None:
    if po.creator_id != user.id:
        # Visible but not yours (e.g. an approver opening a creator's PO): approvers never edit contents.
        raise HTTPException(status_code=403, detail="Only the PO's creator can edit it.")
    if po.status not in Status.EDITABLE:
        raise HTTPException(
            status_code=409, detail=f"This PO is {po.status} and locked; it can only be edited while DRAFT or REJECTED."
        )


def ensure_can_submit(user: User, po: PurchaseOrder) -> None:
    if po.creator_id != user.id:
        raise HTTPException(status_code=403, detail="Only the PO's creator can submit it.")
    if po.status not in Status.EDITABLE:
        raise HTTPException(status_code=409, detail=f"This PO is already {po.status}.")


def ensure_can_decide(user: User, po: PurchaseOrder) -> None:
    """Approve / reject. Order matters: role first, then self-approval, then status."""
    if not user.is_approver:
        raise HTTPException(status_code=403, detail="Only approvers can approve or reject POs.")  # rule 2
    if po.creator_id == user.id:
        raise HTTPException(status_code=403, detail="You cannot approve or reject a PO you created.")  # rule 3
    if po.status != Status.SUBMITTED:
        raise HTTPException(status_code=409, detail=f"Only SUBMITTED POs can be decided; this one is {po.status}.")  # rule 5


def ensure_can_create(user: User) -> None:
    if not user.is_creator:
        raise HTTPException(status_code=403, detail="Only creators can raise POs.")
