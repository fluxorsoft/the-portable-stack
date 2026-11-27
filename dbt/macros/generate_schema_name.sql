{#- Use each folder's schema name as it is (silver, gold), not prefixed with the target's default schema as dbt
    does out of the box (public_silver). -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name if custom_schema_name else target.schema }}
{%- endmacro %}
