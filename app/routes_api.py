"""JSON API (/api/...). Usable with curl/Postman via the session cookie from POST /api/login.

Every handler: require_user (401) -> permissions.get_po_for (404) -> services.* (403/409/422).
"""
from fastapi import APIRouter, Body, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session

from . import config, permissions, services
from .db import get_db
from .models import PurchaseOrder, User
from .security import authenticate, require_user
from .serialize import po_to_dict
from .storage import StorageError, get_storage

router = APIRouter(prefix="/api")


@router.post("/login")
def api_login(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    user = authenticate(db, payload.get("username", ""), payload.get("password", ""))
    if user is None:
        raise HTTPException(status_code=401, detail="Wrong username or password.")
    request.session.clear()
    request.session["uid"] = user.id
    return {"username": user.username, "roles": user.roles}


@router.post("/logout")
def api_logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(require_user)):
    return {"username": user.username, "roles": user.roles}


@router.get("/pos")
def list_pos(status: str | None = None, user: User = Depends(require_user), db: Session = Depends(get_db)):
    q = permissions.visible_pos_query(user)
    if status:
        q = q.where(PurchaseOrder.status == status.upper())
    pos = db.scalars(q.order_by(PurchaseOrder.updated_at.desc())).all()
    return [po_to_dict(p, full=False) for p in pos]


@router.post("/pos/upload", status_code=201)
async def upload(file: UploadFile = File(...), user: User = Depends(require_user), db: Session = Depends(get_db)):
    data = await file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF is larger than 5 MB.")
    po, ex = services.create_from_upload(db, user, file.filename, data)
    out = po_to_dict(po)
    out["readable"] = ex.readable
    return out


@router.post("/pos", status_code=201)
def create_manual(payload: dict = Body(...), user: User = Depends(require_user), db: Session = Depends(get_db)):
    return po_to_dict(services.create_manual(db, user, payload))


@router.get("/pos/{po_id}")
def get_po(po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return po_to_dict(permissions.get_po_for(db, user, po_id))


@router.put("/pos/{po_id}")
def edit_po(po_id: int, payload: dict = Body(...), user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    services.update_po(db, user, po, payload)
    return po_to_dict(po)


@router.post("/pos/{po_id}/submit")
def submit(po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    services.submit_po(db, user, po)
    return po_to_dict(po)


@router.post("/pos/{po_id}/approve")
def approve(po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    services.decide_po(db, user, po, approve=True, reason=None)
    return po_to_dict(po)


@router.post("/pos/{po_id}/reject")
def reject(po_id: int, payload: dict = Body(default={}), user: User = Depends(require_user),
           db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    services.decide_po(db, user, po, approve=False, reason=payload.get("reason"))
    return po_to_dict(po)


@router.get("/pos/{po_id}/pdf")
def pdf_link(po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    if not po.pdf_key:
        raise HTTPException(status_code=404, detail="This PO has no PDF attached.")
    try:
        url = get_storage().signed_url(po.pdf_key) or f"/pos/{po.id}/pdf"
    except StorageError:
        raise HTTPException(status_code=502, detail="The PDF store is not reachable right now.")
    return {"url": url, "expires_in_seconds": config.SIGNED_URL_SECONDS}

# Deliberately absent: any endpoint that edits or deletes action history.
