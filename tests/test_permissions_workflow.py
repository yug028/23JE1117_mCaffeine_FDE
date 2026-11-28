"""Every rule from section 3, exercised through the JSON API the way curl/Postman would."""
from fastapi.testclient import TestClient

from app.main import app

from .conftest import upload

GOOD = {
    "po_date": "01-12-2026", "vendor_name": "Test Vendor", "document_total": "1,000",
    "line_items": [{"sku": "T-1", "description": "Thing", "quantity": "10", "unit_price": "100", "line_total": "1000"}],
}
_n = [100]


def new_po(client, **over):
    _n[0] += 1
    body = {**GOOD, "po_number": f"PO-T-{_n[0]}", **over}
    r = client.post("/api/pos", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def submitted_po(client):
    po = new_po(client)
    assert client.post(f"/api/pos/{po['id']}/submit").status_code == 200
    return po


def test_no_login_is_401(_started):
    c = TestClient(app)
    assert c.get("/api/pos").status_code == 401
    assert c.post("/api/pos/1/approve").status_code == 401
    assert c.get("/api/pos/1").status_code == 401


def test_wrong_password_401(_started):
    c = TestClient(app)
    assert c.post("/api/login", json={"username": "creator1", "password": "nope"}).status_code == 401


def test_creator_cannot_see_other_creators_po(login):
    c1, c2 = login("creator1"), login("creator2")
    po = new_po(c1)
    assert c2.get(f"/api/pos/{po['id']}").status_code == 404
    assert c2.put(f"/api/pos/{po['id']}", json=GOOD).status_code == 404
    assert c2.post(f"/api/pos/{po['id']}/submit").status_code == 404
    assert po["id"] not in [p["id"] for p in c2.get("/api/pos").json()]


def test_creator_cannot_approve(login):
    c1, c2 = login("creator1"), login("creator2")
    po = submitted_po(c1)
    # creator2 can't even see it -> 404; creator1 sees it but isn't an approver -> 403
    assert c2.post(f"/api/pos/{po['id']}/approve").status_code == 404
    assert c1.post(f"/api/pos/{po['id']}/approve").status_code == 403


def test_lead_cannot_approve_own_po(login):
    lead = login("lead1")
    po = submitted_po(lead)
    assert lead.post(f"/api/pos/{po['id']}/approve").status_code == 403
    assert lead.post(f"/api/pos/{po['id']}/reject", json={"reason": "x"}).status_code == 403
    # but another approver can
    assert login("approver1").post(f"/api/pos/{po['id']}/approve").status_code == 200


def test_lead_can_approve_someone_elses_po(login):
    po = submitted_po(login("creator1"))
    assert login("lead1").post(f"/api/pos/{po['id']}/approve").json()["status"] == "APPROVED"


def test_approver_does_not_see_drafts_and_cannot_edit(login):
    c1, a = login("creator1"), login("approver1")
    draft = new_po(c1)
    assert a.get(f"/api/pos/{draft['id']}").status_code == 404
    sub = submitted_po(c1)
    assert a.get(f"/api/pos/{sub['id']}").status_code == 200
    assert a.put(f"/api/pos/{sub['id']}", json=GOOD).status_code == 403


def test_double_approve_is_409_and_approved_is_final(login):
    c1, a = login("creator1"), login("approver1")
    po = submitted_po(c1)
    assert a.post(f"/api/pos/{po['id']}/approve").status_code == 200
    assert a.post(f"/api/pos/{po['id']}/approve").status_code == 409
    assert a.post(f"/api/pos/{po['id']}/reject", json={"reason": "late"}).status_code == 409
    assert c1.put(f"/api/pos/{po['id']}", json=GOOD).status_code == 409
    assert c1.post(f"/api/pos/{po['id']}/submit").status_code == 409


def test_only_submitted_can_be_decided(login):
    c1, a = login("creator1"), login("lead1")
    po = new_po(c1)  # DRAFT, invisible to approvers
    assert a.post(f"/api/pos/{po['id']}/approve").status_code == 404


def test_reject_needs_reason_then_resubmit_same_po(login):
    c1, a = login("creator1"), login("approver1")
    po = submitted_po(c1)
    assert a.post(f"/api/pos/{po['id']}/reject", json={"reason": "   "}).status_code == 400
    assert a.post(f"/api/pos/{po['id']}/reject", json={}).status_code == 400
    r = a.post(f"/api/pos/{po['id']}/reject", json={"reason": "Rate for T-1 looks wrong"})
    assert r.json()["status"] == "REJECTED"
    # submitted PO is locked; rejected PO is editable by its creator
    assert c1.put(f"/api/pos/{po['id']}", json={**GOOD, "po_number": po["po_number"], "vendor_name": "Fixed"}).status_code == 200
    r = c1.post(f"/api/pos/{po['id']}/submit")
    assert r.json()["status"] == "SUBMITTED"
    hist = [(h["action"], h["by"], h["remark"]) for h in r.json()["history"]]
    assert hist == [("CREATED", "creator1", "Entered by hand"), ("SUBMITTED", "creator1", None),
                    ("REJECTED", "approver1", "Rate for T-1 looks wrong"), ("RESUBMITTED", "creator1", None)]


def test_submitted_po_is_locked(login):
    c1 = login("creator1")
    po = submitted_po(c1)
    assert c1.put(f"/api/pos/{po['id']}", json=GOOD).status_code == 409


def test_submit_blocked_when_checks_fail(login):
    c1 = login("creator1")
    po = new_po(c1, document_total="9,999")
    r = c1.post(f"/api/pos/{po['id']}/submit")
    assert r.status_code == 422
    assert "document_total" in [i["field"] for i in r.json()["error"]["issues"]]


def test_no_history_edit_or_delete_endpoints(login):
    c1 = login("creator1")
    po = new_po(c1)
    for m in ("put", "patch", "delete"):
        assert getattr(c1, m)(f"/api/pos/{po['id']}/history").status_code in (404, 405)


def test_upload_flow_duplicate_and_mismatch(login):
    c1, c2 = login("creator1"), login("creator2")
    r = upload(c1, "sample_1_digital.pdf")
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["po_number"] == "PO-2026-001" and po["po_date"] == "2026-11-15"
    assert po["extraction_method"] == "text_layer" and po["totals_match"] is True
    assert po["document_total"] == 254200.0 and len(po["line_items"]) == 5
    assert c1.get(f"/api/pos/{po['id']}/pdf").status_code == 200

    # re-sent copy, by anyone: stopped, without revealing whose it is
    for client in (c1, c2):
        r = upload(client, "sample_3_resent.pdf")
        assert r.status_code == 409
        assert "already exists" in r.json()["error"] and "creator1" not in r.json()["error"]

    r = upload(c1, "sample_2_mismatch.pdf")
    assert r.status_code == 201 and r.json()["totals_match"] is False
    assert c1.post(f"/api/pos/{r.json()['id']}/submit").status_code == 422

    r = upload(c2, "sample_4_garbled.pdf")
    assert r.status_code == 201
    g = r.json()
    assert g["readable"] is False and g["extraction_method"] == "manual" and g["po_number"] is None
    assert "garbled" in g["extraction_note"]


def test_editing_into_an_existing_number_is_409(login):
    c1, c2 = login("creator1"), login("creator2")
    a = new_po(c1)
    b = new_po(c2)
    r = c2.put(f"/api/pos/{b['id']}", json={**GOOD, "po_number": a["po_number"].lower()})
    assert r.status_code == 409 and "already exists" in r.json()["error"]


def test_non_pdf_upload_rejected(login):
    c1 = login("creator1")
    r = c1.post("/api/pos/upload", files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 400


def test_health(_started):
    r = TestClient(app).get("/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


def test_web_pages_render(login):
    c1 = login("creator1")
    po = new_po(c1)
    assert c1.get("/pos").status_code == 200
    assert c1.get(f"/pos/{po['id']}").status_code == 200
    assert c1.get(f"/pos/{po['id']}/edit").status_code == 200
    assert "Not found" in login("creator2").get(f"/pos/{po['id']}").text
    assert TestClient(app).get("/pos", follow_redirects=False).status_code == 303  # to /login
