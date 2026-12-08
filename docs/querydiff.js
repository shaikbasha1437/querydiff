/* querydiff in the browser: a port of the Python comparison engine and report renderers.
 * tests/test_demo.py runs this file under node and checks it gives the same reports as Python. */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.Querydiff = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var VERSION = '0.1.0';
  var KINDS = ['schema', 'row_count', 'added_rows', 'removed_rows', 'changed_values'];
  var DEFAULT_MAX_EXAMPLES = 10;
  var OPTION_FIELDS = ['key', 'ordered', 'tolerance', 'rel_tolerance', 'ignore', 'allow', 'max_examples'];
  var QUERY_FIELDS = ['name', 'description', 'sql', 'file', 'baseline_sql', 'candidate_sql'].concat(OPTION_FIELDS);
  var SUITE_FIELDS = ['name', 'baseline', 'candidate', 'defaults', 'queries'];
  var NAME_RE = /^[A-Za-z0-9_.-]+$/;
  var NUMBER_RE = /^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/;

  function SuiteError(message) { this.name = 'SuiteError'; this.message = message; }
  SuiteError.prototype = Object.create(Error.prototype);

  function KeyColumnError(side, column) {
    this.side = side; this.column = column;
    this.message = 'key column ' + pyRepr(column) + ' is not in the ' + side + ' result';
  }

  function has(obj, key) { return Object.prototype.hasOwnProperty.call(obj, key); }

  // Python's repr() for a str, for messages that must match the Python build.
  function pyRepr(s) {
    s = String(s);
    var quote = s.indexOf("'") >= 0 && s.indexOf('"') < 0 ? '"' : "'";
    var out = '';
    for (var i = 0; i < s.length; i++) {
      var ch = s[i];
      if (ch === '\\') out += '\\\\';
      else if (ch === quote) out += '\\' + ch;
      else if (ch === '\n') out += '\\n';
      else if (ch === '\r') out += '\\r';
      else if (ch === '\t') out += '\\t';
      else out += ch;
    }
    return quote + out + quote;
  }

  /* ---------- values ---------- */

  function isBlob(v) { return v instanceof Uint8Array; }
  function isNumber(v) { return typeof v === 'number'; }
  function hex(bytes) {
    var out = '';
    for (var i = 0; i < bytes.length; i++) out += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16);
    return out;
  }

  function normalize(v) {
    if (v === undefined || v === null) return null;
    if (typeof v === 'boolean') return v ? 1 : 0;
    if (typeof v === 'bigint') return Number(v);
    if (typeof v === 'number' || typeof v === 'string' || isBlob(v)) return v;
    return String(v);
  }

  function typeClass(v) {
    if (v === null) return null;
    if (isNumber(v)) return 'number';
    if (isBlob(v)) return 'blob';
    return 'text';
  }

  function valuesEqual(a, b, absTol, relTol) {
    absTol = absTol || 0; relTol = relTol || 0;
    if (a === null || b === null) return a === null && b === null;
    if (isNumber(a) && isNumber(b)) {
      if (Number.isNaN(a) || Number.isNaN(b)) return Number.isNaN(a) && Number.isNaN(b);
      if (a === b) return true;
      if (!isFinite(a) || !isFinite(b)) return false;
      var diff = Math.abs(a - b);
      if (diff <= absTol) return true;
      return relTol > 0 && diff <= relTol * Math.max(Math.abs(a), Math.abs(b));
    }
    if (isBlob(a) && isBlob(b)) {
      if (a.length !== b.length) return false;
      for (var i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
      return true;
    }
    if (typeof a === 'string' && typeof b === 'string') return a === b;
    return false;
  }

  function canonical(v) {
    if (v === null) return 'z';
    if (isNumber(v)) return Number.isNaN(v) ? 'nan' : 'n' + String(v === 0 ? 0 : v);
    if (isBlob(v)) return 'b' + hex(v);
    return 't' + JSON.stringify(v);
  }
  function canonicalOf(values) { return JSON.stringify(values.map(canonical)); }

  function delta(a, b) {
    if (isNumber(a) && isNumber(b) && isFinite(a) && isFinite(b)) {
      var d = b - a;
      if (!Number.isInteger(d)) d = Number(d.toPrecision(12));
      return d;
    }
    return null;
  }

  function toJson(v) {
    if (isNumber(v)) {
      if (Number.isNaN(v)) return 'NaN';
      if (!isFinite(v)) return v > 0 ? 'Infinity' : '-Infinity';
      return v === 0 ? 0 : v;
    }
    if (isBlob(v)) return "x'" + hex(v) + "'";
    return v;
  }

  function stripExp(text) {
    var parts = text.split('e');
    var mantissa = parts[0], exp = parts[1];
    if (mantissa.indexOf('.') >= 0) mantissa = mantissa.replace(/0+$/, '').replace(/\.$/, '');
    var sign = exp.charAt(0) === '-' ? '-' : '+';
    var digits = exp.replace(/^[+-]/, '').replace(/^0+/, '') || '0';
    return mantissa + 'e' + sign + digits;
  }

  function formatNumber(x) {
    if (Number.isNaN(x)) return 'NaN';
    if (!isFinite(x)) return x > 0 ? 'Infinity' : '-Infinity';
    if (Number.isInteger(x) && Math.abs(x) < 1e15) return String(x === 0 ? 0 : x);
    var ax = Math.abs(x);
    if (ax >= 1e-4 && ax < 1e15) return String(x);
    return stripExp(x.toExponential(6));
  }

  function reprText(s) { return "'" + s.replace(/'/g, "''") + "'"; }

  function formatValue(v) {
    if (v === null || v === undefined) return 'NULL';
    if (isNumber(v)) return formatNumber(v);
    if (isBlob(v)) return "x'" + hex(v) + "'";
    return reprText(String(v));
  }

  /* ---------- compare ---------- */

  function dedupeColumns(columns) {
    var seen = Object.create(null), out = [];
    columns.forEach(function (name) {
      name = String(name);
      if (seen[name] !== undefined) {
        seen[name] += 1;
        var cand = name + ':' + seen[name];
        while (seen[cand] !== undefined) { seen[name] += 1; cand = name + ':' + seen[name]; }
        seen[cand] = 1;
        out.push(cand);
      } else { seen[name] = 1; out.push(name); }
    });
    return out;
  }

  function resolve(name, columns) {
    for (var i = 0; i < columns.length; i++) if (columns[i] === name) return i;
    var lowered = name.toLowerCase(), hits = [];
    for (var j = 0; j < columns.length; j++) if (columns[j].toLowerCase() === lowered) hits.push(j);
    return hits.length === 1 ? hits[0] : -1;
  }

  function tolFor(spec, column) {
    if (spec === null || spec === undefined) return 0;
    if (typeof spec === 'object') {
      if (has(spec, column)) return Number(spec[column]);
      var lowered = column.toLowerCase(), names = Object.keys(spec);
      for (var i = 0; i < names.length; i++) {
        if (names[i] !== '*' && names[i].toLowerCase() === lowered) return Number(spec[names[i]]);
      }
      return has(spec, '*') ? Number(spec['*']) : 0;
    }
    return Number(spec);
  }

  function drop(columns, rows, ignore) {
    var dropIdx = {};
    var any = false;
    (ignore || []).forEach(function (name) {
      var idx = resolve(name, columns);
      if (idx >= 0) { dropIdx[idx] = true; any = true; }
    });
    if (!any) return [columns, rows];
    var keep = [];
    for (var i = 0; i < columns.length; i++) if (!dropIdx[i]) keep.push(i);
    return [keep.map(function (i) { return columns[i]; }),
      rows.map(function (r) { return keep.map(function (i) { return r[i]; }); })];
  }

  function typesOf(rows, idx) {
    var seen = {};
    rows.forEach(function (r) { var t = typeClass(r[idx]); if (t !== null) seen[t] = true; });
    return Object.keys(seen).sort().join('/');
  }

  function Tracker(columns) {
    this.columns = columns;
    this.changedRows = columns.map(function () { return 0; });
    this.maxDelta = columns.map(function () { return null; });
    this.toleratedCells = 0;
    this.toleratedMax = null;
  }
  Tracker.prototype.noteTolerated = function (a, b) {
    this.toleratedCells += 1;
    var d = delta(a, b);
    if (d !== null) { d = Math.abs(d); if (this.toleratedMax === null || d > this.toleratedMax) this.toleratedMax = d; }
  };
  Tracker.prototype.noteChanged = function (col, a, b) {
    this.changedRows[col] += 1;
    var d = delta(a, b);
    if (d !== null) { d = Math.abs(d); if (this.maxDelta[col] === null || d > this.maxDelta[col]) this.maxDelta[col] = d; }
  };

  function compareCells(pairs, brow, crow, tracker, absTols, relTols) {
    var changes = [];
    pairs.forEach(function (p) {
      var t = p[0], a = brow[p[1]], b = crow[p[2]];
      if (valuesEqual(a, b)) return;
      if (valuesEqual(a, b, absTols[t], relTols[t])) { tracker.noteTolerated(a, b); return; }
      tracker.noteChanged(t, a, b);
      var d = delta(a, b);
      changes.push({ column: tracker.columns[t], baseline: toJson(a), candidate: toJson(b), delta: d !== null ? toJson(d) : null });
    });
    return changes;
  }

  function compareResults(baseline, candidate, opts) {
    opts = opts || {};
    var key = opts.key || [], ordered = !!opts.ordered, tolerance = opts.tolerance || 0;
    var relTolerance = opts.rel_tolerance || 0, allow = opts.allow || [];
    var maxExamples = opts.max_examples === undefined ? DEFAULT_MAX_EXAMPLES : opts.max_examples;

    var bcols = dedupeColumns(baseline.columns), ccols = dedupeColumns(candidate.columns);
    var brows = baseline.rows.map(function (r) { return r.slice(); });
    var crows = candidate.rows.map(function (r) { return r.slice(); });
    var d1 = drop(bcols, brows, opts.ignore); bcols = d1[0]; brows = d1[1];
    var d2 = drop(ccols, crows, opts.ignore); ccols = d2[0]; crows = d2[1];

    var common = bcols.filter(function (c) { return ccols.indexOf(c) >= 0; });
    var removedCols = bcols.filter(function (c) { return ccols.indexOf(c) < 0; });
    var addedCols = ccols.filter(function (c) { return bcols.indexOf(c) < 0; });
    var candOrder = ccols.filter(function (c) { return bcols.indexOf(c) >= 0; });
    var orderChanged = candOrder.join('\u0000') !== common.join('\u0000');
    var typeChanges = [];
    common.forEach(function (col) {
      var bt = typesOf(brows, bcols.indexOf(col)), ct = typesOf(crows, ccols.indexOf(col));
      if (bt && ct && bt !== ct) typeChanges.push({ column: col, baseline: bt, candidate: ct });
    });

    var keyB = [], keyC = [];
    key.forEach(function (name) {
      var bi = resolve(name, bcols);
      if (bi < 0) throw new KeyColumnError('baseline', name);
      var ci = resolve(name, ccols);
      if (ci < 0) throw new KeyColumnError('candidate', name);
      keyB.push(bi); keyC.push(ci);
    });
    var keyNames = keyB.map(function (i) { return bcols[i]; });

    var valueCols = common.filter(function (c) { return keyB.indexOf(bcols.indexOf(c)) < 0; });
    var tracker = new Tracker(valueCols);
    var absTols = valueCols.map(function (c) { return tolFor(tolerance, c); });
    var relTols = valueCols.map(function (c) { return tolFor(relTolerance, c); });
    var pairs = valueCols.map(function (c, t) { return [t, bcols.indexOf(c), ccols.indexOf(c)]; });

    var added = [], removed = [], changed = [];
    var nAdded = 0, nRemoved = 0, nChanged = 0, nMatched = 0, duplicateKeys = null, mode;
    function keep(bucket, item) { if (bucket.length < maxExamples) bucket.push(item); }
    function jrow(values) { return values.map(toJson); }
    function pick(row, idx) { return idx.map(function (i) { return row[i]; }); }

    if (keyB.length) {
      mode = 'keyed';
      var bgroups = new Map(), cgroups = new Map();
      brows.forEach(function (row, i) {
        var k = canonicalOf(pick(row, keyB));
        if (!bgroups.has(k)) bgroups.set(k, []);
        bgroups.get(k).push(i);
      });
      crows.forEach(function (row, i) {
        var k = canonicalOf(pick(row, keyC));
        if (!cgroups.has(k)) cgroups.set(k, []);
        cgroups.get(k).push(i);
      });
      var dupB = 0, dupC = 0;
      bgroups.forEach(function (v) { if (v.length > 1) dupB += 1; });
      cgroups.forEach(function (v) { if (v.length > 1) dupC += 1; });
      duplicateKeys = { baseline: dupB, candidate: dupC };
      var seen = new Map();
      brows.forEach(function (row) {
        var k = canonicalOf(pick(row, keyB));
        var occ = seen.get(k) || 0;
        seen.set(k, occ + 1);
        var partners = cgroups.get(k) || [];
        if (occ >= partners.length) {
          nRemoved += 1;
          keep(removed, { key: jrow(pick(row, keyB)), position: null, row: jrow(row) });
          return;
        }
        var changes = compareCells(pairs, row, crows[partners[occ]], tracker, absTols, relTols);
        if (changes.length) {
          nChanged += 1;
          keep(changed, { key: jrow(pick(row, keyB)), position: null, changes: changes });
        } else nMatched += 1;
      });
      seen = new Map();
      crows.forEach(function (row) {
        var k = canonicalOf(pick(row, keyC));
        var occ = seen.get(k) || 0;
        seen.set(k, occ + 1);
        if (occ >= (bgroups.get(k) || []).length) {
          nAdded += 1;
          keep(added, { key: jrow(pick(row, keyC)), position: null, row: jrow(row) });
        }
      });
    } else if (ordered) {
      mode = 'ordered';
      var n = Math.max(brows.length, crows.length);
      for (var i = 0; i < n; i++) {
        if (i >= crows.length) { nRemoved += 1; keep(removed, { key: null, position: i + 1, row: jrow(brows[i]) }); }
        else if (i >= brows.length) { nAdded += 1; keep(added, { key: null, position: i + 1, row: jrow(crows[i]) }); }
        else {
          var ch = compareCells(pairs, brows[i], crows[i], tracker, absTols, relTols);
          if (ch.length) { nChanged += 1; keep(changed, { key: null, position: i + 1, changes: ch }); }
          else nMatched += 1;
        }
      }
    } else {
      mode = 'unordered';
      var bproj = common.map(function (c) { return bcols.indexOf(c); });
      var cproj = common.map(function (c) { return ccols.indexOf(c); });
      var pool = new Map();
      crows.forEach(function (row, i) {
        var k = canonicalOf(pick(row, cproj));
        if (!pool.has(k)) pool.set(k, []);
        pool.get(k).push(i);
      });
      var used = crows.map(function () { return false; });
      var leftB = [];
      brows.forEach(function (row, i) {
        var hits = pool.get(canonicalOf(pick(row, bproj)));
        if (hits && hits.length) { used[hits.shift()] = true; nMatched += 1; }
        else leftB.push(i);
      });
      var leftC = [];
      for (var j = 0; j < crows.length; j++) if (!used[j]) leftC.push(j);
      var allTols = common.map(function (c) { return tolFor(tolerance, c); });
      var allRels = common.map(function (c) { return tolFor(relTolerance, c); });
      var anyTol = allTols.some(function (x) { return x; }) || allRels.some(function (x) { return x; });
      if (leftB.length && leftC.length && anyTol) {
        var stillB = [];
        leftB.forEach(function (bi) {
          var match = -1;
          for (var pos = 0; pos < leftC.length; pos++) {
            var ci = leftC[pos], ok = true;
            for (var t = 0; t < bproj.length; t++) {
              if (!valuesEqual(brows[bi][bproj[t]], crows[ci][cproj[t]], allTols[t], allRels[t])) { ok = false; break; }
            }
            if (ok) { match = pos; break; }
          }
          if (match < 0) { stillB.push(bi); return; }
          var cj = leftC.splice(match, 1)[0];
          nMatched += 1;
          for (var u = 0; u < bproj.length; u++) {
            if (!valuesEqual(brows[bi][bproj[u]], crows[cj][cproj[u]])) tracker.noteTolerated(brows[bi][bproj[u]], crows[cj][cproj[u]]);
          }
        });
        leftB = stillB;
      }
      leftB.forEach(function (i) { nRemoved += 1; keep(removed, { key: null, position: null, row: jrow(brows[i]) }); });
      leftC.forEach(function (i) { nAdded += 1; keep(added, { key: null, position: null, row: jrow(crows[i]) }); });
    }

    var differences = [];
    if (addedCols.length || removedCols.length || typeChanges.length) differences.push('schema');
    if (brows.length !== crows.length) differences.push('row_count');
    if (nAdded) differences.push('added_rows');
    if (nRemoved) differences.push('removed_rows');
    if (nChanged) differences.push('changed_values');
    var allowed = KINDS.filter(function (k) { return allow.indexOf(k) >= 0; });
    var failures = differences.filter(function (k) { return allowed.indexOf(k) < 0; });
    var changedColumns = [];
    valueCols.forEach(function (c, t) {
      if (tracker.changedRows[t]) changedColumns.push({ column: c, rows: tracker.changedRows[t], max_abs_delta: toJson(tracker.maxDelta[t]) });
    });
    return {
      status: failures.length ? 'fail' : 'pass',
      mode: mode,
      key: keyNames,
      failures: failures,
      differences: differences,
      allowed: allowed,
      columns: { baseline: bcols, candidate: ccols },
      row_count: { baseline: brows.length, candidate: crows.length, delta: crows.length - brows.length },
      schema: { added: addedCols, removed: removedCols, type_changes: typeChanges, order_changed: orderChanged },
      rows: { matched: nMatched, changed: nChanged, added: nAdded, removed: nRemoved },
      changed_columns: changedColumns,
      tolerated: { cells: tracker.toleratedCells, max_abs_delta: toJson(tracker.toleratedMax) },
      duplicate_keys: duplicateKeys,
      examples: { added: added, removed: removed, changed: changed },
    };
  }

  /* ---------- suite ---------- */

  function where(name) { return name ? 'query ' + pyRepr(name) : 'suite'; }

  function isPlainObject(v) { return v !== null && typeof v === 'object' && !Array.isArray(v); }

  function names(value, label, w) {
    if (value === null || value === undefined) return [];
    if (typeof value === 'string') value = value.split(',').map(function (v) { return v.trim(); });
    if (!Array.isArray(value) || !value.every(function (v) { return typeof v === 'string' && v.trim(); })) {
      throw new SuiteError(w + ': ' + label + ' must be a column name or a list of names');
    }
    return value.map(function (v) { return v.trim(); });
  }

  function number(value, label, w) {
    if (typeof value === 'string' && NUMBER_RE.test(value.trim())) value = parseFloat(value.trim());
    if (typeof value !== 'number' || Number.isNaN(value) || value < 0 || value === Infinity) {
      throw new SuiteError(w + ': ' + label + ' must be a number of 0 or more');
    }
    return value;
  }

  function tolerance(value, label, w) {
    if (value === null || value === undefined) return 0;
    if (isPlainObject(value)) {
      var out = {};
      Object.keys(value).forEach(function (col) {
        if (!col) throw new SuiteError(w + ': ' + label + ' keys must be column names');
        out[col] = number(value[col], label + ' for ' + pyRepr(col), w);
      });
      return out;
    }
    return number(value, label, w);
  }

  function options(data, w) {
    var out = {};
    if (has(data, 'key')) out.key = names(data.key, 'key', w);
    if (has(data, 'ignore')) out.ignore = names(data.ignore, 'ignore', w);
    if (has(data, 'allow')) {
      var allow = names(data.allow, 'allow', w);
      allow.forEach(function (kind) {
        if (KINDS.indexOf(kind) < 0) throw new SuiteError(w + ': unknown allow value ' + pyRepr(kind) + ' (expected one of ' + KINDS.join(', ') + ')');
      });
      out.allow = allow;
    }
    if (has(data, 'ordered')) {
      if (typeof data.ordered !== 'boolean') throw new SuiteError(w + ': ordered must be true or false');
      out.ordered = data.ordered;
    }
    ['tolerance', 'rel_tolerance'].forEach(function (label) {
      if (has(data, label)) out[label] = tolerance(data[label], label, w);
    });
    if (has(data, 'max_examples')) {
      var v = data.max_examples;
      if (typeof v !== 'number' || !Number.isInteger(v) || v < 0) throw new SuiteError(w + ': max_examples must be a whole number of 0 or more');
      out.max_examples = v;
    }
    return out;
  }

  function sqlText(value, label, w) {
    if (typeof value !== 'string' || !value.trim()) throw new SuiteError(w + ': ' + label + ' must be a non-empty SQL string');
    return value.trim();
  }

  function suiteFromObject(data, overrides) {
    if (!isPlainObject(data)) throw new SuiteError("suite: the top level must be a mapping with a 'queries' list");
    Object.keys(data).forEach(function (k) { if (SUITE_FIELDS.indexOf(k) < 0) throw new SuiteError('suite: unknown field ' + pyRepr(k)); });
    var defaultsRaw = has(data, 'defaults') && data.defaults !== null ? data.defaults : {};
    if (!isPlainObject(defaultsRaw)) throw new SuiteError('suite: defaults must be a mapping');
    Object.keys(defaultsRaw).forEach(function (k) { if (OPTION_FIELDS.indexOf(k) < 0) throw new SuiteError('suite: unknown field ' + pyRepr(k) + ' in defaults'); });
    var defaults = options(defaultsRaw, 'defaults');
    if (overrides) Object.keys(overrides).forEach(function (k) { defaults[k] = overrides[k]; });
    var raw = data.queries;
    if (!Array.isArray(raw) || !raw.length) throw new SuiteError('suite: queries must be a non-empty list');
    var queries = [], seen = {};
    raw.forEach(function (item, idx) {
      var index = idx + 1;
      if (!isPlainObject(item)) throw new SuiteError('suite: query ' + index + ' must be a mapping');
      var name = item.name;
      if (typeof name !== 'string' || !NAME_RE.test(name)) throw new SuiteError('suite: query ' + index + " needs a name made of letters, digits, '_', '-' or '.'");
      var w = where(name);
      if (has(seen, name)) throw new SuiteError(w + ': the name is used more than once');
      seen[name] = true;
      Object.keys(item).forEach(function (f) { if (QUERY_FIELDS.indexOf(f) < 0) throw new SuiteError(w + ': unknown field ' + pyRepr(f)); });
      var sql = null;
      if (has(item, 'sql') && has(item, 'file')) throw new SuiteError(w + ': use either sql or file, not both');
      if (has(item, 'sql')) sql = sqlText(item.sql, 'sql', w);
      else if (has(item, 'file')) {
        if (typeof item.file !== 'string' || !item.file) throw new SuiteError(w + ': file must be a path');
        throw new SuiteError(w + ': file is not supported here');
      }
      var bsql = has(item, 'baseline_sql') ? sqlText(item.baseline_sql, 'baseline_sql', w) : sql;
      var csql = has(item, 'candidate_sql') ? sqlText(item.candidate_sql, 'candidate_sql', w) : sql;
      if (bsql === null || csql === null) throw new SuiteError(w + ': needs sql (or file), or baseline_sql and candidate_sql');
      var description = has(item, 'description') ? item.description : '';
      if (typeof description !== 'string') throw new SuiteError(w + ': description must be text');
      var own = options(item, w);
      if (own.key && own.key.length && own.ordered) throw new SuiteError(w + ': ordered cannot be combined with key');
      var opts = {};
      Object.keys(defaults).forEach(function (k) { opts[k] = defaults[k]; });
      if (own.ordered) opts.key = [];
      if (own.key && own.key.length) opts.ordered = false;
      Object.keys(own).forEach(function (k) { opts[k] = own[k]; });
      if (opts.key && opts.key.length && opts.ordered) throw new SuiteError(w + ': ordered cannot be combined with key');
      queries.push({
        name: name, baseline_sql: bsql, candidate_sql: csql, description: description.trim(),
        key: opts.key || [], ordered: !!opts.ordered, tolerance: has(opts, 'tolerance') ? opts.tolerance : 0,
        rel_tolerance: has(opts, 'rel_tolerance') ? opts.rel_tolerance : 0, ignore: opts.ignore || [],
        allow: opts.allow || [], max_examples: has(opts, 'max_examples') ? opts.max_examples : DEFAULT_MAX_EXAMPLES,
      });
    });
    var suiteName = has(data, 'name') ? data.name : 'querydiff';
    if (typeof suiteName !== 'string' || !suiteName.trim()) throw new SuiteError('suite: name must be text');
    var out = { name: suiteName.trim(), queries: queries };
    ['baseline', 'candidate'].forEach(function (side) {
      var v = has(data, side) ? data[side] : null;
      if (v !== null && v !== undefined && (typeof v !== 'string' || !v.trim())) throw new SuiteError('suite: ' + side + ' must be a database path or URL');
      out[side] = v === undefined ? null : v;
    });
    return out;
  }

  /* ---------- runner ---------- */

  function errorResult(query, side, message) {
    return { name: query.name, description: query.description, status: 'error', error: { side: side, message: message } };
  }

  function message(e) {
    var text = String(e && e.message !== undefined ? e.message : e).trim().split(/\r?\n/);
    return text[0] || (e && e.name) || 'Error';
  }

  function compareQuery(query, b, c) {
    var bErr = b instanceof Error || (b && b.__error), cErr = c instanceof Error || (c && c.__error);
    if (bErr || cErr) {
      var side = bErr && cErr ? 'both' : (bErr ? 'baseline' : 'candidate');
      return errorResult(query, side, message(bErr ? b : c));
    }
    var result;
    try {
      result = compareResults(b, c, query);
    } catch (e) {
      if (e instanceof KeyColumnError) return errorResult(query, e.side, e.message);
      throw e;
    }
    var out = { name: query.name, description: query.description };
    Object.keys(result).forEach(function (k) { out[k] = result[k]; });
    out.error = null;
    return out;
  }

  function buildReport(suiteName, bLabel, cLabel, results) {
    var passed = 0, failed = 0, errors = 0;
    results.forEach(function (r) { if (r.status === 'pass') passed++; else if (r.status === 'fail') failed++; else errors++; });
    return {
      tool: 'querydiff', version: VERSION, suite: suiteName, baseline: bLabel, candidate: cLabel,
      summary: { queries: results.length, passed: passed, failed: failed, errors: errors, status: errors ? 'error' : (failed ? 'fail' : 'pass') },
      queries: results,
    };
  }

  function safeRun(exec, sql) {
    try { return exec(sql); } catch (e) { return e instanceof Error ? e : new Error(String(e)); }
  }

  // exec(sql) must return {columns, rows} with values already normalised, or throw.
  function runSuite(suite, baselineExec, candidateExec, labels) {
    labels = labels || {};
    var results = suite.queries.map(function (q) {
      return compareQuery(q, safeRun(baselineExec, q.baseline_sql), safeRun(candidateExec, q.candidate_sql));
    });
    return buildReport(suite.name, labels.baseline || 'baseline', labels.candidate || 'candidate', results);
  }

  // Run one statement on a sql.js Database.
  function sqljsExec(db) {
    return function (sql) {
      var stmt = db.prepare(sql);
      try {
        var columns = stmt.getColumnNames(), rows = [];
        while (stmt.step()) rows.push(stmt.get().map(normalize));
        return { columns: columns, rows: rows };
      } finally { stmt.free(); }
    };
  }

  /* ---------- reports ---------- */

  var STATUS_LABEL = { pass: 'PASS', fail: 'FAIL', error: 'ERROR' };
  function signed(v) { var t = formatValue(v); return typeof v === 'number' && v > 0 ? '+' + t : t; }
  function plural(n, word) { return n === 1 ? n + ' ' + word : n + ' ' + word + 's'; }

  function modeLabel(r) { return r.mode === 'keyed' ? 'key ' + r.key.join(', ') : (r.mode || ''); }

  function headline(r) {
    if (r.status === 'error') {
      var w = r.error.side === 'both' ? 'both queries' : r.error.side + ' query';
      return w + ' failed: ' + r.error.message;
    }
    var parts = [], rc = r.row_count;
    if (rc.delta) parts.push('rows ' + rc.baseline + ' -> ' + rc.candidate + ' (' + signed(rc.delta) + ')');
    else parts.push(plural(rc.baseline, 'row'));
    var s = r.schema;
    if (s.removed.length) parts.push('columns removed: ' + s.removed.join(', '));
    if (s.added.length) parts.push('columns added: ' + s.added.join(', '));
    s.type_changes.forEach(function (c) { parts.push('type of ' + c.column + ': ' + c.baseline + ' -> ' + c.candidate); });
    if (s.order_changed) parts.push('column order changed');
    if (r.rows.added) parts.push(r.rows.added + ' added');
    if (r.rows.removed) parts.push(r.rows.removed + ' removed');
    if (r.rows.changed) parts.push(r.rows.changed + ' changed (' + r.changed_columns.map(function (c) { return c.column; }).join(', ') + ')');
    var dup = r.duplicate_keys;
    if (dup && dup.candidate > dup.baseline) parts.push('duplicate keys ' + dup.baseline + ' -> ' + dup.candidate);
    var tol = r.tolerated;
    if (tol.cells) {
      var text = plural(tol.cells, 'cell') + ' within tolerance';
      if (tol.max_abs_delta !== null) text += ' (max delta ' + formatValue(tol.max_abs_delta) + ')';
      parts.push(text);
    }
    if (r.allowed.length) {
      var hits = r.differences.filter(function (k) { return r.allowed.indexOf(k) >= 0; });
      if (hits.length) parts.push('allowed: ' + hits.join(', '));
    }
    return parts.join('; ');
  }

  function keyText(r, ex) {
    if (ex.key !== null && ex.key !== undefined) {
      return ex.key.map(function (v, i) { return r.key[i] + '=' + formatValue(v); }).join(', ');
    }
    if (ex.position !== null && ex.position !== undefined) return 'row ' + ex.position;
    return '';
  }

  function rowText(row) { return '(' + row.map(formatValue).join(', ') + ')'; }

  function detailLines(r) {
    if (r.status === 'error') return [];
    var lines = [], s = r.schema, cols = r.columns, ex = r.examples;
    if (s.removed.length || s.added.length || s.type_changes.length) {
      lines.push('columns, baseline:  ' + cols.baseline.join(', '));
      lines.push('columns, candidate: ' + cols.candidate.join(', '));
    }
    [['removed', 'baseline', r.rows.removed], ['added', 'candidate', r.rows.added]].forEach(function (t) {
      var items = ex[t[0]], total = t[2];
      if (!total) return;
      lines.push(t[0] + ' rows (' + total + '), columns: ' + cols[t[1]].join(', '));
      items.forEach(function (e) {
        var k = keyText(r, e);
        lines.push('  - ' + (k ? k + ': ' : '') + rowText(e.row));
      });
      if (total > items.length) lines.push('  ... and ' + (total - items.length) + ' more');
    });
    var total = r.rows.changed;
    if (total) {
      lines.push('changed rows (' + total + ')');
      ex.changed.forEach(function (e) {
        var changes = e.changes.map(function (ch) {
          var t = ch.column + ' ' + formatValue(ch.baseline) + ' -> ' + formatValue(ch.candidate);
          if (ch.delta !== null) t += ' (' + signed(ch.delta) + ')';
          return t;
        });
        lines.push('  - ' + keyText(r, e) + ': ' + changes.join('; '));
      });
      if (total > ex.changed.length) lines.push('  ... and ' + (total - ex.changed.length) + ' more');
    }
    return lines;
  }

  function summaryLine(report) {
    var s = report.summary;
    return STATUS_LABEL[s.status] + ': ' + s.queries + ' ' + (s.queries === 1 ? 'query' : 'queries') + ', ' +
      s.passed + ' passed, ' + s.failed + ' failed, ' + plural(s.errors, 'error');
  }

  function padEnd(s, n) { while (s.length < n) s += ' '; return s; }

  function renderText(report, details) {
    if (details === undefined) details = true;
    var out = ['querydiff ' + report.version + '  suite: ' + report.suite, 'baseline:  ' + report.baseline, 'candidate: ' + report.candidate, ''];
    var width = Math.max.apply(null, report.queries.map(function (r) { return r.name.length; }).concat([5]));
    report.queries.forEach(function (r) { out.push(padEnd(STATUS_LABEL[r.status], 6) + ' ' + padEnd(r.name, width) + '  ' + headline(r)); });
    if (details) {
      report.queries.forEach(function (r) {
        if (r.status === 'pass') return;
        var lines = detailLines(r);
        if (!lines.length) return;
        out.push('');
        out.push(r.name + ' (' + modeLabel(r) + ')');
        lines.forEach(function (l) { out.push('  ' + l); });
      });
    }
    out.push('');
    out.push(summaryLine(report));
    return out.join('\n') + '\n';
  }

  function mdCell(t) { return t.replace(/\\/g, '\\\\').replace(/\|/g, '\\|').replace(/\n/g, ' '); }
  function mdCode(t) { return '`' + t.replace(/`/g, "'") + '`'; }

  function renderMarkdown(report) {
    var s = report.summary;
    var line = summaryLine(report);
    var out = ['# querydiff report: ' + report.suite, '', '**' + STATUS_LABEL[s.status] + '**: ' + line.slice(line.indexOf(': ') + 2), '',
      '- Baseline: ' + mdCode(report.baseline), '- Candidate: ' + mdCode(report.candidate), '- querydiff ' + report.version, '',
      '| Status | Query | Compared by | Result |', '| --- | --- | --- | --- |'];
    report.queries.forEach(function (r) {
      out.push('| ' + STATUS_LABEL[r.status] + ' | ' + mdCell(r.name) + ' | ' + mdCell(r.status !== 'error' ? modeLabel(r) : '') + ' | ' + mdCell(headline(r)) + ' |');
    });
    report.queries.forEach(function (r) {
      if (r.status === 'pass') return;
      out.push('', '## ' + STATUS_LABEL[r.status] + ': ' + r.name, '');
      if (r.description) out.push(r.description, '');
      out.push(headline(r));
      var lines = detailLines(r);
      if (lines.length) { out.push('', '```text'); out.push.apply(out, lines); out.push('```'); }
    });
    return out.join('\n') + '\n';
  }

  function xmlEscape(t) {
    return String(t).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function htmlEscape(t) { return xmlEscape(t).replace(/'/g, '&#39;'); }

  function renderJunit(report) {
    var s = report.summary, suite = xmlEscape(report.suite);
    var out = ['<?xml version="1.0" encoding="UTF-8"?>',
      '<testsuites name="querydiff" tests="' + s.queries + '" failures="' + s.failed + '" errors="' + s.errors + '">',
      '  <testsuite name="' + suite + '" tests="' + s.queries + '" failures="' + s.failed + '" errors="' + s.errors + '" skipped="0">'];
    report.queries.forEach(function (r) {
      var head = '    <testcase classname="querydiff.' + suite + '" name="' + xmlEscape(r.name) + '"';
      if (r.status === 'pass') { out.push(head + ' />'); return; }
      out.push(head + '>');
      var msg = xmlEscape(headline(r));
      if (r.status === 'error') out.push('      <error type="query_error" message="' + msg + '" />');
      else out.push('      <failure type="regression" message="' + msg + '">' + xmlEscape([headline(r)].concat(detailLines(r)).join('\n')) + '</failure>');
      out.push('    </testcase>');
    });
    out.push('  </testsuite>', '</testsuites>');
    return out.join('\n') + '\n';
  }

  var CSS = "body{font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1d2430}\nmain{max-width:1080px;margin:0 auto;padding:24px}\nh1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px}\n.meta{color:#5b6472;margin:0 0 16px}.meta code{background:#e9ecf1;padding:1px 5px;border-radius:4px}\n.cards{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}\n.card{background:#fff;border:1px solid #dde2ea;border-radius:8px;padding:10px 16px;min-width:110px}\n.card b{display:block;font-size:22px}\ntable{border-collapse:collapse;width:100%;background:#fff;border:1px solid #dde2ea}\nth,td{text-align:left;padding:8px 10px;border-bottom:1px solid #eef1f5;vertical-align:top}\nth{background:#f0f3f7;font-weight:600}\n.s{font-weight:700;border-radius:4px;padding:1px 7px;font-size:12px;color:#fff}\n.pass{background:#2f8a4c}.fail{background:#c2412d}.error{background:#8a5a00}\npre{background:#fff;border:1px solid #dde2ea;border-radius:6px;padding:12px;overflow:auto;font-size:13px}";  // same string as querydiff/report.py

  function renderHtml(report) {
    var s = report.summary, st = s.status;
    var out = ['<!doctype html>', '<html lang="en">', '<head>', '<meta charset="utf-8">',
      '<meta name="viewport" content="width=device-width, initial-scale=1">',
      '<title>querydiff report: ' + htmlEscape(report.suite) + '</title>', '<style>' + CSS + '</style>', '</head>', '<body><main>',
      '<h1>querydiff report: ' + htmlEscape(report.suite) + ' <span class="s ' + st + '">' + STATUS_LABEL[st] + '</span></h1>',
      '<p class="meta">Baseline <code>' + htmlEscape(report.baseline) + '</code> &middot; candidate <code>' + htmlEscape(report.candidate) + '</code> &middot; querydiff ' + htmlEscape(report.version) + '</p>',
      '<div class="cards">'];
    [['queries', s.queries], ['passed', s.passed], ['failed', s.failed], ['errors', s.errors]].forEach(function (c) {
      out.push('<div class="card"><b>' + c[1] + '</b>' + c[0] + '</div>');
    });
    out.push('</div>');
    out.push('<table><thead><tr><th>Status</th><th>Query</th><th>Compared by</th><th>Result</th></tr></thead><tbody>');
    report.queries.forEach(function (r) {
      var mode = r.status !== 'error' ? modeLabel(r) : '';
      out.push('<tr><td><span class="s ' + r.status + '">' + STATUS_LABEL[r.status] + '</span></td><td>' + htmlEscape(r.name) + '</td><td>' + htmlEscape(mode) + '</td><td>' + htmlEscape(headline(r)) + '</td></tr>');
    });
    out.push('</tbody></table>');
    report.queries.forEach(function (r) {
      if (r.status === 'pass') return;
      out.push('<h2>' + STATUS_LABEL[r.status] + ': ' + htmlEscape(r.name) + '</h2>');
      if (r.description) out.push('<p>' + htmlEscape(r.description) + '</p>');
      out.push('<pre>' + htmlEscape([headline(r)].concat(detailLines(r)).join('\n')) + '</pre>');
    });
    out.push('</main></body>', '</html>');
    return out.join('\n') + '\n';
  }

  function renderJson(report) { return JSON.stringify(report, null, 2) + '\n'; }

  return {
    VERSION: VERSION, KINDS: KINDS, SuiteError: SuiteError, KeyColumnError: KeyColumnError,
    normalize: normalize, valuesEqual: valuesEqual, formatValue: formatValue, formatNumber: formatNumber, delta: delta,
    compareResults: compareResults, suiteFromObject: suiteFromObject, compareQuery: compareQuery,
    runSuite: runSuite, buildReport: buildReport, sqljsExec: sqljsExec, headline: headline, detailLines: detailLines,
    renderText: renderText, renderMarkdown: renderMarkdown, renderJunit: renderJunit, renderHtml: renderHtml, renderJson: renderJson,
    pyRepr: pyRepr,
  };
});
