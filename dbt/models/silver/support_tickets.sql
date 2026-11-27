{#- One row per support ticket from dlt's loads: when it was opened and, once resolved, when. Each load appends the
    ticket's latest version; the versions are folded into one row. A feature as of time t counts a ticket as open
    while opened_at < t and (resolved_at is null or resolved_at >= t). -#}
{{ config(materialized="table", indexes=[{"columns": ["customer_id", "opened_at"]}]) }}

select
    ticket_id,
    any_value(customer_id) as customer_id,
    any_value(ticket_type) as ticket_type,
    min(opened_at) as opened_at,
    max(case when status = 'resolved' then resolved_at end) as resolved_at,
    max(updated_at) as last_updated_at
from {{ source("bronze", "api_support_tickets") }}
group by ticket_id
