# Deploying: Supabase (database, auth, file storage) + Render (the app)

```
Browser ──HTTPS──▶ Render (FastAPI app)
                     ├──▶ Supabase Auth      checks passwords (POST /auth/v1/token)
                     ├──▶ Supabase Postgres  POs, line items, history, user roles
                     └──▶ Supabase Storage   private bucket "po-pdfs", signed links
```

Supabase cannot run a Python web server (it hosts the database, auth, storage and Deno edge functions),
so the FastAPI app runs on Render's free tier and uses Supabase for everything else. No credit card is needed for either.

---

## Part A: Supabase (about 10 minutes)

### A1. Create the project
1. Go to https://supabase.com and sign in with GitHub.
2. Click **New project**.
   - **Name:** `pep-po-approvals`
   - **Database password:** click *Generate a password* and **save it**. You need it in step A5.
   - **Region:** *South Asia (Mumbai)*
   - **Plan:** Free
3. Wait 1–2 minutes until the project is ready.

### A2. Create the tables, security rules and storage bucket
1. In the left sidebar, open **SQL Editor** and click **New query**.
2. Paste the whole contents of [`supabase/schema.sql`](supabase/schema.sql) and click **Run**. You should see *"Success. No rows returned"*.
3. Check the result:
   - **Table Editor** lists `users`, `purchase_orders`, `line_items`, `action_history`. Each one shows **RLS enabled**.
   - **Storage** shows a bucket **`po-pdfs`** that is **not** marked *Public*.

What the script does:
- creates the tables, including the `UNIQUE(po_number)` duplicate check;
- adds a trigger that blocks any edit or delete of the action history;
- turns on Row Level Security with no policies, so Supabase's public Data API can't read the tables;
- creates the private 5 MB, PDF-only bucket.

### A3. Configure Supabase Auth
1. Open **Authentication → Sign In / Providers**.
   - **Email** provider: **enabled**.
   - **Allow new users to sign up**: **OFF**. Only the app creates users; nobody can self-register with the public key.
   - *Confirm email* does not matter, because the app creates users already confirmed.
2. Leave **Authentication → Users** empty. The app creates the four test users on its first start.

### A4. Copy the API values
Open **Project Settings → API Keys** and use the **Legacy API keys** tab.

| Value | Where | Goes into env var |
|---|---|---|
| Project URL `https://<ref>.supabase.co` | Project Settings → Data API (or the top of the API page) | `SUPABASE_URL` |
| `anon` `public` key | Legacy API keys | `SUPABASE_ANON_KEY` |
| `service_role` `secret` key (click *Reveal*) | Legacy API keys | `SUPABASE_SERVICE_KEY` |

> ⚠️ The `service_role` key bypasses all security. It goes **only** into Render's environment settings and your local `.env`. Never commit it and never put it in the browser.

### A5. Copy the database connection string
1. Click **Connect** at the top of the dashboard and choose **Session pooler**.
   - Use the *Session pooler*, **not** *Direct connection*. The direct one is IPv6-only and Render can't reach it.
2. Copy the URI. It looks like:
   `postgresql://postgres.<ref>:[YOUR-PASSWORD]@aws-0-ap-south-1.pooler.supabase.com:5432/postgres`
3. Replace `[YOUR-PASSWORD]` with the database password from step A1.
   - If the password contains `@ : / ? # %`, URL-encode those characters. For example, `@` becomes `%40`.
4. This full string is `DATABASE_URL`.

---

## Part B: GitHub (5 minutes)

1. On GitHub, create a **new public** repo named `<AdmissionNumber>_mCaffeine_FDE`. Leave it empty: no README and no .gitignore.
2. Push the code from this folder (`po_app`):

```powershell
cd D:\Downloads\FDE_Assignment\po_app
git init
git add .
git commit -m "PO approvals app: Supabase auth, database and storage"
git branch -M main
git remote add origin https://github.com/<your-username>/<AdmissionNumber>_mCaffeine_FDE.git
git push -u origin main
```

3. Before pushing, run `git status` and make sure **`.env` is not listed**. `.gitignore` already excludes it.

---

## Part C: Render (10 minutes)

