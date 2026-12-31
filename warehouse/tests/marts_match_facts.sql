-- Both marts must add up to the facts they summarize.
with facts as (
    select
        (select sum(line_amount) from {{ ref('fct_order_lines') }} where not is_cancelled) as sales_amount,
        (select count(*) from {{ ref('fct_returns') }}) as return_requests,
        (select sum(refund_amount) from {{ ref('fct_returns') }}) as refund_amount
),

marts as (
    select 'product' as mart, sum(sales_amount) as sales_amount, sum(return_requests) as return_requests,
        sum(refund_amount) as refund_amount
    from {{ ref('mart_product_performance') }}
    union all
    select 'monthly', sum(sales_amount), sum(return_requests), sum(refund_amount)
    from {{ ref('mart_monthly_product_activity') }}
)

select marts.*
from marts
cross join facts
where (marts.sales_amount, marts.return_requests, marts.refund_amount)
    is distinct from (facts.sales_amount, facts.return_requests, facts.refund_amount)
