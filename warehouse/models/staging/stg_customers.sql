select
    customer_id,
    person_id,
    first_name || ' ' || last_name as customer_name,
    city,
    country,
    created_at
from {{ source('silver', 'customers') }}
