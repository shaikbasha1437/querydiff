# querydiff

[![PyPI](https://img.shields.io/pypi/v/querydiff)](https://pypi.org/project/querydiff/)
[![CI](https://github.com/shaikbasha1437/querydiff/actions/workflows/ci.yml/badge.svg)](https://github.com/shaikbasha1437/querydiff/actions/workflows/ci.yml)

A SQL query regression tester. Run the same queries against a baseline and a candidate database, for example before and after a migration, a dbt model change or an ETL refactor, and get a report of what changed: row counts, added and removed rows, changed values per key and column, and schema changes. Numbers can be compared with a tolerance, rows can be matched by key, by position or as an order-insensitive multiset, and the run exits non-zero when it finds a regression, so CI can fail on it.

Reports come as a terminal summary, JSON, JUnit XML (for CI test views), Markdown (for pull request comments or job summaries) and a standalone HTML page.

[Try the in-browser demo](https://shaikbasha1437.github.io/querydiff/). It runs SQLite compiled to WebAssembly in the page, so you can edit the sample, paste your own SQL or open your own `.db` files; nothing is uploaded.

## Install

Python 3.9 or newer. SQLite works out of the box (standard library); the only dependency is PyYAML.

```sh
pip install querydiff
```

Optional extras:

```sh
pip install "querydiff[sqlalchemy]"  # any SQLAlchemy URL (add the driver, e.g. psycopg)
pip install "querydiff[duckdb]"      # DuckDB files
```

To install from the repository instead:

```sh
pip install git+https://github.com/shaikbasha1437/querydiff.git
```

From a checkout, `pip install -e ".[test]"` installs everything the project's own tests use.

## Quick start

The package bundles a small, made-up shop database in two versions. Both hold the same raw tables (customers, products, orders, order lines) and differ only in the SQL of their views, the way two builds of a dbt project would. The candidate views carry five planted regressions and two harmless changes (listed [below](#the-bundled-sample)).

```sh
querydiff sample                       # writes querydiff-sample/{baseline.db,candidate.db,suite.yaml}
querydiff run querydiff-sample/suite.yaml
```

This is the real output of that run:

<!-- sample-output:start -->
```text
querydiff 0.1.0  suite: shop-models
baseline:  querydiff-sample/baseline.db
candidate: querydiff-sample/candidate.db

FAIL   model_row_counts     6 rows; 2 changed (row_count)
FAIL   fct_orders           rows 50 -> 48 (-2); 2 removed
FAIL   fct_order_lines      rows 93 -> 94 (+1); 1 added; duplicate keys 0 -> 1
FAIL   revenue_monthly      6 rows; 5 changed (orders, revenue)
PASS   revenue_by_category  4 rows; 1 cell within tolerance (max delta 2.273737e-13)
FAIL   dim_customers        12 rows; 2 changed (region)
FAIL   dim_products         8 rows; columns removed: category; columns added: category_name
PASS   rpt_product_catalog  8 rows

model_row_counts (key model)
  changed rows (2)
    - model='fct_orders': row_count 50 -> 48 (-2)
    - model='fct_order_lines': row_count 93 -> 94 (+1)

fct_orders (key order_id)
  removed rows (2), columns: order_id, order_date, status, customer_id, region, line_count, order_total
    - order_id=1017: (1017, '2026-02-04', 'completed', 99, NULL, 1, 22.5)
    - order_id=1038: (1038, '2026-05-04', 'completed', 98, NULL, 1, 158)

fct_order_lines (key order_id, line_no)
  added rows (1), columns: order_id, line_no, product_id, quantity, discount, line_total
    - order_id=1030, line_no=1: (1030, 1, 1, 1, 0, 12.5)

revenue_monthly (key month)
  changed rows (5)
    - month='2026-01': orders 8 -> 9 (+1); revenue 1046.51 -> 1226.31 (+179.8)
    - month='2026-02': orders 7 -> 8 (+1); revenue 555.39 -> 630.36 (+74.97)
    - month='2026-03': orders 7 -> 8 (+1); revenue 990.58 -> 1105.47 (+114.89)
    - month='2026-04': orders 8 -> 9 (+1); revenue 1242.39 -> 1300.96 (+58.57)
    - month='2026-06': orders 5 -> 6 (+1); revenue 822.47 -> 878.47 (+56)

dim_customers (key customer_id)
  changed rows (2)
    - customer_id=4: region NULL -> 'Unknown'
    - customer_id=9: region NULL -> 'Unknown'

dim_products (key product_id)
  columns, baseline:  product_id, name, category, unit_price
  columns, candidate: product_id, name, category_name, unit_price

FAIL: 8 queries, 2 passed, 6 failed, 0 errors
```
<!-- sample-output:end -->

The exit status is 1 because regressions were found. All five planted regressions are flagged, and the two harmless changes pass: `revenue_by_category` differs only by floating-point noise (one cell, a difference of about 2.3e-13, inside its 0.01 tolerance) and `rpt_product_catalog` only by row order. `querydiff sample --run` does both steps at once. `tests/test_readme.py` re-runs the sample and fails if this block is out of date.

Write the other report formats in the same run:

```sh
querydiff run querydiff-sample/suite.yaml --junit querydiff.xml --json querydiff.json \
  --markdown querydiff.md --html querydiff.html
```

## Suite format

A suite is a YAML file:

```yaml
name: orders-migration
baseline: before.db              # a SQLite path (relative to this file) or any URL; --baseline overrides
candidate: after.db              # --candidate overrides
defaults:                        # apply to every query unless the query sets its own
  max_examples: 5
queries:
  - name: orders                 # letters, digits, _ - .
    description: One row per order.
    key: order_id                # or a list: [order_id, line_no]
    tolerance: {total: 0.01}     # absolute; a number applies to every numeric column
    ignore: [updated_at]         # left out of every comparison
    sql: SELECT * FROM orders

  - name: revenue
    key: month
    rel_tolerance: 0.001         # 0.1 % relative tolerance
    file: queries/revenue.sql    # SQL from a file, relative to the suite

  - name: renamed_table
    key: id
    baseline_sql: SELECT * FROM customer
    candidate_sql: SELECT * FROM customers

  - name: expected_change
    key: id
    allow: [schema, added_rows]  # reported, but not counted as a regression
    sql: SELECT * FROM products

  - name: top_ten
    ordered: true                # compare by position; row order is part of the contract
    sql: SELECT name FROM products ORDER BY sales DESC LIMIT 10
```

Or a folder of `.sql` files, one query per file, named after the file. Options go in `-- querydiff:` comment lines at the top of the file:

```sql
-- querydiff: key=order_id,line_no tolerance=amount:0.01 ignore=updated_at
SELECT * FROM fct_order_lines
```

```sh
querydiff run checks/ --baseline before.db --candidate after.db
```

[examples/sql-folder](https://github.com/shaikbasha1437/querydiff/tree/main/examples/sql-folder) runs against the sample databases. A single `.sql` file works as a one-query suite.

Command-line options `--key`, `--ordered`, `--tolerance`, `--rel-tolerance`, `--ignore` and `--max-examples` set defaults for every query; a query's own settings still win.

## How rows are compared

- **By key** (`key:`). Rows are matched on the key columns. A key only in the baseline is a removed row, only in the candidate an added row, and for matched keys every shared column is compared and reported as `column baseline -> candidate (delta)`. Repeated keys are paired in order and the extra rows count as added or removed; the report also counts duplicate keys on each side.
- **As a multiset** (no key, the default). Rows are compared as whole tuples over the shared columns and order does not matter, so a changed `ORDER BY` is not a regression. With a tolerance, leftover rows are paired when every value is within it.
- **By position** (`ordered: true`). Row 1 against row 1 and so on.

Values: NULL equals NULL; integers and floats compare as numbers (`1` equals `1.0`); text, numbers and blobs never equal each other. A value outside the tolerance is a change; one inside it is counted under "within tolerance" with the largest difference seen, so you can see noise without failing on it.

Schema: columns only in the baseline are "removed", only in the candidate "added", and a column whose values change class (number, text, blob) is a type change. A different column order is reported but is not a regression on its own.

A query fails when it has a difference that is not listed in its `allow`: `schema`, `row_count`, `added_rows`, `removed_rows` or `changed_values`. A query that cannot run on one side (a missing table, a syntax error) or lacks a key column is an error.

## Databases

| Target | Example | Needs |
| --- | --- | --- |
| SQLite file | `before.db`, `sqlite:///before.db`, `sqlite:////abs/path.db` | nothing (opened read-only) |
| DuckDB file | `before.duckdb`, `duckdb:///before.duckdb` | `querydiff[duckdb]` (opened read-only) |
| Anything SQLAlchemy supports | `postgresql+psycopg://user@host/db` | `querydiff[sqlalchemy]` plus the driver |

SQLite and DuckDB files are opened read-only and a missing file is an error rather than a new empty database. With SQLAlchemy, each query runs in a transaction that is rolled back afterwards. Passwords in URLs are replaced with `***` in reports and messages; prefer a password from the driver's own environment variables (`PGPASSWORD` and the like) over one in the URL.

Values from drivers are normalised before comparing: decimals become numbers, dates and times ISO 8601 text, UUIDs text.

## Reports and exit codes

| Option | Writes |
| --- | --- |
| `-f text` (default) | summary line per query, then example rows for each failure; `--summary-only` drops the examples |
| `-f json` or `--json PATH` | everything, including counts, schema changes, changed columns with their largest delta, and example rows |
| `-f junit` or `--junit PATH` | one test case per query; failures carry the summary and example rows |
| `-f markdown` or `--markdown PATH` | a table and a section per failed query, ready for `$GITHUB_STEP_SUMMARY` |
| `-f html` or `--html PATH` | one self-contained page, no scripts |

Up to `max_examples` (default 10) example rows are kept for each kind of difference; the counts always cover every row.

| Exit | Meaning |
| --- | --- |
| 0 | no regressions and no query errors |
| 1 | at least one regression or query error (`--fail-on error` counts errors only, `--fail-on never` always exits 0) |
| 2 | the run could not start: bad suite, missing database, bad option |

[examples/github-actions.yml](https://github.com/shaikbasha1437/querydiff/blob/main/examples/github-actions.yml) shows a pull request check that fails on regressions and adds the Markdown report to the job summary.

## Python API

```python
from querydiff import connect, load_suite, run_suite
from querydiff.report import render_markdown

suite = load_suite("checks/suite.yaml")
with connect("before.db") as before, connect("after.db") as after:
    report = run_suite(suite, before, after)

print(report["summary"])          # {'queries': ..., 'passed': ..., 'failed': ..., 'errors': ..., 'status': ...}
print(render_markdown(report))
```

`querydiff.compare_results((columns, rows), (columns, rows), key=[...], tolerance=...)` compares two result sets you already have.

## The bundled sample

`querydiff sample` builds both databases from SQL in [src/querydiff/sample.py](https://github.com/shaikbasha1437/querydiff/blob/main/src/querydiff/sample.py) (the rows come from a fixed generator, so every run is identical). Planted in the candidate views:

1. `fct_orders` joins customers with `INNER JOIN` instead of `LEFT JOIN`, so the two orders whose customer row is missing are dropped.
2. `revenue_monthly` filters `status <> 'pending'` instead of `status = 'completed'`, so cancelled orders count as revenue.
3. `dim_customers` turns a NULL region into `'Unknown'`.
4. `dim_products` renames `category` to `category_name`.
5. `fct_order_lines` is rebuilt from two overlapping ranges (`<= 1030` and `>= 1030`), so the lines of order 1030 appear twice.

Harmless: `revenue_by_category` computes the same sum in a different order, and `rpt_product_catalog` sorts differently. `tests/test_sample.py` checks that exactly these are flagged.

## Limitations

- Comparison happens in memory, so each query's result should fit in memory. Aggregate or sample large tables (`GROUP BY` partitions, `COUNT(*)`, checksums) rather than selecting every row.
- With no key and a tolerance, pairing leftover rows is quadratic in the number of unmatched rows.
- In the browser demo, numbers are JavaScript doubles: integers above 2^53 lose precision there, and integer values of 10^15 or more print in exponent form. The command line keeps Python integers exact.

## Development

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
ruff check src tests scripts && ruff format --check src tests scripts
python -m pytest --cov
python scripts/build_samples.py   # after changing the sample; regenerates docs/data.js
```

`tests/test_demo.py` runs `docs/querydiff.js` under Node.js on the same SQL with sql.js and checks that every report (JSON, text, Markdown, JUnit, HTML) is identical to the Python output. `tests/test_hygiene.py` scans the tree for secrets and other text that should not be published.

## License

MIT. The demo bundles [sql.js](https://github.com/sql-js/sql.js) and [js-yaml](https://github.com/nodeca/js-yaml), both MIT licensed; their licenses are in `docs/vendor/`.
