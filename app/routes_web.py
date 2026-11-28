"""Server-rendered pages. They call exactly the same permissions/services as the JSON API;
hiding a button in a template is a convenience, never the protection."""
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import checks, config, permissions, services
from .db import SessionLocal, get_db
from .models import PurchaseOrder, Status, User
from .parsing import format_date, format_inr, format_qty
from .security import authenticate, optional_user, require_user
from .storage import StorageError, get_storage

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
templates.env.filters.update(inr=format_inr, ddmmyyyy=format_date, qty=format_qty)


def _ist(dt):
    from datetime import timedelta, timezone
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%d-%m-%Y %H:%M IST")


templates.env.filters["ist"] = _ist


def flash(request: Request, message: str, kind: str = "info") -> None:
    request.session.setdefault("flash", []).append({"kind": kind, "message": message})


def _queue_count(user: User) -> int:
    """Number of POs waiting for this approver (sidebar badge). Same rule as the queue view."""
    with SessionLocal() as db:
        return db.scalar(
            select(func.count()).select_from(PurchaseOrder)
            .where(PurchaseOrder.status == Status.SUBMITTED, PurchaseOrder.creator_id != user.id)
        ) or 0


def session_user(request: Request) -> User | None:
    """The logged-in user for pages rendered outside a route (error handlers)."""
    if "session" not in request.scope or request.session.get("uid") is None:
        return None
    with SessionLocal() as db:
        return db.get(User, request.session["uid"])


def render(request: Request, name: str, user: User | None, status_code: int = 200, **ctx):
    msgs = request.session.pop("flash", []) if "session" in request.scope else []
    try:
        nav_queue = _queue_count(user) if user is not None and user.is_approver else 0
    except Exception:  # never let the sidebar badge break a page (e.g. the error page during a DB outage)
        nav_queue = 0
    return templates.TemplateResponse(
        request, name, {"user": user, "flashes": msgs, "Status": Status, "nav_queue": nav_queue, **ctx},
        status_code=status_code)


def _detail(e: HTTPException) -> str:
    return e.detail["message"] if isinstance(e.detail, dict) else str(e.detail)


# ---------- auth ----------

@router.get("/")
def home(user: User | None = Depends(optional_user)):
    return RedirectResponse("/pos" if user else "/login", status_code=303)


@router.get("/login")
def login_page(request: Request, user: User | None = Depends(optional_user)):
    if user:
        return RedirectResponse("/pos", status_code=303)
    return render(request, "login.html", None)


