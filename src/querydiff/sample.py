"""The bundled sample: a small shop database before and after a model refactor.

Both databases hold the same raw tables (customers, products, orders, order_items). They differ
only in the SQL of their views, the way two builds of a dbt project or an ETL job would. The
candidate views carry five planted regressions and two harmless changes:

1. ``fct_orders`` joins customers with INNER JOIN instead of LEFT JOIN, so orders whose customer
   row is missing are dropped.
2. ``revenue_monthly`` filters ``status <> 'pending'`` instead of ``status = 'completed'``, so
   cancelled orders are counted as revenue.
3. ``dim_customers`` turns a NULL region into ``'Unknown'``.
4. ``dim_products`` renames the ``category`` column to ``category_name``.
5. ``fct_order_lines`` is rebuilt from two overlapping ranges (``<= 1030`` and ``>= 1030``), so
   the lines of order 1030 appear twice.

Harmless: ``revenue_by_category`` computes the same sum in a different order (floating-point
noise far below the 0.01 tolerance), and ``rpt_product_catalog`` returns its rows in another order.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

PRODUCTS = [
    (1, "Trail Mug", "kitchen", 12.5),
    (2, "Camp Stove", "outdoor", 64.0),
    (3, "Wool Socks", "apparel", 9.75),
    (4, "Rain Shell", "apparel", 89.9),
    (5, "Head Lamp", "outdoor", 24.99),
    (6, "Water Filter", "outdoor", 39.5),
    (7, "Spice Kit", "kitchen", 18.25),
    (8, "Map Case", "accessories", 14.0),
]

CUSTOMERS = [
    (1, "Alder Outfitters", "North", "2024-02-11"),
    (2, "Birch Supply", "South", "2024-05-03"),
    (3, "Cedar Goods", "East", "2024-08-19"),
    (4, "Dune Traders", None, "2024-11-27"),
    (5, "Fern Market", "West", "2025-01-08"),
    (6, "Glen Co-op", "North", "2025-02-14"),
    (7, "Harbor Gear", "East", "2025-04-02"),
    (8, "Iris Retail", "South", "2025-06-21"),
    (9, "Juniper Store", None, "2025-07-30"),
    (10, "Kestrel Shop", "West", "2025-09-12"),
    (11, "Linden Mart", "North", "2025-10-05"),
    (12, "Maple Corner", "South", "2025-12-01"),
]

ORPHANS = {1017: 99, 1038: 98}
CANCELLED = {1005, 1012, 1023, 1031, 1044}
PENDING = {1049, 1050}
DISCOUNTS = (0.0, 0.0, 0.1, 0.15)


class _Lcg:
    """A tiny deterministic generator so the sample never depends on the random module."""

    def __init__(self, seed: int):
        self.state = seed & 0xFFFFFFFF

    def below(self, n: int) -> int:
        self.state = (self.state * 1103515245 + 12345) & 0x7FFFFFFF
        return (self.state >> 8) % n


def raw_rows() -> dict:
    rng = _Lcg(20260108)
    orders = []
    items = []
    for n in range(50):
        order_id = 1001 + n
        month = 1 + n * 6 // 50
        day = 1 + rng.below(28)
        customer = ORPHANS.get(order_id, 1 + rng.below(len(CUSTOMERS)))
        if order_id in CANCELLED:
            status = "cancelled"
        elif order_id in PENDING:
            status = "pending"
        else:
            status = "completed"
        orders.append((order_id, customer, f"2026-{month:02d}-{day:02d}", status))
        for line in range(1, 2 + rng.below(3)):
            product = 1 + rng.below(len(PRODUCTS))
            quantity = 1 + rng.below(4)
            discount = DISCOUNTS[rng.below(len(DISCOUNTS))]
            items.append((order_id, line, product, quantity, discount))
    return {"customers": CUSTOMERS, "products": PRODUCTS, "orders": orders, "order_items": items}


def _lit(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return repr(value)


def raw_sql() -> str:
    rows = raw_rows()
    out = [
        "CREATE TABLE customers (customer_id INTEGER PRIMARY KEY, name TEXT NOT NULL, region TEXT, signup_date TEXT NOT NULL);",
        "CREATE TABLE products (product_id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, unit_price REAL NOT NULL);",
        "CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, order_date TEXT NOT NULL, status TEXT NOT NULL);",
        "CREATE TABLE order_items (order_id INTEGER NOT NULL, line_no INTEGER NOT NULL, product_id INTEGER NOT NULL, quantity INTEGER NOT NULL, discount REAL NOT NULL, PRIMARY KEY (order_id, line_no));",
    ]
    for table in ("customers", "products", "orders", "order_items"):
        for row in rows[table]:
            out.append(f"INSERT INTO {table} VALUES ({', '.join(_lit(v) for v in row)});")
    return "\n".join(out) + "\n"


_LINE_AMOUNT = "i.quantity * p.unit_price * (1 - i.discount)"


BASELINE_MODELS = f"""
CREATE VIEW fct_orders AS
SELECT o.order_id, o.order_date, o.status, o.customer_id, c.region,
       COUNT(*) AS line_count, ROUND(SUM({_LINE_AMOUNT}), 2) AS order_total
