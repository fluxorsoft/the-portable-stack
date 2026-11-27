{#- Feature table: how the customer used the website in the weeks before each snapshot. Only events before
    feature_timestamp count, looking back at most 90 days. count(*) filter (where ...) counts the rows that pass the
    test, like BigQuery's countif. -#}
{{ config(
    materialized="incremental",
    incremental_strategy="merge",
    unique_key=["customer_id", "feature_timestamp"],
    indexes=[{"columns": ["customer_id", "feature_timestamp"]}]
) }}

with customers as (
    select customer_id, feature_timestamp from {{ ref("customer_profile_features") }}
    {% if is_incremental() %}
    where feature_timestamp > (select max(feature_timestamp) from {{ this }})
    {% endif %}
)
select
    c.customer_id,
    c.feature_timestamp,
    count(distinct case when e.event_time >= c.feature_timestamp - interval '7 days' then e.session_id end) as sessions_7d,
    count(distinct case when e.event_time >= c.feature_timestamp - interval '30 days' then e.session_id end) as sessions_30d,
    count(distinct case when e.event_time >= c.feature_timestamp - interval '30 days' then e.event_time::date end)
        as active_days_30d,
    count(*) filter (where e.event_type = 'product_view' and e.event_time >= c.feature_timestamp - interval '30 days')
        as product_views_30d,
    count(*) filter (where e.event_type = 'add_to_cart' and e.event_time >= c.feature_timestamp - interval '30 days')
        as add_to_cart_30d,
    count(*) filter (where e.event_type = 'search' and e.event_time >= c.feature_timestamp - interval '30 days')
        as searches_30d,
    c.feature_timestamp::date - max(e.event_time)::date as days_since_last_visit
from customers as c
left join {{ ref("web_events") }} as e
  on e.customer_id = c.customer_id
 and e.event_time < c.feature_timestamp
 and e.event_time >= c.feature_timestamp - interval '90 days'
group by c.customer_id, c.feature_timestamp
