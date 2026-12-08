# Metric definitions

All money is in GBP (£). All metrics are computed from the analytics views. "Today" is the last data date, 2011-12-09.

## Revenue
Product revenue = SUM(revenue) FROM sales. A line's revenue is quantity × unit_price.
Revenue excludes postage, bank and marketplace fees, manual adjustments, discounts and zero-price lines (they live in service_lines).
Cancellations are NOT subtracted from revenue; they are reported separately.

## Net revenue
Net revenue = revenue − cancelled value of the same period. Use SUM(net_revenue) FROM daily_kpis for daily totals.

## Orders
Orders = COUNT(DISTINCT invoice_no) FROM sales. One invoice is one order.

## Average order value (AOV)
AOV = SUM(revenue) / COUNT(DISTINCT invoice_no), over the same rows. Do not average the per-day AOV values of daily_kpis.

## Units
Units = SUM(quantity) FROM sales.

## Active customers
Active customers = COUNT(DISTINCT customer_id) FROM sales WHERE customer_id IS NOT NULL. About 22% of lines are guest checkouts without a customer id; they count as revenue but not as customers.

## New customers
A customer is new in the period that contains their first_invoice_date (customers view).

## Repeat, loyal and VIP customers
Repeat = 2 or more distinct sales invoices. Loyal = 5 or more. VIP = 10 or more. The dashboard "funnel" is active → repeat → loyal → VIP.

## Cancellation rate
Cancellation rate = SUM(cancelled_value) FROM cancellations / SUM(revenue) FROM sales, same period, as a percentage. In 2010 it was about 2.5%.

## Estimated cost, profit and margin
The source data has no costs. est_cost is SIMULATED per product (a fixed cost ratio between 45% and 75% of price, seed 42).
Estimated profit = SUM(est_profit). Estimated margin = SUM(est_profit) / SUM(revenue).
Always call these numbers "estimated". They are good for comparing products and periods, not for accounting.

## Growth
Growth % = (current − previous) / previous × 100. When the previous value is 0 or missing, growth is "n/a" (NULL), never 0% or infinity.

## Market ("branch")
The company has no branches. Geographic performance uses market: United Kingdom, Europe, Rest of World, and country inside it.

## Churn
A customer has churned at a date if they place no sales invoice in the following 90 days. The churn model predicts this probability; levels: healthy below 0.55, amber 0.55 to 0.78, risk 0.78 and above.
