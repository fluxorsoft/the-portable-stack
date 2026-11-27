{#- The weekly snapshot times: every Monday 00:00 UTC from the first snapshot to the last full week with orders.
    generate_series makes one row per week; date_trunc('week', ...) gives the Monday of a week. -#}
{{ config(materialized="view") }}

select d as feature_timestamp
from generate_series(
    timestamptz '{{ var("first_snapshot") }} 00:00:00+00',
    (select date_trunc('week', max(event_time), 'UTC') from {{ ref("orders") }}),
    interval '1 week') as d
