-- Contact details and message text stay in silver. They are masked before the chatbot can search them.
select
    ticket_id,
    customer_id,
    order_id,
    product_id,
    channel,
    order_available,
    created_at::date as ticket_date
from {{ source('silver', 'tickets') }}
