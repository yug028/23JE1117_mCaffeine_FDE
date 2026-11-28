-- PEP Brands PO Approvals: Supabase setup.
-- Run once in Supabase Dashboard > SQL Editor > New query > paste > Run.
-- Safe to run again (everything is IF NOT EXISTS / OR REPLACE / ON CONFLICT).
-- The app also creates the tables on startup; running this first just makes the setup explicit.

-- ---------- tables ----------
CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    email         VARCHAR(200) NOT NULL UNIQUE,
    display_name  VARCHAR(100) NOT NULL,
    auth_user_id  VARCHAR(64)  UNIQUE,          -- = auth.users.id (Supabase Auth)
    password_hash VARCHAR(200),                 -- unused with Supabase Auth
    is_creator    BOOLEAN NOT NULL,
    is_approver   BOOLEAN NOT NULL
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id                SERIAL PRIMARY KEY,
    po_number         VARCHAR(64),
    po_date           DATE,
    vendor_name       VARCHAR(200),
    document_total    NUMERIC(14, 2),           -- money: NUMERIC, never float
    status            VARCHAR(20) NOT NULL,
    creator_id        INTEGER NOT NULL REFERENCES users (id),
    extraction_method VARCHAR(20) NOT NULL,
    extraction_note   TEXT,
    pdf_key           VARCHAR(300),
    pdf_filename      VARCHAR(255),
    created_at        TIMESTAMPTZ NOT NULL,
    updated_at        TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_purchase_orders_po_number UNIQUE (po_number)   -- the duplicate-PO check
);
CREATE INDEX IF NOT EXISTS ix_purchase_orders_creator_id ON purchase_orders (creator_id);
CREATE INDEX IF NOT EXISTS ix_purchase_orders_status     ON purchase_orders (status);

CREATE TABLE IF NOT EXISTS line_items (
    id          SERIAL PRIMARY KEY,
    po_id       INTEGER NOT NULL REFERENCES purchase_orders (id),
    position    INTEGER NOT NULL,
    sku         VARCHAR(64),
    description TEXT,
    quantity    NUMERIC(14, 3),
    unit_price  NUMERIC(14, 2),
    line_total  NUMERIC(14, 2)
);
CREATE INDEX IF NOT EXISTS ix_line_items_po_id ON line_items (po_id);

CREATE TABLE IF NOT EXISTS action_history (
    id          SERIAL PRIMARY KEY,
    po_id       INTEGER NOT NULL REFERENCES purchase_orders (id),
    actor_id    INTEGER NOT NULL REFERENCES users (id),
    action      VARCHAR(30) NOT NULL,
    from_status VARCHAR(20),
    to_status   VARCHAR(20),
    remark      TEXT,
    created_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_action_history_po_id ON action_history (po_id);

-- ---------- action history is append-only ----------
CREATE OR REPLACE FUNCTION action_history_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'action_history is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS action_history_no_change ON action_history;
CREATE TRIGGER action_history_no_change
    BEFORE UPDATE OR DELETE ON action_history
    FOR EACH ROW EXECUTE FUNCTION action_history_append_only();

-- ---------- lock the tables away from Supabase's public Data API ----------
-- RLS on + no policies: the anon/authenticated roles (used by the REST/Data API) see nothing.
-- The app connects as the "postgres" owner role, which RLS does not restrict.
ALTER TABLE users           ENABLE ROW LEVEL SECURITY;
ALTER TABLE purchase_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE line_items      ENABLE ROW LEVEL SECURITY;
ALTER TABLE action_history  ENABLE ROW LEVEL SECURITY;

-- ---------- private storage bucket for the PO PDFs ----------
-- Private (public = false): files open only through short-lived signed URLs made by the server.
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES ('po-pdfs', 'po-pdfs', false, 5242880, ARRAY['application/pdf'])
ON CONFLICT (id) DO NOTHING;

-- ---------- quick checks (optional) ----------
-- SELECT id, name, public FROM storage.buckets WHERE id = 'po-pdfs';
-- SELECT relname, relrowsecurity FROM pg_class WHERE relname IN ('users','purchase_orders','line_items','action_history');
