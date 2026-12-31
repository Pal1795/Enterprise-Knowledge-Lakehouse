-- Only labelled tickets are counted, so shares are of labelled tickets, not of all tickets.
select
    tickets.product_id,
    products.product_name,
    tickets.ticket_topic,
    count(*) as tickets,
    round(count(*) / sum(count(*)) over (partition by tickets.product_id), 3) as share_of_labelled_tickets
from {{ ref('fct_tickets') }} as tickets
inner join {{ ref('dim_products') }} as products on tickets.product_id = products.product_id
where tickets.ticket_topic is not null
group by tickets.product_id, products.product_name, tickets.ticket_topic
