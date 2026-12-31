-- Why are customers returning the X200 speaker? The reason codes give part of the answer; tickets give the rest.
select
    returns.return_reason,
    count(*) as return_requests,
    round(count(*) / sum(count(*)) over (), 3) as share_of_returns
from {{ ref('fct_returns') }} as returns
inner join {{ ref('dim_products') }} as products on returns.product_id = products.product_id
where products.product_name = 'X200 Speaker'
group by returns.return_reason
order by return_requests desc
