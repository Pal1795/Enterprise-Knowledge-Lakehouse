# Data dictionary: generated sources

All of this is made up. `make generate SIZE=small|full` writes it to `data/generated/<size>/`.

## `raw/`: what the pipeline may read

| Path | Content |
|---|---|
| `source_db/initial/*.csv` | Sales database as of 22 December 2025, loaded into Postgres by `make seed` |
| `source_db/changes/*.csv` | Later inserts, updates and deletes, applied by `make changes` |
| `products/products_YYYY-MM.csv` | Product catalogue at the end of each month |
| `tickets/tickets_NNN.jsonl` | Support tickets, one JSON object per line, in no particular order |
| `policies/*.pdf` | Company policies. Two have an older version as well. |

### Postgres tables

| Table | One row per | Notes |
|---|---|---|
| `customers` | Customer record | A person can have two records |
| `orders` | Order | `customer_id` can be missing or unknown; `delivered_at` is empty until delivery |
| `order_lines` | Product on an order | `product_id` can be unknown |
| `returns` | Returned order line | `opened`, `reason` and the policy in force decide `status` and `refund_amount` |

Every table has `updated_at`. Times are in UTC and amounts in US dollars.

### Product files

`product_id`, `product_name`, `brand`, `category`, `list_price`, `launch_date`. From January 2025, `list_price` is called
`unit_price`.

### Tickets

`ticket_id`, `created_at`, `channel`, `customer` (`id`, `name`, `email`, `phone`), `order_id`, `product_id`, `subject`,
`body`. A ticket can mention an order that reaches Postgres only with the later changes.

## `truth/`: only for tests and evaluation

| File | Content |
|---|---|
| `answer_key.csv` | Every planted error: `source`, `record_id`, `error_type`, `original_value`, `changed_value` |
| `ticket_labels.csv` | True topic and product problem of each ticket, and whether its wording is kept for evaluation |
| `ticket_personal_data.csv` | Names, emails and phone numbers written in ticket text |

In the answer key, product rows are identified as `YYYY-MM:product_id`. For duplicate customers, `original_value` is the
person's first customer ID.

`manifest.json` lists the checksum of every file.

# Data dictionary: lakehouse tables

Delta tables in `data/lakehouse/<size>/`. Columns that start with `_` record where a row came from: `_source`, `_run_id`
and `_loaded_at`, plus `_source_row` and `_checksum` for files.

## Bronze: as received

| Table | One row per |
|---|---|
| `sales_customers`, `sales_orders`, `sales_order_lines`, `sales_returns` | Row in Postgres. `_deleted_at` is set once it disappears there. |
| `product_files` | Line in a product CSV, as text |
| `tickets` | Line in a ticket file, unparsed |
| `policy_pages` | Page of a policy PDF |
| `guidance_sections` | Section of a GOV.UK page |

## Silver: clean

| Table | One row per | Notes |
|---|---|---|
| `customers` | Customer record | Records of the same person share a `person_id` |
| `customer_matches` | Pair of similar records | `decision` is `match` or `review`; `rule` says why |
| `orders`, `order_lines`, `returns` | Order, line, return | Customer and product IDs have been checked |
| `product_snapshots` | Product and month | Keeps price history |
| `tickets` | Ticket | `order_available` is false if the order is deleted or quarantined |
| `policy_pages` | Page of a policy | `effective_from`, `effective_to` and `is_current` show which version applies |
| `guidance_sections` | Section of a GOV.UK page | |
| `quarantine` | Rejected row | `table_name`, `record_id`, `reason` and the values as JSON |

`pipeline_runs` has one row per step and run, with times, row counts, status and any error.

## Gold: reporting tables

DuckDB file `data/lakehouse/<size>/gold.duckdb`, built by the dbt project in `warehouse/`. `make docs` creates a page with
every column, its tests and how the tables depend on each other.

| Table | One row per |
|---|---|
| `dim_customers` | Person, with matched records combined |
| `dim_products` | Product |
| `dim_dates` | Day |
| `fct_orders`, `fct_order_lines` | Order, product on an order |
| `fct_returns` | Return request |
| `fct_tickets` | Support ticket: product, date, channel and topic, without its text |
| `mart_product_performance` | Product: sales, return rate, top return reason, tickets |
| `mart_monthly_product_activity` | Product and month: sales and returns |
| `mart_product_ticket_topics` | Product and topic: number of labelled tickets |

The `main_staging` schema holds views used only while building.

## Made by the local models

| Location in `data/lakehouse/<size>/` | One row per |
|---|---|
| `enriched/ticket_labels.jsonl` | Labelled ticket: topic, model, label version and a hash of the text it was based on |
| `search_index/` (Chroma) | Passage: a policy section, a GOV.UK section or a masked ticket, with its embedding and source |
