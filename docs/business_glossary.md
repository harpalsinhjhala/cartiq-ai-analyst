# Business Glossary and FAQ

Definitions used by CartIQ. This file is indexed for retrieval, one section per heading.

## On-time delivery
An order counts as on time when it arrives no more than 5 minutes after the promised time. This 5-minute grace window is in the source data itself. On-time delivery % is on-time orders divided by all orders. An order that arrives 4 minutes late is therefore still on time.

## Delivery status
Delivery status has three values based on the delay. On Time means up to 5 minutes after the promised time. Slightly Delayed means 6 to 15 minutes late. Significantly Delayed means more than 15 minutes late.

## Delay reason
Every late order in the data has the same delay reason, Traffic. On-time orders have no reason. The data therefore cannot explain why some deliveries are later than others.

## GMV
GMV (gross merchandise value) is the total value of orders placed, in rupees. It is the sum of the order totals. Revenue and sales mean GMV in this assistant. Campaign revenue is a different number and is not part of GMV.

## Order value and catalogue price
The order total is recorded on the order and does not equal catalogue price times quantity in this dataset. Sales figures always use the order total.

## Average order value
Average order value (AOV) is GMV divided by the number of orders.

## Gross margin
Gross margin is the profit on an order before operating costs, in rupees. Gross margin % is total gross margin divided by GMV.

## ROAS
ROAS (return on ad spend) is campaign revenue divided by campaign spend, calculated on totals. A ROAS of 2 means every rupee spent brought back two rupees of revenue. The source file contains its own ROAS column, but it does not match revenue divided by spend, so CartIQ does not use it.

## CTR, conversion rate and cost per conversion
CTR is clicks divided by impressions. Conversion rate is conversions divided by clicks. Cost per conversion, also called CAC, is spend divided by conversions.

## New and returning customers
A new customer placed their first ever order in the period. A returning customer placed a second or later order in the period. The same customer can be both in one period. The customer segment named New is a CRM label and is not used for this.

## Repeat customer rate
Repeat customer rate is the share of ordering customers who placed a second or later order in the period.

## Customer segments
Segments are New, Regular, Premium and Inactive. They are CRM labels that come with the customer record, not a calculation. Customers labelled Inactive do place orders.

## Damaged stock
Damaged stock is the number of units recorded as damaged. Damaged stock % is damaged units divided by units received. In this dataset damage is higher than receipts on 39% of the daily rows, so the percentage should only be read on totals.

## Day parts
Late Night is 00:00 to 05:59, Morning is 06:00 to 11:59, Afternoon is 12:00 to 16:59, Evening is 17:00 to 20:59 and Night is 21:00 to 23:59.

## Last month and other relative dates
The data is historical and ends on 4 November 2024. Relative dates are measured from that date. Last month means the last complete month, October 2024, because November 2024 has only four days of data.

## Data coverage
Orders run from 16 March 2023 to 4 November 2024. March 2023 and November 2024 are partial months. The dataset is synthetic: 5,000 orders, 2,500 customers, 268 products and 9 campaigns.
