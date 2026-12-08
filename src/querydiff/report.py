"""Render a report as text, Markdown, JUnit XML, HTML or JSON.

Every renderer is a pure function of the report dict, so the browser demo (docs/querydiff.js)
produces the same bytes; tests/test_demo.py checks that.
"""

from __future__ import annotations

import json
import re

from .values import format_value

STATUS_LABEL = {"pass": "PASS", "fail": "FAIL", "error": "ERROR"}


def _fmt(value) -> str:
    return format_value(value)


def _signed(value) -> str:
    text = _fmt(value)
    if isinstance(value, (int, float)) and value > 0:
        return "+" + text
    return text


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def mode_label(result: dict) -> str:
    if result.get("mode") == "keyed":
        return "key " + ", ".join(result["key"])
    return result.get("mode", "")


def headline(result: dict) -> str:
    """One line that says what differed (or why the query could not be compared)."""
    if result["status"] == "error":
        err = result["error"]
        where = "both queries" if err["side"] == "both" else f"{err['side']} query"
        return f"{where} failed: {err['message']}"
    parts = []
    rc = result["row_count"]
    if rc["delta"]:
        parts.append(f"rows {rc['baseline']} -> {rc['candidate']} ({_signed(rc['delta'])})")
    else:
        parts.append(_plural(rc["baseline"], "row"))
    schema = result["schema"]
    if schema["removed"]:
        parts.append("columns removed: " + ", ".join(schema["removed"]))
    if schema["added"]:
        parts.append("columns added: " + ", ".join(schema["added"]))
    for change in schema["type_changes"]:
        parts.append(f"type of {change['column']}: {change['baseline']} -> {change['candidate']}")
    if schema["order_changed"]:
        parts.append("column order changed")
    rows = result["rows"]
    if rows["added"]:
        parts.append(f"{rows['added']} added")
    if rows["removed"]:
        parts.append(f"{rows['removed']} removed")
    if rows["changed"]:
        cols = ", ".join(c["column"] for c in result["changed_columns"])
        parts.append(f"{rows['changed']} changed ({cols})")
    dup = result.get("duplicate_keys")
    if dup and dup["candidate"] > dup["baseline"]:
        parts.append(f"duplicate keys {dup['baseline']} -> {dup['candidate']}")
    tol = result["tolerated"]
    if tol["cells"]:
        text = f"{_plural(tol['cells'], 'cell')} within tolerance"
        if tol["max_abs_delta"] is not None:
            text += f" (max delta {_fmt(tol['max_abs_delta'])})"
        parts.append(text)
    if result["allowed"]:
        hits = [k for k in result["differences"] if k in result["allowed"]]
        if hits:
            parts.append("allowed: " + ", ".join(hits))
    return "; ".join(parts)


def _key_text(result: dict, example: dict) -> str:
    if example.get("key") is not None:
        return ", ".join(f"{k}={_fmt(v)}" for k, v in zip(result["key"], example["key"]))
    if example.get("position") is not None:
        return f"row {example['position']}"
    return ""


def _row_text(row) -> str:
    return "(" + ", ".join(_fmt(v) for v in row) + ")"


