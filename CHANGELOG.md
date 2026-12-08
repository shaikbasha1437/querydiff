# Changelog

## 0.1.0 (2026-12-08)

First release.

- `querydiff run` compares a suite of SQL queries between a baseline and a candidate database: row counts, added and removed rows, changed values per key column, schema and type changes.
- Rows matched by key (including composite keys and duplicate keys), as an order-insensitive multiset, or by position.
- Absolute and relative numeric tolerance, per column or for all columns; ignored columns; `allow` for expected differences.
- Suites as YAML, a folder of `.sql` files with `-- querydiff:` directives, or a single `.sql` file; per-side SQL for renamed tables.
- SQLite with the standard library (read-only), DuckDB and any SQLAlchemy URL as optional extras.
- Text, JSON, JUnit XML, Markdown and HTML reports; exit code 1 on regressions, 2 on setup errors.
- `querydiff sample` writes two small SQLite databases with five planted regressions and a suite for them.
- In-browser demo (sql.js) with parity tests against the Python output.
