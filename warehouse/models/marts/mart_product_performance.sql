-- One row per product over the whole period. Cancelled orders are left out.
with sales as (
    select
        product_id,
        count(*) as lines_sold,
        sum(quantity) as units_sold,
        sum(line_amount) as sales_amount
    from {{ ref('fct_order_lines') }}
    where not is_cancelled
    group by product_id
),

returned as (
    select
        product_id,
        count(*) as return_requests,
        sum(refund_amount) as refund_amount,
        mode(return_reason order by return_reason) as top_return_reason
    from {{ ref('fct_returns') }}
    group by product_id
),

tickets as (
    select product_id, count(*) as support_tickets
    from {{ ref('fct_tickets') }}
    group by product_id
)

select
    products.product_id,
    products.product_name,
    products.category,
    coalesce(sales.lines_sold, 0) as lines_sold,
    coalesce(sales.units_sold, 0) as units_sold,
    coalesce(sales.sales_amount, 0) as sales_amount,
    coalesce(returned.return_requests, 0) as return_requests,
    round(coalesce(returned.return_requests, 0) / nullif(sales.lines_sold, 0), 4) as return_rate,
    coalesce(returned.refund_amount, 0) as refund_amount,
    returned.top_return_reason,
    coalesce(tickets.support_tickets, 0) as support_tickets
from {{ ref('dim_products') }} as products
left join sales on products.product_id = sales.product_id
left join returned on products.product_id = returned.product_id
left join tickets on products.product_id = tickets.product_id