FROM orders o
LEFT JOIN customers c ON c.customer_id = o.customer_id
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
GROUP BY o.order_id, o.order_date, o.status, o.customer_id, c.region;

CREATE VIEW fct_order_lines AS
SELECT i.order_id, i.line_no, i.product_id, i.quantity, i.discount,
       ROUND({_LINE_AMOUNT}, 2) AS line_total
FROM order_items i JOIN products p ON p.product_id = i.product_id;

CREATE VIEW revenue_monthly AS
SELECT substr(o.order_date, 1, 7) AS month, COUNT(DISTINCT o.order_id) AS orders,
       ROUND(SUM({_LINE_AMOUNT}), 2) AS revenue
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.status = 'completed'
GROUP BY substr(o.order_date, 1, 7);

CREATE VIEW revenue_by_category AS
SELECT p.category, SUM(i.quantity) AS units, SUM({_LINE_AMOUNT}) AS revenue
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.status = 'completed'
GROUP BY p.category;

CREATE VIEW dim_customers AS
SELECT c.customer_id, c.name, c.region,
       CAST(substr(c.signup_date, 1, 4) AS INTEGER) AS signup_year,
       COUNT(o.order_id) AS orders
FROM customers c LEFT JOIN orders o ON o.customer_id = c.customer_id
GROUP BY c.customer_id, c.name, c.region, c.signup_date;

CREATE VIEW dim_products AS
SELECT product_id, name, category, unit_price FROM products;

CREATE VIEW rpt_product_catalog AS
SELECT name, category, unit_price FROM products ORDER BY product_id;
"""

CANDIDATE_MODELS = f"""
CREATE VIEW fct_orders AS
SELECT o.order_id, o.order_date, o.status, o.customer_id, c.region,
       COUNT(*) AS line_count, ROUND(SUM({_LINE_AMOUNT}), 2) AS order_total
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
GROUP BY o.order_id, o.order_date, o.status, o.customer_id, c.region;

CREATE VIEW fct_order_lines AS
SELECT i.order_id, i.line_no, i.product_id, i.quantity, i.discount,
       ROUND({_LINE_AMOUNT}, 2) AS line_total
FROM order_items i JOIN products p ON p.product_id = i.product_id
WHERE i.order_id <= 1030
UNION ALL
SELECT i.order_id, i.line_no, i.product_id, i.quantity, i.discount,
       ROUND({_LINE_AMOUNT}, 2) AS line_total
FROM order_items i JOIN products p ON p.product_id = i.product_id
WHERE i.order_id >= 1030;

CREATE VIEW revenue_monthly AS
SELECT substr(o.order_date, 1, 7) AS month, COUNT(DISTINCT o.order_id) AS orders,
       ROUND(SUM({_LINE_AMOUNT}), 2) AS revenue
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.status <> 'pending'
GROUP BY substr(o.order_date, 1, 7);

