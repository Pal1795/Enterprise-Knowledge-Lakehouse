-- The company sales system. Customer and product references have no foreign keys: as in many older
-- systems, the database does not stop bad IDs, so the pipeline has to catch them.
DROP TABLE IF EXISTS returns, order_lines, orders, customers;

CREATE TABLE customers (
    customer_id bigint PRIMARY KEY,
    first_name  text NOT NULL,
    last_name   text NOT NULL,
    email       text NOT NULL,
    phone       text NOT NULL,
    street      text NOT NULL,
    city        text NOT NULL,
    postcode    text NOT NULL,
    country     text NOT NULL,
    created_at  timestamp NOT NULL,
    updated_at  timestamp NOT NULL
);

CREATE TABLE orders (
    order_id     bigint PRIMARY KEY,
    customer_id  bigint,
    channel      text NOT NULL,
    status       text NOT NULL,
    ordered_at   timestamp NOT NULL,
    delivered_at timestamp,
    total_amount numeric(12, 2) NOT NULL,
    updated_at   timestamp NOT NULL
);

CREATE TABLE order_lines (
    order_line_id bigint PRIMARY KEY,
    order_id      bigint NOT NULL REFERENCES orders ON DELETE CASCADE,
    product_id    text NOT NULL,
    quantity      integer NOT NULL,
    unit_price    numeric(10, 2) NOT NULL,
    line_amount   numeric(12, 2) NOT NULL,
    updated_at    timestamp NOT NULL
);

CREATE TABLE returns (
    return_id     bigint PRIMARY KEY,
    order_line_id bigint NOT NULL REFERENCES order_lines ON DELETE CASCADE,
    requested_at  timestamp NOT NULL,
    reason        text NOT NULL,
    opened        boolean NOT NULL,
    status        text NOT NULL,
    refund_amount numeric(12, 2) NOT NULL,
    updated_at    timestamp NOT NULL
);

-- Incremental loads filter on updated_at.
CREATE INDEX ON customers (updated_at);
CREATE INDEX ON orders (updated_at);
CREATE INDEX ON order_lines (updated_at);
CREATE INDEX ON returns (updated_at);
-- Lets deletes cascade without scanning whole tables.
CREATE INDEX ON order_lines (order_id);
CREATE INDEX ON returns (order_line_id);
