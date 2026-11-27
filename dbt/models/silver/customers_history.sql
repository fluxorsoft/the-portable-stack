{#- Silver jobs 2 and 3: each customer's history as intervals (type 2). Changes are ordered by when they happened in
    Cloud SQL, not by arrival, so a late change still lands in its place; a DELETE ends the record. The state at
    time t is the row with valid_from < t <= valid_to (valid_to null = still current). Rebuilt in full each run (a
    small table); a large one would rebuild a recent window. -#}
{{ config(materialized="table", indexes=[{"columns": ["customer_id", "valid_from"]}]) }}

select
    customer_id,
    country,
    loyalty_tier,
    email_opt_in,
    signup_date,
    is_deleted,
    change_type,
    changed_at as valid_from,
    lead(changed_at) over (partition by customer_id order by changed_at, change_id) as valid_to
from {{ ref("customer_changes") }}
