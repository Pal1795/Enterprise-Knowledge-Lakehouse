-- Joins can drop or repeat rows. Counts and amounts in gold must equal those in silver.
with checks as (
    select
        'orders' as table_name,
        (select (count(*), sum(total_amount)) from {{ source('silver', 'orders') }}) as silver,
        (select (count(*), sum(total_amount)) from {{ ref('fct_orders') }}) as gold
    union all
    select
        'order_lines',
        (select (count(*), sum(line_amount)) from {{ source('silver', 'order_lines') }}),
        (select (count(*), sum(line_amount)) from {{ ref('fct_order_lines') }})
    union all
    select
        'returns',
        (select (count(*), sum(refund_amount)) from {{ source('silver', 'returns') }}),
        (select (count(*), sum(refund_amount)) from {{ ref('fct_returns') }})
    union all
    select
        'tickets',
        (select (count(*), 0.0) from {{ source('silver', 'tickets') }}),
        (select (count(*), 0.0) from {{ ref('fct_tickets') }})
)

select * from checks where silver is distinct from gold
