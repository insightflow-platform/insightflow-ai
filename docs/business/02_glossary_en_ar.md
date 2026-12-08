# Business glossary (English / Arabic)

| English | Arabic | Meaning in this database |
|---|---|---|
| Revenue, sales, turnover | الإيرادات، المبيعات | SUM(revenue) FROM sales |
| Net revenue | صافي الإيرادات | revenue minus cancelled value |
| Order, invoice | طلب، فاتورة | one invoice_no in sales |
| Average order value (AOV), basket size | متوسط قيمة الطلب، متوسط السلة | revenue / orders |
| Units, quantity sold | الوحدات، الكمية المباعة | SUM(quantity) |
| Customer, client | عميل، زبون | customer_id (no names are stored) |
| New customer | عميل جديد | first invoice in the period |
| Repeat customer | عميل متكرر | 2+ invoices |
| Churn, at-risk customer | فقدان العملاء، عميل معرض للخطر | no purchase in the next 90 days |
| Cancellation, return, refund | إلغاء، مرتجع، استرداد | cancellations view (C-invoices) |
| Cancellation rate | معدل الإلغاء | cancelled value / revenue |
| Profit, margin | الربح، هامش الربح | ESTIMATED from simulated cost |
| Cost | التكلفة | est_cost, simulated |
| Product, item, SKU | منتج، صنف | stock_code + description |
| Product family, category | فئة المنتج، عائلة المنتج | product_family |
| Market, region, branch | السوق، المنطقة، الفرع | market: United Kingdom / Europe / Rest of World |
| Country | الدولة | country |
| Last month | الشهر الماضي | November 2011 |
| This year | هذا العام | 2011 up to 2011-12-09 |
| Last year | العام الماضي | 2010 |
| Last week | الأسبوع الماضي | Monday 2011-11-28 to Sunday 2011-12-04 (last complete week) |
| Quarter | ربع سنة | Q1 Jan-Mar, Q2 Apr-Jun, Q3 Jul-Sep, Q4 Oct-Dec |
| Forecast | توقع، تنبؤ | forecast tool (XGBoost) |
| Anomaly, spike, drop | شذوذ، ارتفاع مفاجئ، انخفاض مفاجئ | anomalies tool |

Product families: Kitchen & Dining, Home Decor, Bags & Storage, Candles & Lighting, Stationery & Cards, Garden & Outdoor, Christmas & Seasonal, Toys & Party, Jewellery & Accessories, Other.
