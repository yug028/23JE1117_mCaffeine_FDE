# PEP Brands: Purchase Order Approvals

**Admission number:** 23JE1117 · **Full name:** Yug Kaliraman

This app replaces the "PO PDF in email → retype into a sheet → WhatsApp Finance" process. A creator uploads the PO and the app reads and checks it. The creator fixes anything flagged and submits. A **different** person then approves it, or rejects it with a reason, and every step is recorded.

## Live URL and test logins

**App:** https://pep-po-approvals.onrender.com · **Health:** [/health](https://pep-po-approvals.onrender.com/health) · **API docs:** [/api/docs](https://pep-po-approvals.onrender.com/api/docs)

All users share the password **`PepYug028`**. Log in with either the username or the email.

| Username | Email | Role |
|---|---|---|
| `creator1` | creator1@example.com | Creator |
| `creator2` | creator2@example.com | Creator (can't see creator1's POs) |
| `approver1` | approver1@example.com | Approver |
| `lead1` | lead1@example.com | Creator + Approver (can't approve own POs) |

The Render free tier sleeps when idle, so the first load can take 30–60 s. If the Supabase project has paused after a week idle, use **Restore project** in the Supabase dashboard.

## Part 1 levels

**Core A, Core B, L1 and L2 all work.** Optional OCR was not attempted. No sample data is seeded: POs come from uploads or the "Enter by hand" form.

| Sample | Result |
|---|---|
| `sample_1_digital` | PO-2026-001, 15-11-2026, ABC Industries, 5 lines (the wrapped description is joined), ₹2,54,200. Totals match |
| `sample_2_mismatch` | Lines add up to ₹1,24,500 but the PO total says ₹1,42,500. The total is highlighted and submit is blocked |
| `sample_3_resent` | "PO number PO-2026-001 already exists". The PO isn't created, and the message doesn't reveal whose it is |
| `sample_4_garbled` | Flagged as a garbled text layer. The user gets an empty form for manual entry |

## Run locally

```bash
python -m venv .venv && .venv\Scripts\activate     # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env    # offline: AUTH_BACKEND=local, STORAGE_BACKEND=local, SEED_USER_PASSWORD=<any>, DATABASE_URL empty
uvicorn app.main:app --reload
pytest -q                 # 62 tests, fully offline
```
To run against Supabase instead, fill in the Supabase variables in `.env`. Full deployment steps are in [DEPLOY.md](DEPLOY.md).

## Architecture and request journey

```
Browser ─HTTPS─▶ Render: FastAPI ── signed session cookie (401) ── permissions.py (403/404)
                   │                 services.py (409, atomic updates, history) ── checks.py (422)
                   ├─HTTPS─▶ Supabase Auth      checks passwords
                   ├─SQL───▶ Supabase Postgres  users+roles, POs, UNIQUE(po_number), line items,
                   │                            append-only action_history, RLS on all tables
                   └─HTTPS─▶ Supabase Storage   private bucket, 5-minute signed links
Logs: stdout with timestamp + request id → Render log viewer
```

What happens when a creator clicks **Upload**:
1. The browser posts the PDF with the session cookie.
2. The server checks the login (401), that the user is a Creator (403), that the file is at most 5 MB (413) and that it is a PDF (400).
3. PyMuPDF reads the words with their positions, checks that the text is readable, and parses the header and line items.
4. The DRAFT PO is inserted and flushed. `UNIQUE(po_number)` rejects a duplicate here (409), **before** any file is stored.
5. The PDF is uploaded to the private bucket. If that fails, the database transaction is rolled back, so there is never a PO without its PDF.
6. A `CREATED` history row is written and everything is committed.
7. The server redirects to the review form. The checks run and failing fields are highlighted, with the PDF preview beside the form.

## Readable vs unreadable PDFs

The text layer must *make sense*, not just exist:
- Fewer than 20 letters/digits means a **scan**.
- If fewer than 85 % of the tokens look like normal words, or fewer than 2 PO words appear (`PO`, `Total`, `Qty`…), the text layer is **garbled**.

Either way the user is told why, and gets an empty form.

**How I'd add OCR:**
1. Render failing pages at 300 dpi, deskew them, and run Tesseract.
2. Send the text through the same parser and checks, saved as `extraction_method="ocr"`.
3. Typical OCR mistakes (0/O, 1/l, a lost decimal point, a dropped row) break qty × price or the sum of the lines, so the checks flag the field for a person.

The parser already handles sample 4's layout (boxed grid, `Purchase Order No.`, `Rs.`, `Grand Total`), and a test covers it.

## 401 / 403 / 404 and where the checks live

All rules are in `app/permissions.py` and `app/services.py`, used by both the pages and the JSON API. Templates only hide buttons for convenience. `tests/test_permissions_workflow.py` calls the API directly, the way curl would.

| Case | Code |
|---|---|
| Not logged in (`security.require_user`) | 401 |
| Non-approver decides; approving your **own** PO, even lead1 (`ensure_can_decide`, rechecked in the SQL `WHERE`) | 403 |
| Opening another creator's PO, or someone else's draft (`get_po_for`; lists use the same rule) | **404** |
| Editing a SUBMITTED/APPROVED PO, deciding a non-SUBMITTED PO, a second approve | 409 |
| Reject without a reason | 400 |
| Submit while checks fail (rerun on the server) | 422 |

I chose **404 over 403** because a 403 would confirm that the PO id exists, letting creators probe other people's POs. Approve is a single `UPDATE … WHERE status='SUBMITTED'`, so two clicks can't both succeed. A Postgres trigger blocks any edit or delete of the action history.

## Key decisions and libraries

- **Stack:** FastAPI, Jinja2 pages with hand-written CSS and vanilla JS, SQLAlchemy 2 with psycopg 3, PyMuPDF, httpx, pytest. No starter template or UI library.
- **Auth:** Supabase Auth checks passwords. Roles and all authorization live in our own `users` table and code. Public sign-ups are disabled. After login, the app keeps a signed `HttpOnly`/`Secure` session cookie.
- **Data safety:**
  - Row Level Security is on with no policies, so Supabase's public API reads nothing.
  - Money is `NUMERIC` + `Decimal`, never float.
  - Dates are stored in ISO format and shown as DD-MM-YYYY.
  - `₹1,24,500.00`, `Rs. 124500` and `INR 1,24,500` all parse to the same value.
- **Ops:**
  - `/health` checks the database.
  - Users see friendly errors with a reference id that matches a log line.
  - Startup logs each key's type and length (never the value).
  - Secrets live only in env vars, and `.env.example` lists names only.

## Known limitations and next steps

**Limitations:**
- No OCR.
- Only single-page POs were tested.
- One table row per line is expected.
- No CSRF token (relies on `SameSite=Lax`), no rate limiting and no password reset.
- No migration tool.
- The database is in Tokyo, which adds a little latency.

**Next:** OCR through the same checks, e-mail-in ingestion, vendor rate checks against past POs, approval limits by amount, and an audit CSV export.

## AI usage

Built in one Claude Code session.
- **Full, unedited export:** [`ai-session/export.md`](ai-session/export.md)
- **Public share link:** [`ai-session/link.md`](ai-session/link.md)
