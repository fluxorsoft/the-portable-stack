{#- Feature table: the customer's support contacts before each snapshot. A ticket counts as open at the snapshot if it
    was opened before it and not resolved by then; a resolution time only counts once it happened.
    The complaint types come from the complaints var, each put in single quotes: in PostgreSQL, single quotes make
    a string and double quotes name a column. -#}
{{ config(
    materialized="incremental",
    incremental_strategy="merge",
    unique_key=["customer_id", "feature_timestamp"],
    indexes=[{"columns": ["customer_id", "feature_timestamp"]}]
) }}

{%- set complaints = "'" ~ var("complaints") | join("', '") ~ "'" %}

with customers as (
    select customer_id, feature_timestamp from {{ ref("customer_profile_features") }}
    {% if is_incremental() %}
    where feature_timestamp > (select max(feature_timestamp) from {{ this }})
    {% endif %}
)
select
    c.customer_id,
    c.feature_timestamp,
    count(*) filter (where t.opened_at >= c.feature_timestamp - interval '90 days') as tickets_90d,
    count(*) filter (where t.opened_at >= c.feature_timestamp - interval '90 days'
                     and t.ticket_type in ({{ complaints }})) as complaints_90d,
    count(*) filter (where t.ticket_id is not null
                     and (t.resolved_at is null or t.resolved_at >= c.feature_timestamp)) as open_tickets,
    -- whole minutes from opened to resolved, then in hours (BigQuery: timestamp_diff(..., minute) / 60)
    round(avg(case when t.resolved_at < c.feature_timestamp
                    and t.resolved_at >= c.feature_timestamp - interval '90 days'
                   then floor(extract(epoch from t.resolved_at - t.opened_at) / 60) / 60 end), 1)::double precision
        as avg_resolution_hours_90d,
    c.feature_timestamp::date - max(t.opened_at)::date as days_since_last_ticket
from customers as c
left join {{ ref("support_tickets") }} as t
  on t.customer_id = c.customer_id and t.opened_at < c.feature_timestamp
group by c.customer_id, c.feature_timestamp
