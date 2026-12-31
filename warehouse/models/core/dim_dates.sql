-- "Last month" means the latest complete month in the data, not the month before today.
with order_range as (
    select min(order_date) as first_date, max(order_date) as last_date
    from {{ ref('stg_orders') }}
),

bounds as (
    select
        date_trunc('month', first_date)::date as first_day,
        last_day(last_date) as final_day,
        case
            when last_date = last_day(last_date) then date_trunc('month', last_date)
            else date_trunc('month', last_date) - interval 1 month
        end::date as latest_full_month
    from order_range
),

days as (
    select unnest(generate_series(first_day, final_day, interval 1 day))::date as date_day, latest_full_month
    from bounds
)

select
    date_day,
    date_trunc('month', date_day)::date as month_start,
    year(date_day) as calendar_year,
    quarter(date_day) as calendar_quarter,
    month(date_day) as calendar_month,
    strftime(date_day, '%B %Y') as month_name,
    date_trunc('month', date_day)::date = latest_full_month as is_latest_full_month
from days
