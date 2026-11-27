{#- Feature table: buying behaviour before each weekly snapshot. Only orders before feature_timestamp count, so a
    training row never sees the future. One row per customer in customer_profile_features per snapshot.
    In PostgreSQL, one whole number divided by another drops the fraction (3 / 4 = 0), so the count is made a
    numeric first. nullif(x, 0) turns a zero into null, so a division by zero gives null, like safe_divide. -#}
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
),
orders as (
    select
        c.customer_id,
        c.feature_timestamp,
        count(*) filter (where o.event_type = 'placed' and o.event_time >= c.feature_timestamp - interval '30 days')
            as orders_30d,
        count(*) filter (where o.event_type = 'placed' and o.event_time >= c.feature_timestamp - interval '90 days')
            as orders_90d,
        count(*) filter (where o.event_type = 'placed') as orders_lifetime,
        sum(case when o.event_type = 'placed' and o.event_time >= c.feature_timestamp - interval '90 days'
                 then o.total_gbp else 0 end) as spend_90d_gbp,
        max(case when o.event_type = 'placed' then o.event_time end) as last_order_at,
        count(*) filter (where o.event_type = 'placed' and o.event_time >= c.feature_timestamp - interval '180 days')
            as orders_180d,
        count(*) filter (where o.event_type = 'returned' and o.event_time >= c.feature_timestamp - interval '180 days')
            as returns_180d
    from customers as c
    left join {{ ref("orders") }} as o
      on o.customer_id = c.customer_id and o.event_time < c.feature_timestamp
    group by c.customer_id, c.feature_timestamp
),
categories as (
    select c.customer_id, c.feature_timestamp, count(distinct l.category) as distinct_categories_90d
    from customers as c
    join {{ ref("order_lines") }} as l
      on l.customer_id = c.customer_id
     and l.event_time < c.feature_timestamp
     and l.event_time >= c.feature_timestamp - interval '90 days'
    group by c.customer_id, c.feature_timestamp
)
select
    o.customer_id,
    o.feature_timestamp,
    o.orders_30d,
    o.orders_90d,
    o.orders_lifetime,
    round(o.spend_90d_gbp, 2) as spend_90d_gbp,
    round(o.spend_90d_gbp / nullif(o.orders_90d, 0), 2) as avg_order_value_90d_gbp,
    o.feature_timestamp::date - o.last_order_at::date as days_since_last_order,
    round(o.returns_180d::numeric / nullif(o.orders_180d, 0), 3)::double precision as return_rate_180d,
    coalesce(c.distinct_categories_90d, 0) as distinct_categories_90d
from orders as o
left join categories as c using (customer_id, feature_timestamp)
