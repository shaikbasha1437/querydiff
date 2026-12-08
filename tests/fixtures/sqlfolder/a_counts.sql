-- Row counts per table.
-- querydiff: key=name allow=row_count,changed_values max_examples=2
SELECT 'items' AS name, COUNT(*) AS n FROM items;
