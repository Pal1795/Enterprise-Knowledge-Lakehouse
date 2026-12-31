with returns_policy as (
    select version, effective_from, effective_to
    from {{ ref('stg_policy_versions') }}
    where title = 'Returns and Refunds Policy'
)

select
    orders.order_id,
    customers.person_id,
    orders.order_date,
    orders.delivered_date,
    orders.delivered_date - orders.order_date as days_to_deliver,
    orders.channel,
    orders.status,
    orders.status = 'cancelled' as is_cancelled,
    orders.total_amount,
    returns_policy.version as returns_policy_version
from {{ ref('stg_orders') }} as orders
inner join {{ ref('stg_customers') }} as customers on orders.customer_id = customers.customer_id
left join returns_policy
    on orders.order_date >= returns_policy.effective_from
    and orders.order_date <= coalesce(returns_policy.effective_to, date '9999-12-31')
