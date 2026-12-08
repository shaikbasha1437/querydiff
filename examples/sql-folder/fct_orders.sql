-- One row per order. Run with:
--   querydiff run examples/sql-folder -b querydiff-sample/baseline.db -c querydiff-sample/candidate.db
-- querydiff: key=order_id
SELECT order_id, status, region, order_total FROM fct_orders
