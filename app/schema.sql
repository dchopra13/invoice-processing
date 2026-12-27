CREATE TABLE IF NOT EXISTS vendors (
    vendor_id           text PRIMARY KEY,
    name                text NOT NULL,
    alternative_names   text[] NOT NULL,
    tax_id              text NOT NULL UNIQUE,
    approval_status     text NOT NULL,
    email               text NOT NULL,
    phone               text NOT NULL,
    bank_name           text NOT NULL,
    bank_routing_number text NOT NULL,
    bank_account_number text NOT NULL
);
CREATE TABLE IF NOT EXISTS purchase_orders (
    po_number     text PRIMARY KEY,
    vendor_id     text NOT NULL REFERENCES vendors,
    status        text NOT NULL,
    order_date    date NOT NULL,
    currency      text NOT NULL,
    tax_rate      numeric(6,4) NOT NULL,
    owner_name    text NOT NULL,
    owner_email   text NOT NULL,
    service_start date,
    service_end   date
);
CREATE TABLE IF NOT EXISTS po_lines (
    po_number          text NOT NULL REFERENCES purchase_orders,
    line_number        integer NOT NULL,
    description        text NOT NULL,
    unit               text NOT NULL,
    quantity_ordered   numeric(12,2) NOT NULL CHECK (quantity_ordered > 0),
    quantity_received  numeric(12,2) NOT NULL CHECK (quantity_received >= 0),
    quantity_billed    numeric(12,2) NOT NULL CHECK (quantity_billed BETWEEN 0 AND quantity_ordered),
    unit_price         numeric(12,2) NOT NULL CHECK (unit_price >= 0),
    quantity_per_month numeric(12,2),
    PRIMARY KEY (po_number, line_number)
);
CREATE TABLE IF NOT EXISTS data_loads (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    reason    text NOT NULL
);

-- One row per uploaded invoice
CREATE TABLE IF NOT EXISTS runs (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    state          text NOT NULL DEFAULT 'running'
                   CHECK (state IN ('running','ready','needs_review','approved','rejected','error')),
    attempt        integer NOT NULL DEFAULT 1,
    file_name      text NOT NULL,
    pdf            bytea NOT NULL,
    is_scan        boolean NOT NULL,
    reading        jsonb,
    vendor_id      text,
    vendor_name    text,
    invoice_number text,
    number_key     text,
    total          numeric(14,2),
    po_number      text,
    matches        jsonb,
    summary        text NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS runs_number ON runs (vendor_id, number_key);
CREATE TABLE IF NOT EXISTS run_pages (
    run_id bigint NOT NULL REFERENCES runs,
    page   integer NOT NULL,
    width  integer NOT NULL,
    height integer NOT NULL,
    image  bytea NOT NULL,
    PRIMARY KEY (run_id, page)
);
CREATE TABLE IF NOT EXISTS run_steps (
    run_id      bigint NOT NULL REFERENCES runs,
    position    integer NOT NULL,
    key         text NOT NULL,
    status      text NOT NULL DEFAULT 'waiting',
    duration_ms numeric(12,1),
    result      jsonb,
    PRIMARY KEY (run_id, key)
);
CREATE TABLE IF NOT EXISTS run_events (
    id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id bigint NOT NULL REFERENCES runs,
    at     timestamptz NOT NULL DEFAULT clock_timestamp(),
    text   text NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    run_id           bigint PRIMARY KEY REFERENCES runs,
    decision         text NOT NULL CHECK (decision IN ('approved','rejected')),
    name             text NOT NULL,
    reason           text NOT NULL,
    number_confirmed boolean NOT NULL,
    decided_at       timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS balance_changes (
    run_id      bigint NOT NULL REFERENCES runs,
    po_number   text NOT NULL,
    line_number integer NOT NULL,
    description text NOT NULL,
    unit        text NOT NULL,
    unit_price  numeric(12,2) NOT NULL,
    left_before numeric(12,2) NOT NULL,
    left_after  numeric(12,2) NOT NULL,
    PRIMARY KEY (run_id, line_number)
);

-- Added with the edge cases. Each line is safe to run again on a database that already has it.
ALTER TABLE data_loads ADD COLUMN IF NOT EXISTS version text;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS model text;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS net numeric(14,2);           -- amount before tax, once the totals agree
ALTER TABLE runs ADD COLUMN IF NOT EXISTS items jsonb;                 -- what is billed, as PO lines where known
ALTER TABLE runs ADD COLUMN IF NOT EXISTS wording jsonb;               -- AI's wording matches, kept for re-checks
ALTER TABLE runs ADD COLUMN IF NOT EXISTS charges jsonb;               -- accepted charges that are not on the PO
ALTER TABLE runs ADD COLUMN IF NOT EXISTS problems text[] NOT NULL DEFAULT '{}';
ALTER TABLE runs ADD COLUMN IF NOT EXISTS exceptions integer NOT NULL DEFAULT 0;
ALTER TABLE balance_changes ADD COLUMN IF NOT EXISTS price_increase numeric(12,2) NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS resolutions (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      bigint NOT NULL REFERENCES runs,
    problem_key text NOT NULL,       -- includes the amounts, so it stops applying if the problem changes
    action      text NOT NULL,
    resolves    boolean NOT NULL,    -- false for a call that didn't confirm the bank details
    name        text NOT NULL,
    reason      text NOT NULL,
    details     jsonb NOT NULL DEFAULT '{}',
    at          timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE runs ADD COLUMN IF NOT EXISTS po_inferred boolean NOT NULL DEFAULT false;
