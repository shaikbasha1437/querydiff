// Runs docs/querydiff.js under node on sql.js databases and prints the results as JSON
// (used by tests/test_demo.py to check the browser demo against the Python package).
const fs = require('fs');
const path = require('path');
const DOCS = path.join(__dirname, '..', 'docs');
const Q = require(path.join(DOCS, 'querydiff.js'));
const yaml = require(path.join(DOCS, 'vendor', 'js-yaml.min.js'));
const initSqlJs = require(path.join(DOCS, 'vendor', 'sql-wasm.js'));

function render(report) {
  return {
    report,
    text: Q.renderText(report),
    summary_text: Q.renderText(report, false),
    markdown: Q.renderMarkdown(report),
    junit: Q.renderJunit(report),
    html: Q.renderHtml(report),
  };
}

initSqlJs({ locateFile: (f) => path.join(DOCS, 'vendor', f) }).then((SQL) => {
  const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const out = { cases: [], suites: [], yaml: [], values: [], version: Q.VERSION };
  for (const c of job.cases || []) {
    const bdb = new SQL.Database();
    const cdb = new SQL.Database();
    try {
      bdb.exec(c.baseline_script);
      cdb.exec(c.candidate_script);
      const suite = Q.suiteFromObject(c.suite, c.overrides || null);
      const report = Q.runSuite(suite, Q.sqljsExec(bdb), Q.sqljsExec(cdb), c.labels);
      out.cases.push(render(report));
    } catch (e) {
      out.cases.push({ error: 'UNEXPECTED ' + (e.stack || e.message || e) });
    } finally {
      bdb.close();
      cdb.close();
    }
  }
  for (const s of job.suites || []) {
    try {
      const suite = Q.suiteFromObject(s);
      out.suites.push({ ok: suite.queries });
    } catch (e) {
      out.suites.push(e instanceof Q.SuiteError ? { error: e.message } : { error: 'UNEXPECTED ' + e.stack });
    }
  }
  for (const text of job.yaml || []) out.yaml.push(yaml.load(text));
  for (const pair of job.values || []) {
    const d = Q.delta(pair[0], pair[1]);
    out.values.push({ fmt: pair.map((v) => Q.formatValue(v)), delta: d, fmt_delta: Q.formatValue(d) });
  }
  process.stdout.write(JSON.stringify(out));
});
