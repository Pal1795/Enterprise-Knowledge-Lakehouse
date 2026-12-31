# Pipeline accuracy: full data

Measured against the planted errors in the answer key. The data is made up, so expect lower
results on real data.

| Source | Error | Planted | Handled | False alarms |
|---|---|---:|---:|---:|
| csv.products | ambiguous_date | 32 | 32 | 0 |
| csv.products | amount_format | 59 | 59 | n/a |
| csv.products | column_renamed | 1 | 1 | n/a |
| csv.products | exact_duplicate | 30 | 30 | n/a |
| csv.products | mixed_date_format | 145 | 145 | n/a |
| json.tickets | ambiguous_date | 33 | 33 | 0 |
| json.tickets | exact_duplicate | 25 | 25 | n/a |
| json.tickets | missing_customer_id | 25 | 25 | 0 |
| json.tickets | mixed_date_format | 117 | 117 | n/a |
| json.tickets | unknown_product_id | 15 | 15 | 0 |
| pdf.policies | outdated_policy_version | 2 | 2 | 0 |
| postgres.order_lines | unknown_product_id | 1,250 | 1,250 | 0 |
| postgres.orders | missing_customer_id | 1,000 | 1,000 | 0 |
| postgres.orders | order_deleted_after_load | 400 | 400 | n/a |
| postgres.orders | order_updated_after_load | 2,380 | 2,380 | n/a |
| postgres.orders | unknown_customer_id | 600 | 600 | 0 |

## Customer matching

| Measure | Result |
|---|---:|
| Pairs that are really the same person | 2,000 |
| Pairs merged | 1,733 |
| Merged correctly | 1,732 |
| Precision (merges that were right) | 99.9% |
| Recall (real pairs that were merged) | 86.6% |
| Pairs sent to review | 266 |
| Of those, really the same person | 264 |
