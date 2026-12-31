select
    order_line_id,
    order_id,
    product_id,
    quantity,
    unit_price,
    line_amount
from {{ source('silver', 'order_lines') }}