CREATE VIEW revenue_by_category AS
SELECT p.category, SUM(i.quantity) AS units,
       SUM(i.quantity * p.unit_price) - SUM(i.quantity * p.unit_price * i.discount) AS revenue
FROM orders o
JOIN order_items i ON i.order_id = o.order_id
JOIN products p ON p.product_id = i.product_id
WHERE o.status = 'completed'
GROUP BY p.category;

CREATE VIEW dim_customers AS
SELECT c.customer_id, c.name, COALESCE(c.region, 'Unknown') AS region,
       CAST(substr(c.signup_date, 1, 4) AS INTEGER) AS signup_year,
       COUNT(o.order_id) AS orders
FROM customers c LEFT JOIN orders o ON o.customer_id = c.customer_id
GROUP BY c.customer_id, c.name, c.region, c.signup_date;

CREATE VIEW dim_products AS
SELECT product_id, name, category AS category_name, unit_price FROM products;

CREATE VIEW rpt_product_catalog AS
SELECT name, category, unit_price FROM products ORDER BY name DESC;
"""

SUITE_YAML = """\
# querydiff suite for the bundled sample. Run it with:
#   querydiff run suite.yaml
name: shop-models
baseline: baseline.db
candidate: candidate.db
defaults:
  max_examples: 5
queries:
  - name: model_row_counts
    description: Row count of every model, one row per model.
    key: model
    sql: |
      SELECT 'fct_orders' AS model, COUNT(*) AS row_count FROM fct_orders
      UNION ALL SELECT 'fct_order_lines', COUNT(*) FROM fct_order_lines
      UNION ALL SELECT 'revenue_monthly', COUNT(*) FROM revenue_monthly
      UNION ALL SELECT 'revenue_by_category', COUNT(*) FROM revenue_by_category
      UNION ALL SELECT 'dim_customers', COUNT(*) FROM dim_customers
      UNION ALL SELECT 'dim_products', COUNT(*) FROM dim_products

  - name: fct_orders
    description: One row per order with its customer region and total.
    key: order_id
    sql: SELECT * FROM fct_orders

  - name: fct_order_lines
    description: One row per order line.
    key: [order_id, line_no]
    sql: SELECT * FROM fct_order_lines

  - name: revenue_monthly
    description: Completed-order revenue per month.
    key: month
    tolerance: 0.01
    sql: SELECT * FROM revenue_monthly

  - name: revenue_by_category
    description: Completed-order revenue per product category, unrounded.
    key: category
    tolerance: 0.01
    sql: SELECT * FROM revenue_by_category

  - name: dim_customers
    description: One row per customer.
    key: customer_id
    sql: SELECT * FROM dim_customers

  - name: dim_products
    description: One row per product.
    key: product_id
    sql: SELECT * FROM dim_products

  - name: rpt_product_catalog
    description: The catalog report; row order is not part of the contract.
    sql: SELECT * FROM rpt_product_catalog
"""


def database_sql(side: str) -> str:
    """The full SQL script for one side: raw tables, rows and that side's views."""
    if side not in ("baseline", "candidate"):
        raise ValueError("side must be 'baseline' or 'candidate'")
    models = BASELINE_MODELS if side == "baseline" else CANDIDATE_MODELS
    return raw_sql() + models.lstrip("\n")


def build_database(path: Path, side: str) -> None:
    path = Path(path)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(database_sql(side))
        conn.commit()
    finally:
        conn.close()


def write_sample(folder: Path, force: bool = False) -> list:
    """Write baseline.db, candidate.db and suite.yaml to ``folder``; return the paths."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    targets = [folder / "baseline.db", folder / "candidate.db", folder / "suite.yaml"]
    existing = [p for p in targets if p.exists()]
    if existing and not force:
        names = ", ".join(p.name for p in existing)
        raise FileExistsError(f"{names} already exist in {folder} (use --force to overwrite)")
    build_database(targets[0], "baseline")
    build_database(targets[1], "candidate")
    targets[2].write_text(SUITE_YAML, encoding="utf-8")
    return targets
