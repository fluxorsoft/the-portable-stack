{#- One row per line of a placed order: what was bought, in which category, at what price. jsonb_array_elements
    turns the JSON list of lines into rows. WITH ORDINALITY numbers them from 1, so 1 is taken off to number them
    from 0, as BigQuery's WITH OFFSET does. -#}
{{ config(materialized="table", indexes=[{"columns": ["customer_id", "event_time"]}]) }}

select
    o.order_id,
    o.customer_id,
    o.event_time,
    l.n - 1 as line_number,
    l.line ->> 'sku' as sku,
    l.line ->> 'category' as category,
    (l.line ->> 'quantity')::bigint as quantity,
    (l.line ->> 'unit_price_gbp')::numeric as unit_price_gbp
from {{ ref("orders") }} as o
cross join lateral jsonb_array_elements(o.lines) with ordinality as l(line, n)
where o.event_type = 'placed'
