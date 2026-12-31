-- One row per person. The oldest record has the name as first given; the newest has the latest city.
select
    person_id,
    arg_min(customer_name, (created_at, customer_id)) as customer_name,
    arg_max(city, (created_at, customer_id)) as city,
    arg_max(country, (created_at, customer_id)) as country,
    min(created_at)::date as customer_since,
    count(*) as customer_records
from {{ ref('stg_customers') }}
group by person_id
