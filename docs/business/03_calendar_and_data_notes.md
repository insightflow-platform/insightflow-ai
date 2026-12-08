# Calendar, seasonality and data notes

## Coverage
Invoices run from 2009-12-01 07:45 to 2011-12-09 12:50 (UK time). December 2011 has only 9 days and the last day is partial, so December 2011 must never be compared with a full month without saying so. The most recent complete month is November 2011.

## Trading calendar
- The shop does not trade on Saturdays (a handful of exceptions).
- Christmas closures: 2009-12-24 to 2010-01-03 and 2010-12-24 to 2011-01-03. Zero sales on those days are closures, not anomalies.
- Easter closures: 2010-04-02 to 2010-04-05 and 2011-04-22 to 2011-04-25.
- UK bank holidays are in calendar_events (event_type 'uk_bank_holiday').

## Seasonality
Revenue rises from September and peaks in November, because many customers are wholesalers buying stock for Christmas. November 2011 was the best month in the data (about £1.45 million of product revenue). February and April are the weakest full months (Easter closure falls in April); December looks low because of the Christmas closure.
Day of week matters: Thursday is usually the strongest day, Sunday the weakest trading day.

## Data cleaning applied
- 34,335 exact duplicate rows removed.
- 6,014 zero-price lines removed (free samples, corrections).
- Postage, fees, manual adjustments and discounts moved to service_lines, so they never inflate product revenue.
- Product names unified per stock code (60,401 lines had a variant spelling).
- Guest checkouts kept (no customer_id): 22% of lines.

## Known large events
- 2011-12-09: one order of 80,995 units of PAPER CRAFT , LITTLE BIRDIE (£168,469.60), cancelled the same day. It makes this product the top 2011 product by revenue and also by cancelled value.
- 2011-01-18: customer 12346 ordered 74,215 units of MEDIUM CERAMIC TOP STORAGE JAR and cancelled them the same day.
Both explain sudden spikes in revenue and cancellations.

## Personal data
Names, e-mails and phone numbers are kept in a protected table that the analyst cannot read. Analysis uses customer_id only.
