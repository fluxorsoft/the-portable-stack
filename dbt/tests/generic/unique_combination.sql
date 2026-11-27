{#- No two rows share these columns' values: a feature table has one row per entity per feature_timestamp.
    (dbt_utils has the same test; this keeps the project free of packages.) -#}
{% test unique_combination(model, columns) %}
select {{ columns | join(", ") }}, count(*) as n
from {{ model }}
group by {{ columns | join(", ") }}
having count(*) > 1
{% endtest %}
