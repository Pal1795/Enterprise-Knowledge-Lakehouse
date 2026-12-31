{% test unique_combination(model, columns) %}
-- Fails for every combination of these columns that appears more than once.
select {{ columns | join(', ') }}
from {{ model }}
group by {{ columns | join(', ') }}
having count(*) > 1
{% endtest %}