def detail_lines(result: dict) -> list:
    """Indented example lines for a failed or errored query."""
    if result["status"] == "error":
        return []
    lines = []
    schema = result["schema"]
    cols = result["columns"]
    if schema["removed"] or schema["added"] or schema["type_changes"]:
        lines.append("columns, baseline:  " + ", ".join(cols["baseline"]))
        lines.append("columns, candidate: " + ", ".join(cols["candidate"]))
    examples = result["examples"]
    for label, side, total in (
        ("removed", "baseline", result["rows"]["removed"]),
        ("added", "candidate", result["rows"]["added"]),
    ):
        items = examples[label]
        if not total:
            continue
        lines.append(f"{label} rows ({total}), columns: " + ", ".join(cols[side]))
        for ex in items:
            key = _key_text(result, ex)
            prefix = f"{key}: " if key else ""
            lines.append(f"  - {prefix}{_row_text(ex['row'])}")
        if total > len(items):
            lines.append(f"  ... and {total - len(items)} more")
    total = result["rows"]["changed"]
    if total:
        lines.append(f"changed rows ({total})")
        for ex in examples["changed"]:
            changes = []
            for ch in ex["changes"]:
                text = f"{ch['column']} {_fmt(ch['baseline'])} -> {_fmt(ch['candidate'])}"
                if ch["delta"] is not None:
                    text += f" ({_signed(ch['delta'])})"
                changes.append(text)
            lines.append(f"  - {_key_text(result, ex)}: " + "; ".join(changes))
        if total > len(examples["changed"]):
            lines.append(f"  ... and {total - len(examples['changed'])} more")
    return lines


def summary_line(report: dict) -> str:
    s = report["summary"]
    return (
        f"{STATUS_LABEL[s['status']]}: {s['queries']} {'query' if s['queries'] == 1 else 'queries'}, "
        f"{s['passed']} passed, {s['failed']} failed, {_plural(s['errors'], 'error')}"
    )


def render_text(report: dict, details: bool = True) -> str:
    out = [
        f"querydiff {report['version']}  suite: {report['suite']}",
        f"baseline:  {report['baseline']}",
        f"candidate: {report['candidate']}",
        "",
    ]
    width = max([len(r["name"]) for r in report["queries"]] + [5])
    for r in report["queries"]:
        out.append(f"{STATUS_LABEL[r['status']]:<6} {r['name']:<{width}}  {headline(r)}")
    if details:
        for r in report["queries"]:
            if r["status"] == "pass":
                continue
            lines = detail_lines(r)
            if not lines:
                continue
            mode = mode_label(r)
            out.append("")
            out.append(f"{r['name']} ({mode})")
            out.extend("  " + line for line in lines)
    out.append("")
    out.append(summary_line(report))
    return "\n".join(out) + "\n"


def _md_cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _md_code(text: str) -> str:
    return "`" + text.replace("`", "'") + "`"


def render_markdown(report: dict) -> str:
    s = report["summary"]
    out = [
        f"# querydiff report: {report['suite']}",
        "",
        f"**{STATUS_LABEL[s['status']]}**: {summary_line(report).split(': ', 1)[1]}",
        "",
        f"- Baseline: {_md_code(report['baseline'])}",
        f"- Candidate: {_md_code(report['candidate'])}",
        f"- querydiff {report['version']}",
        "",
        "| Status | Query | Compared by | Result |",
        "| --- | --- | --- | --- |",
    ]
    for r in report["queries"]:
        out.append(
            f"| {STATUS_LABEL[r['status']]} | {_md_cell(r['name'])} | "
            f"{_md_cell(mode_label(r) if r['status'] != 'error' else '')} | {_md_cell(headline(r))} |"
        )
    for r in report["queries"]:
        if r["status"] == "pass":
            continue
        out.append("")
        out.append(f"## {STATUS_LABEL[r['status']]}: {r['name']}")
        out.append("")
        if r.get("description"):
            out.append(r["description"])
            out.append("")
        out.append(headline(r))
        lines = detail_lines(r)
        if lines:
            out.append("")
            out.append("```text")
            out.extend(lines)
            out.append("```")
    return "\n".join(out) + "\n"


