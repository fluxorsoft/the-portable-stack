{#- One row per order event (placed or returned), parsed from the Kafka records. A record the sink wrote twice has
    the same topic, partition and offset and is kept once. ->> reads a JSON field as text; -> keeps it as JSON. -#}
{{ config(
    materialized="incremental",
    incremental_strategy="merge",
    unique_key=["order_id", "event_type"],
    indexes=[{"columns": ["order_id", "event_type"]}, {"columns": ["customer_id", "event_time"]}]
) }}

select order_id, customer_id, event_type, event_time, total_gbp, lines, kafka_timestamp, topic, kafka_partition,
       kafka_offset
from (
    select
        value ->> 'order_id' as order_id,
        value ->> 'customer_id' as customer_id,
        value ->> 'event_type' as event_type,
        (value ->> 'event_time')::timestamptz as event_time,
        (value ->> 'total_gbp')::numeric as total_gbp,
        value -> 'lines' as lines,
        kafka_timestamp,
        topic,
        "partition" as kafka_partition,
        "offset" as kafka_offset,
        row_number() over (partition by topic, "partition", "offset" order by kafka_timestamp) as copy_number
    from {{ source("bronze", "kafka_orders") }}
    {% if is_incremental() %}
    where kafka_timestamp > (select max(kafka_timestamp) - interval '{{ var("late_arrival_days") }} days' from {{ this }})
    {% endif %}
) as records
where copy_number = 1
