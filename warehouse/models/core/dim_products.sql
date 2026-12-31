-- One row per product, from its most recent valid monthly snapshot.
select
    product_id,
    product_name,
    brand,
    category,
    list_price as current_list_price,
    launch_date
from {{ ref('stg_product_snapshots') }}
qualify row_number() over (partition by product_id order by snapshot_month desc) = 1
