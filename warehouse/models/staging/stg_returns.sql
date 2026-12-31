select
    return_id,
    order_line_id,
    requested_at::date as return_date,
    reason as return_reason,
    opened as was_opened,
    status as return_status,
    refund_amount
from {{ source('silver', 'returns') }}
