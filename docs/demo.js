/* Wires the page to querydiff.js and sql.js. Everything stays in the browser. */
(function () {
  'use strict';
  var Q = window.Querydiff;
  var DATA = window.QUERYDIFF_DATA;
  var $ = function (id) { return document.getElementById(id); };
  var SQL = null;
  var files = { baseline: null, candidate: null };
  var lastReport = null;

  $('version').textContent = DATA.version;

  function setStatus(text, isError) {
    var el = $('status');
    el.textContent = text;
    el.className = 'status' + (isError ? ' error' : '');
  }

  function loadSample() {
    clearFile('baseline');
    clearFile('candidate');
    $('sql-baseline').value = DATA.raw + DATA.baselineModels;
    $('sql-candidate').value = DATA.raw + DATA.candidateModels;
    $('suite').value = DATA.suite;
  }

  function clearFile(side) {
    files[side] = null;
    $('note-' + side).hidden = true;
    $('sql-' + side).disabled = false;
    $('file-' + side).value = '';
  }

  ['baseline', 'candidate'].forEach(function (side) {
    $('file-' + side).addEventListener('change', function (ev) {
      var file = ev.target.files && ev.target.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        files[side] = { name: file.name, bytes: new Uint8Array(reader.result) };
        var note = $('note-' + side);
        note.hidden = false;
        note.textContent = 'Using ' + file.name + ' (' + file.size.toLocaleString() + ' bytes). ';
        var undo = document.createElement('button');
        undo.type = 'button';
        undo.className = 'ghost small';
        undo.textContent = 'Use the SQL script instead';
        undo.addEventListener('click', function () { clearFile(side); });
        note.appendChild(undo);
        $('sql-' + side).disabled = true;
      };
      reader.readAsArrayBuffer(file);
    });
  });

  function openDb(side) {
    if (files[side]) return { db: new SQL.Database(files[side].bytes), label: files[side].name };
    var db = new SQL.Database();
    try {
      db.exec($('sql-' + side).value);
    } catch (e) {
      db.close();
      throw new Error(side + ' script failed: ' + e.message);
    }
    return { db: db, label: side + ' (SQL script)' };
  }

  function ensureSql() {
    if (SQL) return Promise.resolve(SQL);
    return window.initSqlJs({ locateFile: function (f) { return 'vendor/' + f; } }).then(function (s) { SQL = s; return s; });
  }

  function run() {
    var button = $('run');
    button.disabled = true;
    setStatus('Loading SQLite…');
    ensureSql().then(function () {
      var data;
      try { data = window.jsyaml.load($('suite').value); }
      catch (e) { throw new Error('The suite is not valid YAML: ' + e.message); }
      var suite = Q.suiteFromObject(data);
      var b = openDb('baseline');
      var c;
      try { c = openDb('candidate'); } catch (e) { b.db.close(); throw e; }
      try {
        var t0 = performance.now();
        var report = Q.runSuite(suite, Q.sqljsExec(b.db), Q.sqljsExec(c.db), { baseline: b.label, candidate: c.label });
        var ms = Math.round(performance.now() - t0);
        show(report);
        setStatus('Compared ' + report.summary.queries + ' queries in ' + ms + ' ms.');
      } finally {
        b.db.close();
        c.db.close();
      }
    }).catch(function (e) {
      setStatus(e && e.message ? e.message : String(e), true);
    }).then(function () { button.disabled = false; });
  }

  function card(value, label) {
    var div = document.createElement('div');
    div.className = 'card';
    var b = document.createElement('b');
    b.textContent = value;
    var s = document.createElement('span');
    s.textContent = label;
    div.appendChild(b);
    div.appendChild(s);
    return div;
  }

  var LABEL = { pass: 'PASS', fail: 'FAIL', error: 'ERROR' };

  function show(report) {
    lastReport = report;
    $('results').hidden = false;
    var s = report.summary;
    var overall = $('overall');
    overall.textContent = LABEL[s.status];
    overall.className = 'badge ' + s.status;
    var summary = $('summary');
    summary.innerHTML = '';
    summary.appendChild(card(s.queries, 'queries'));
    summary.appendChild(card(s.passed, 'passed'));
    summary.appendChild(card(s.failed, 'failed'));
    summary.appendChild(card(s.errors, 'errors'));
    var body = $('rows');
    body.innerHTML = '';
    report.queries.forEach(function (r) {
      var tr = document.createElement('tr');
      var st = document.createElement('td');
      var badge = document.createElement('span');
      badge.className = 's ' + r.status;
      badge.textContent = LABEL[r.status];
      st.appendChild(badge);
      var name = document.createElement('td');
      name.className = 'name';
      name.textContent = r.name;
      var mode = document.createElement('td');
      mode.textContent = r.status === 'error' ? '' : (r.mode === 'keyed' ? 'key ' + r.key.join(', ') : r.mode);
      var head = document.createElement('td');
      head.textContent = Q.headline(r);
      [st, name, mode, head].forEach(function (td) { tr.appendChild(td); });
      body.appendChild(tr);
      var lines = Q.detailLines(r);
      if (lines.length) {
        tr.className = 'clickable';
        tr.tabIndex = 0;
        tr.setAttribute('aria-expanded', 'false');
        var detail = document.createElement('tr');
        detail.className = 'detail';
        detail.hidden = true;
        var td = document.createElement('td');
        td.colSpan = 4;
        var pre = document.createElement('pre');
        pre.textContent = (r.description ? r.description + '\n\n' : '') + lines.join('\n');
        td.appendChild(pre);
        detail.appendChild(td);
        body.appendChild(detail);
        var toggle = function () {
          detail.hidden = !detail.hidden;
          tr.setAttribute('aria-expanded', String(!detail.hidden));
        };
        tr.addEventListener('click', toggle);
        tr.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); toggle(); } });
        if (r.status !== 'pass') toggle();
      }
    });
    $('out-text').textContent = Q.renderText(report);
    $('out-markdown').textContent = Q.renderMarkdown(report);
    $('out-junit').textContent = Q.renderJunit(report);
    $('out-json').textContent = Q.renderJson(report);
  }

  var TABS = ['table', 'text', 'markdown', 'junit', 'json'];
  TABS.forEach(function (name) {
    $('tab-' + name).addEventListener('click', function () {
      TABS.forEach(function (other) {
        $('tab-' + other).setAttribute('aria-selected', String(other === name));
        $('pane-' + other).hidden = other !== name;
      });
    });
  });

  var DOWNLOADS = {
    json: ['querydiff-report.json', 'application/json', Q.renderJson],
    junit: ['querydiff-junit.xml', 'application/xml', Q.renderJunit],
    markdown: ['querydiff-report.md', 'text/markdown', Q.renderMarkdown],
    html: ['querydiff-report.html', 'text/html', Q.renderHtml],
  };
  Array.prototype.forEach.call(document.querySelectorAll('[data-download]'), function (btn) {
    btn.addEventListener('click', function () {
      if (!lastReport) return;
      var d = DOWNLOADS[btn.getAttribute('data-download')];
      var blob = new Blob([d[2](lastReport)], { type: d[1] + ';charset=utf-8' });
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = d[0];
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 0);
    });
  });

  $('load-sample').addEventListener('click', function () { loadSample(); setStatus('Sample loaded. Press Compare.'); });
  $('clear-all').addEventListener('click', function () {
    clearFile('baseline'); clearFile('candidate');
    $('sql-baseline').value = ''; $('sql-candidate').value = ''; $('suite').value = '';
    $('results').hidden = true;
    setStatus('');
  });
  $('run').addEventListener('click', run);

  loadSample();
  run();
})();
