select
    tickets.ticket_id,
    customers.person_id,
    tickets.product_id,
    case when tickets.order_available then tickets.order_id end as order_id,
    tickets.ticket_date,
    tickets.channel,
    labels.label as ticket_topic
from {{ ref('stg_tickets') }} as tickets
inner join {{ ref('stg_customers') }} as customers on tickets.customer_id = customers.customer_id
left join {{ ref('stg_ticket_labels') }} as labels on tickets.ticket_id = labels.ticket_id
