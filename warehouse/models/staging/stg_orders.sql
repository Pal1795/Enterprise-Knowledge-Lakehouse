select
    order_id,
    customer_id,
    channel,
    status,
    ordered_at::date as order_date,
    delivered_at::date as delivered_date,
    total_amount
from {{ source('silver', 'orders') }}
