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
