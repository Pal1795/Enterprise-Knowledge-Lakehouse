select
    product_id,
    snapshot_month,
    product_name,
    brand,
    category,
    list_price,
    launch_date
from {{ source('silver', 'product_snapshots') }}
