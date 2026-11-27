{#- One row per web event, parsed from the Pub/Sub messages. A redelivered message keeps its message ID and is kept
    once. -#}
{{ config(
    materialized="incremental",
    incremental_strategy="merge",
    unique_key="message_id",
    indexes=[{"columns": ["message_id"]}, {"columns": ["customer_id", "event_time"]}]
) }}

select message_id, customer_id, session_id, event_type, product_category, event_time, publish_time
from (
    select
        message_id,
        data ->> 'customer_id' as customer_id,
        data ->> 'session_id' as session_id,
        data ->> 'event_type' as event_type,
        data ->> 'product_category' as product_category,
        (data ->> 'event_time')::timestamptz as event_time,
        publish_time,
        row_number() over (partition by message_id order by publish_time) as copy_number
    from {{ source("bronze", "events_web") }}
    {% if is_incremental() %}
    where publish_time > (select max(publish_time) - interval '{{ var("late_arrival_days") }} days' from {{ this }})
    {% endif %}
) as messages
where copy_number = 1
