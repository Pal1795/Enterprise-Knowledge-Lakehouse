select
    lines.order_line_id,
    lines.order_id,
    lines.product_id,
    orders.person_id,
    orders.order_date,
    orders.is_cancelled,
    lines.quantity,
    lines.unit_price,
    lines.line_amount
from {{ ref('stg_order_lines') }} as lines
inner join {{ ref('fct_orders') }} as orders on lines.order_id = orders.order_id