@router.post("/login")
async def login_submit(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    user = authenticate(db, form.get("username", ""), form.get("password", ""))
    if user is None:
        flash(request, "Wrong username or password.", "error")
        return RedirectResponse("/login", status_code=303)
    request.session.clear()
    request.session["uid"] = user.id
    return RedirectResponse("/pos", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ---------- list / create ----------

STATUSES = [Status.DRAFT, Status.SUBMITTED, Status.APPROVED, Status.REJECTED]


@router.get("/pos")
def list_page(request: Request, view: str | None = None, status: str | None = None, q: str | None = None,
              user: User = Depends(require_user), db: Session = Depends(get_db)):
    query = permissions.visible_pos_query(user)  # the permission rule always comes first
    if view is None:
        view = "queue" if (user.is_approver and not user.is_creator) else "mine"
    if view == "queue" and user.is_approver:
        query = query.where(PurchaseOrder.status == Status.SUBMITTED, PurchaseOrder.creator_id != user.id)
    elif view == "mine" or not user.is_approver:
        view = "mine"
        query = query.where(PurchaseOrder.creator_id == user.id)
    in_view = db.scalars(query.order_by(PurchaseOrder.updated_at.desc())).all()

    counts = {s: sum(1 for p in in_view if p.status == s) for s in STATUSES}
    amounts = {s: sum((p.document_total or 0) for p in in_view if p.status == s) for s in STATUSES}
    status = (status or "").upper()
    pos = [p for p in in_view if not status or p.status == status]
    term = (q or "").strip().lower()
    if term:
        pos = [p for p in pos if term in (p.po_number or "").lower() or term in (p.vendor_name or "").lower()]
    return render(request, "list.html", user, pos=pos, view=view, counts=counts, amounts=amounts,
                  total=len(in_view), status=status, q=q or "", statuses=STATUSES)


@router.get("/pos/new")
def new_page(request: Request, user: User = Depends(require_user)):
    permissions.ensure_can_create(user)
    return render(request, "new.html", user)


@router.post("/pos/upload")
async def upload(request: Request, file: UploadFile = File(...), user: User = Depends(require_user),
                 db: Session = Depends(get_db)):
    data = await file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(data) > config.MAX_UPLOAD_BYTES:
        flash(request, "That PDF is larger than 5 MB.", "error")
        return RedirectResponse("/pos/new", status_code=303)
    try:
        po, ex = services.create_from_upload(db, user, file.filename, data)
    except HTTPException as e:
        if e.status_code in (400, 409, 502):
            flash(request, _detail(e), "error")
            return RedirectResponse("/pos/new", status_code=303)
        raise
    if ex.readable:
        flash(request, "We read this PDF automatically. Review every value; problems are highlighted.", "success")
    else:
        flash(request, "This PDF can't be read automatically: " + ex.reason + " Please fill in the form by hand.",
              "warning")
    return RedirectResponse(f"/pos/{po.id}/edit", status_code=303)


@router.post("/pos/manual")
def manual(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = services.create_manual(db, user, {})
    return RedirectResponse(f"/pos/{po.id}/edit", status_code=303)


# ---------- view / edit ----------

def _form_to_raw(form) -> dict:
    cols = ["sku", "description", "quantity", "unit_price", "line_total"]
    lists = {c: form.getlist(f"li_{c}") for c in cols}
    n = max((len(v) for v in lists.values()), default=0)
    return {
        "po_number": form.get("po_number"),
        "po_date": form.get("po_date"),
        "vendor_name": form.get("vendor_name"),
        "document_total": form.get("document_total"),
        "line_items": [{c: (lists[c][i] if i < len(lists[c]) else "") for c in cols} for i in range(n)],
    }


def _po_to_form(po: PurchaseOrder) -> dict:
    return {
        "po_number": po.po_number or "",
        "po_date": format_date(po.po_date),
        "vendor_name": po.vendor_name or "",
        "document_total": f"{po.document_total:.2f}" if po.document_total is not None else "",
        "line_items": [
            {"sku": li.sku or "", "description": li.description or "", "quantity": format_qty(li.quantity),
             "unit_price": f"{li.unit_price:.2f}" if li.unit_price is not None else "",
             "line_total": f"{li.line_total:.2f}" if li.line_total is not None else ""}
            for li in po.line_items
        ],
    }


@router.get("/pos/{po_id}")
def view_page(request: Request, po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    result = checks.run_checks(services.po_to_check_input(po))
    return render(request, "view.html", user, po=po, check=result)


@router.get("/pos/{po_id}/edit")
def edit_page(request: Request, po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    try:
        permissions.ensure_can_edit(user, po)
    except HTTPException as e:
        flash(request, _detail(e), "error")
        return RedirectResponse(f"/pos/{po.id}", status_code=303)
    result = checks.run_checks(services.po_to_check_input(po))
    return render(request, "edit.html", user, po=po, form=_po_to_form(po), check=result)


@router.post("/pos/{po_id}/edit")
async def edit_submit(request: Request, po_id: int, user: User = Depends(require_user),
                      db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    form = await request.form()
    raw = _form_to_raw(form)
    try:
        result = services.update_po(db, user, po, raw)
    except HTTPException as e:
        if e.status_code == 409 and po.status in Status.EDITABLE:  # duplicate PO number
            db.refresh(po)
            result = checks.run_checks(services.normalise_input(raw))
            result.issues.insert(0, checks.Issue("po_number", _detail(e)))
            return render(request, "edit.html", user, po=po, form=raw, check=result)
        flash(request, _detail(e), "error")
        return RedirectResponse(f"/pos/{po.id}", status_code=303)

    if form.get("action") == "submit":
        if not result.ok:
            flash(request, "Saved, but not submitted: fix the highlighted problems first.", "error")
            return render(request, "edit.html", user, po=po, form=raw, check=result)
        try:
            services.submit_po(db, user, po)
        except HTTPException as e:
            flash(request, _detail(e), "error")
            return render(request, "edit.html", user, po=po, form=raw, check=result)
        flash(request, f"PO {po.po_number} submitted for approval.", "success")
        return RedirectResponse(f"/pos/{po.id}", status_code=303)

    flash(request, "Draft saved." if result.ok else "Draft saved. Some checks still fail (highlighted).",
          "success" if result.ok else "warning")
    return render(request, "edit.html", user, po=po, form=raw, check=result)


# ---------- decisions ----------

@router.post("/pos/{po_id}/approve")
def approve(request: Request, po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    try:
        services.decide_po(db, user, po, approve=True, reason=None)
        flash(request, f"PO {po.po_number} approved.", "success")
    except HTTPException as e:
        flash(request, _detail(e), "error")
    return RedirectResponse(f"/pos/{po_id}", status_code=303)


@router.post("/pos/{po_id}/reject")
async def reject(request: Request, po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    form = await request.form()
    try:
        services.decide_po(db, user, po, approve=False, reason=form.get("reason"))
        flash(request, f"PO {po.po_number} rejected.", "success")
    except HTTPException as e:
        flash(request, _detail(e), "error")
    return RedirectResponse(f"/pos/{po_id}", status_code=303)


@router.get("/pos/{po_id}/pdf")
def open_pdf(request: Request, po_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    po = permissions.get_po_for(db, user, po_id)
    if not po.pdf_key:
        raise HTTPException(status_code=404, detail="This PO has no PDF attached.")
    storage = get_storage()
    try:
        url = storage.signed_url(po.pdf_key)
        if url:
            return RedirectResponse(url, status_code=303)  # private bucket, link expires in minutes
        return Response(storage.get(po.pdf_key), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{po.pdf_filename or "po.pdf"}"'})
    except (StorageError, OSError):
        raise HTTPException(status_code=502, detail="The PDF store is not reachable right now. Please try again.")
