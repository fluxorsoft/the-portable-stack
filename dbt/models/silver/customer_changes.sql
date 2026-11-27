{#- Silver job 1: every change to a customer once. Datastream delivers at least once, so a change can land twice;
    it is kept once by its change ID (the merge key). Each run re-reads the last few days of arrivals, so late rows
    land. PostgreSQL has no QUALIFY, so the row number is worked out in an inner query and filtered outside it. -#}
{{ config(
    materialized="incremental",
    incremental_strategy="merge",
    unique_key="change_id",
    indexes=[{"columns": ["change_id"]}, {"columns": ["customer_id", "changed_at"]}]
) }}

select change_id, customer_id, country, loyalty_tier, email_opt_in, signup_date, changed_at, change_type,
       is_deleted, ingested_at
from (
    select
        datastream_metadata ->> 'uuid' as change_id,
        customer_id,
        country,
        loyalty_tier,
        email_opt_in,
        signup_date,
        -- source_timestamp is milliseconds since 1970: add them to the epoch to get a timestamp
        timestamptz '1970-01-01 00:00:00+00'
            + (datastream_metadata ->> 'source_timestamp')::bigint * interval '1 millisecond' as changed_at,
        datastream_metadata ->> 'change_type' as change_type,
        (datastream_metadata ->> 'is_deleted')::boolean as is_deleted,
        ingested_at,
        row_number() over (partition by datastream_metadata ->> 'uuid' order by ingested_at) as copy_number
    from {{ source("bronze", "cdc_customers") }}
    {% if is_incremental() %}
    where ingested_at > (select max(ingested_at) - interval '{{ var("late_arrival_days") }} days' from {{ this }})
    {% endif %}
) as changes
where copy_number = 1
