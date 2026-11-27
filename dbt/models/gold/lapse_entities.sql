{#- The entity table the models train from: who, as of when, and the label. One row per active
    customer (an order in the year before) per weekly snapshot whose label window has closed. lapsed = 1 when the
    customer placed no order in the 90 days from the snapshot. The label looks forward from snapshot_date; the
    feature tables only look back, so nothing leaks. -#}
{{ config(
    materialized="incremental",
    incremental_strategy="merge",
    unique_key=["customer_id", "snapshot_date"],
    indexes=[{"columns": ["customer_id", "snapshot_date"]}]
) }}

with snapshots as (
    select feature_timestamp
    from {{ ref("feature_dates") }}
    where feature_timestamp
          <= (select max(event_time) from {{ ref("orders") }}) - interval '{{ var("label_days") }} days'
    {% if is_incremental() %}
      and feature_timestamp::date > (select max(snapshot_date) from {{ this }})
    {% endif %}
)
select
    p.customer_id,
    p.feature_timestamp::date as snapshot_date,
    case when count(*) filter (where o.event_time >= p.feature_timestamp
                               and o.event_time < p.feature_timestamp + interval '{{ var("label_days") }} days') = 0
         then 1 else 0 end as lapsed
from {{ ref("customer_profile_features") }} as p
join snapshots as s using (feature_timestamp)
join {{ ref("orders") }} as o
  on o.customer_id = p.customer_id
 and o.event_type = 'placed'
 and o.event_time >= p.feature_timestamp - interval '{{ var("active_days") }} days'
 and o.event_time < p.feature_timestamp + interval '{{ var("label_days") }} days'
group by p.customer_id, p.feature_timestamp
having count(*) filter (where o.event_time < p.feature_timestamp) > 0
