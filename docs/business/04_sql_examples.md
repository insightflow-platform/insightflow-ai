# Worked SQL examples

These examples show the house style: explicit date ranges with >= start and < next period, aggregation in SQL, rounding money to 2 decimals.

## Revenue for one quarter
```sql
SELECT round(sum(revenue), 2) AS revenue
FROM sales
WHERE invoice_date >= '2010-04-01' AND invoice_date < '2010-07-01';
```

## Revenue and orders per week (Monday weeks) for a month range
```sql
SELECT date_trunc('week', invoice_date)::date AS week_start,
       round(sum(revenue), 2) AS revenue, count(DISTINCT invoice_no) AS orders
FROM sales
WHERE invoice_date >= '2011-09-01' AND invoice_date < '2011-11-01'
GROUP BY 1 ORDER BY 1;
```

## Month-over-month growth with NULL when the previous month is 0
```sql
WITH m AS (
  SELECT date_trunc('month', invoice_date)::date AS month, sum(revenue) AS revenue
  FROM sales WHERE invoice_date >= '2010-01-01' AND invoice_date < '2011-01-01' GROUP BY 1)
SELECT month, round(revenue, 2) AS revenue,
       round((revenue - lag(revenue) OVER (ORDER BY month)) / nullif(lag(revenue) OVER (ORDER BY month), 0) * 100, 2) AS growth_pct
FROM m ORDER BY month;
```

## Top customers by revenue (customer_id only)
```sql
SELECT customer_id, round(sum(revenue), 2) AS revenue, count(DISTINCT invoice_no) AS orders
FROM sales
WHERE customer_id IS NOT NULL AND invoice_date >= '2010-01-01' AND invoice_date < '2011-01-01'
GROUP BY 1 ORDER BY 2 DESC LIMIT 10;
```

## Estimated margin by product family
```sql
SELECT product_family, round(sum(est_profit) / nullif(sum(revenue), 0) * 100, 2) AS est_margin_pct
FROM sales
WHERE invoice_date >= '2010-01-01' AND invoice_date < '2011-01-01'
GROUP BY 1 ORDER BY 2 DESC;
```

## Cancelled value by country
```sql
SELECT country, round(sum(cancelled_value), 2) AS cancelled_value
FROM cancellations
WHERE invoice_date >= '2010-01-01' AND invoice_date < '2011-01-01'
GROUP BY 1 ORDER BY 2 DESC LIMIT 10;
```

## Daily totals from the fast pre-aggregated view
```sql
SELECT kpi_date, revenue, orders, avg_order_value
FROM daily_kpis
WHERE kpi_date >= '2011-10-01' AND kpi_date < '2011-10-15'
ORDER BY kpi_date;
```

## Customers at churn risk in one country
```sql
SELECT r.customer_id, round(r.churn_probability::numeric, 3) AS churn_probability, r.risk_level
FROM customer_churn_risk r JOIN customers c USING (customer_id)
WHERE c.country = 'France' AND r.risk_level = 'risk'
ORDER BY r.churn_probability DESC LIMIT 10;
```
