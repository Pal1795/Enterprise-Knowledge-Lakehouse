select
    returns.return_id,
    returns.order_line_id,
    lines.order_id,
    lines.product_id,
    lines.person_id,
    lines.order_date,
    returns.return_date,
    returns.return_date - orders.delivered_date as days_since_delivery,
    returns.return_reason,
    returns.was_opened,
    returns.return_status,
    lines.line_amount,
    returns.refund_amount
from {{ ref('stg_returns') }} as returns
inner join {{ ref('fct_order_lines') }} as lines on returns.order_line_id = lines.order_line_id
inner join {{ ref('fct_orders') }} as orders on lines.order_id = orders.order_id
