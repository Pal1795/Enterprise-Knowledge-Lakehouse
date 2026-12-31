-- One row per product and month with any activity. Sales count in the month of the order, and returns in
-- the month they were requested, so dividing one by the other does not give a return rate.
with sales as (
    select
        product_id,
        date_trunc('month', order_date)::date as month_start,
        count(*) as lines_sold,
        sum(quantity) as units_sold,
        sum(line_amount) as sales_amount
    from {{ ref('fct_order_lines') }}
    where not is_cancelled
    group by all
),

returned as (
    select
        product_id,
        date_trunc('month', return_date)::date as month_start,
        count(*) as return_requests,
        sum(refund_amount) as refund_amount
    from {{ ref('fct_returns') }}
    group by all
),

latest as (
    select distinct month_start from {{ ref('dim_dates') }} where is_latest_full_month
)

select
    month_start,
    product_id,
    products.product_name,
    products.category,
    coalesce(sales.lines_sold, 0) as lines_sold,
    coalesce(sales.units_sold, 0) as units_sold,
    coalesce(sales.sales_amount, 0) as sales_amount,
    coalesce(returned.return_requests, 0) as return_requests,
    coalesce(returned.refund_amount, 0) as refund_amount,
    month_start in (select latest.month_start from latest) as is_latest_full_month
from sales
full outer join returned using (product_id, month_start)
inner join {{ ref('dim_products') }} as products using (product_id)