_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def xml_escape(text: str) -> str:
    text = _XML_BAD.sub("", text)
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def render_junit(report: dict) -> str:
    s = report["summary"]
    suite = xml_escape(report["suite"])
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<testsuites name="querydiff" tests="{s["queries"]}" failures="{s["failed"]}" '
        f'errors="{s["errors"]}">',
        f'  <testsuite name="{suite}" tests="{s["queries"]}" failures="{s["failed"]}" '
        f'errors="{s["errors"]}" skipped="0">',
    ]
    for r in report["queries"]:
        name = xml_escape(r["name"])
        head = f'    <testcase classname="querydiff.{suite}" name="{name}"'
        if r["status"] == "pass":
            out.append(head + " />")
            continue
        out.append(head + ">")
        message = xml_escape(headline(r))
        if r["status"] == "error":
            out.append(f'      <error type="query_error" message="{message}" />')
        else:
            body = "\n".join([headline(r)] + detail_lines(r))
            out.append(
                f'      <failure type="regression" message="{message}">{xml_escape(body)}</failure>'
            )
        out.append("    </testcase>")
    out.append("  </testsuite>")
    out.append("</testsuites>")
    return "\n".join(out) + "\n"


def html_escape(text: str) -> str:
    return xml_escape(text).replace("'", "&#39;")


_CSS = """
body{font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1d2430}
main{max-width:1080px;margin:0 auto;padding:24px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px}
.meta{color:#5b6472;margin:0 0 16px}.meta code{background:#e9ecf1;padding:1px 5px;border-radius:4px}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}
.card{background:#fff;border:1px solid #dde2ea;border-radius:8px;padding:10px 16px;min-width:110px}
.card b{display:block;font-size:22px}
table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #dde2ea}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #eef1f5;vertical-align:top}
th{background:#f0f3f7;font-weight:600}
.s{font-weight:700;border-radius:4px;padding:1px 7px;font-size:12px;color:#fff}
.pass{background:#2f8a4c}.fail{background:#c2412d}.error{background:#8a5a00}
pre{background:#fff;border:1px solid #dde2ea;border-radius:6px;padding:12px;overflow:auto;font-size:13px}
""".strip()


def render_html(report: dict) -> str:
    s = report["summary"]
    status = s["status"]
    out = [
        "<!doctype html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>querydiff report: {html_escape(report['suite'])}</title>",
        f"<style>{_CSS}</style>",
        "</head>",
        "<body><main>",
        f"<h1>querydiff report: {html_escape(report['suite'])} "
        f'<span class="s {status}">{STATUS_LABEL[status]}</span></h1>',
        f'<p class="meta">Baseline <code>{html_escape(report["baseline"])}</code> &middot; '
        f"candidate <code>{html_escape(report['candidate'])}</code> &middot; "
        f"querydiff {html_escape(report['version'])}</p>",
        '<div class="cards">',
    ]
    for label, value in (
        ("queries", s["queries"]),
        ("passed", s["passed"]),
        ("failed", s["failed"]),
        ("errors", s["errors"]),
    ):
        out.append(f'<div class="card"><b>{value}</b>{label}</div>')
    out.append("</div>")
    out.append(
        "<table><thead><tr><th>Status</th><th>Query</th><th>Compared by</th><th>Result</th></tr></thead><tbody>"
    )
    for r in report["queries"]:
        st = r["status"]
        mode = mode_label(r) if st != "error" else ""
        out.append(
            f'<tr><td><span class="s {st}">{STATUS_LABEL[st]}</span></td>'
            f"<td>{html_escape(r['name'])}</td><td>{html_escape(mode)}</td>"
            f"<td>{html_escape(headline(r))}</td></tr>"
        )
    out.append("</tbody></table>")
    for r in report["queries"]:
        if r["status"] == "pass":
            continue
        out.append(f"<h2>{STATUS_LABEL[r['status']]}: {html_escape(r['name'])}</h2>")
        if r.get("description"):
            out.append(f"<p>{html_escape(r['description'])}</p>")
        body = "\n".join([headline(r)] + detail_lines(r))
        out.append(f"<pre>{html_escape(body)}</pre>")
    out.append("</main></body>")
    out.append("</html>")
    return "\n".join(out) + "\n"


def render_json(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


RENDERERS = {
    "text": render_text,
    "json": render_json,
    "junit": render_junit,
    "markdown": render_markdown,
    "html": render_html,
}
