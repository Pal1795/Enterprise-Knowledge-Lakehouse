-- A rejected return pays nothing. A refunded one pays something, but never more than the price paid.
select return_id, return_status, refund_amount, line_amount
from {{ ref('fct_returns') }}
where (return_status = 'rejected' and refund_amount <> 0)
    or (return_status = 'refunded' and (refund_amount <= 0 or refund_amount > line_amount))