1. Go to https://render.com, sign in with GitHub and allow it access to the repo.
2. Click **New + → Blueprint** and pick the repo. Render reads [`render.yaml`](render.yaml).
3. Render asks for the values marked `sync: false`. Fill them in:

| Key | Value |
|---|---|
| `DATABASE_URL` | the Session pooler URI from A5, with your password |
| `SUPABASE_URL` | `https://<ref>.supabase.co` |
| `SUPABASE_ANON_KEY` | anon key from A4 |
| `SUPABASE_SERVICE_KEY` | service_role key from A4 |
| `SEED_USER_PASSWORD` | the password for the 4 test users (at least 6 characters, e.g. `Pep-Demo-2026!`) |

   Render sets the rest itself:
   - `AUTH_BACKEND=supabase`
   - `STORAGE_BACKEND=supabase`
   - `SUPABASE_BUCKET=po-pdfs`
   - `SESSION_HTTPS_ONLY=true`
   - `SECRET_KEY`, which it generates.
4. Click **Apply**. The first build takes about 3–5 minutes.
5. Open the service's **Logs**. You should see:
   ```
   INFO [po.seed] test users ready (4 new, auth=supabase)
   INFO [po.app] startup complete (db=postgresql, auth=supabase, storage=supabase)
   ```
   If you see `ERROR [po.app] config: SUPABASE_... is not set`, fix that env var under **Environment**. Render redeploys automatically.

---

## Part D: Check that it works (5 minutes)

Your URL looks like `https://pep-po-approvals.onrender.com`.

1. **Health:** open `<URL>/health`. You should get `{"status":"ok","database":"ok"}`.
2. **Users:** in Supabase **Authentication → Users** there should be four users:
   - `creator1@example.com`
   - `creator2@example.com`
   - `approver1@example.com`
   - `lead1@example.com`
3. **Log in** at `<URL>` as `creator1` (or `creator1@example.com`) with `SEED_USER_PASSWORD`.
4. **New PO:** upload `samples/sample_1_digital.pdf`. The form should be filled in and the totals should match. Submit it.
   - Supabase **Storage → po-pdfs → pos/** now has the file.
   - **Table Editor → purchase_orders** has the row.
5. Click **Open original PDF**. It opens through a signed link that expires after 5 minutes.
6. Log out and log in as `approver1`. Approve the PO from **Awaiting my decision**. The action history shows who did each step and when.
7. Upload `sample_3_resent.pdf` as `creator2`. It is refused with *"PO number PO-2026-001 already exists"*.
8. Put the live URL and the test password in the README.

---

## Running locally against Supabase

```powershell
cd D:\Downloads\FDE_Assignment\po_app
copy .env.example .env      # then fill in the same values as on Render (SESSION_HTTPS_ONLY=false locally)
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

To work fully offline, leave the Supabase variables empty and set `AUTH_BACKEND=local` and `STORAGE_BACKEND=local`. The app then uses SQLite, bcrypt and files on disk.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `/health` returns 503 | Database unreachable: wrong `DATABASE_URL`, a direct (IPv6) URL, an unencoded special character in the password, or a paused project | Use the Session pooler URI. In Supabase, **Restore** the project if it's paused (free projects pause after about 7 idle days) |
| Login says *"login service is not reachable"* (503) | `SUPABASE_URL` or `SUPABASE_ANON_KEY` is wrong or missing, or Supabase Auth is down | Check the Render logs for `login: Supabase Auth problem: …` |
| Login says *wrong username or password* for every user | The users were never seeded into Supabase Auth | Check the logs for `test users ready`. Make sure `SEED_USER_PASSWORD` and `SUPABASE_SERVICE_KEY` are set, then redeploy |
| Upload says *couldn't store the PDF* (502) | Bucket missing, wrong `SUPABASE_SERVICE_KEY`, or `SUPABASE_BUCKET` doesn't match | Re-run `schema.sql`. Check the logs for `upload failed: HTTP …` |
| Changing `SEED_USER_PASSWORD` later has no effect | Seeding never overwrites an existing Supabase user's password | Change it in Supabase **Authentication → Users → … → Reset password**, or delete the users there and in the `users` table, then redeploy |
| First page takes 30–60 s | Render's free tier sleeps when idle | Expected |
