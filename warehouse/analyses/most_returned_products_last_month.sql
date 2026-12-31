-- Which products had the most returns last month?
select product_name, category, return_requests, refund_amount
from {{ ref('mart_monthly_product_activity') }}
where is_latest_full_month
order by return_requests desc, product_name
limit 10
