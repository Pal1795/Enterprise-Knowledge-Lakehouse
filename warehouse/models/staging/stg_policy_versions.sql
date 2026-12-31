select distinct
    policy_id,
    title,
    version,
    effective_from,
    effective_to
from {{ source('silver', 'policy_pages') }}
