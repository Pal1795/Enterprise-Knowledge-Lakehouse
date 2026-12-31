select ticket_id, label
from {{ source('enriched', 'ticket_labels') }}
