// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 XLNC LLC
// XLNC AIM Deploy local app: the Judge access screen. Live judge calls are off, and every request goes through the
// request helper of app.js. Text is placed with textContent only. The screen has no field that takes a key value: a
// row has a variable name, a what-if box and one text area, for a list of judges or the path of a saved listing. It
// shows the texts of the reach command's document as given and composes no sentence about a judge, a row or a skip.
(function () {
  "use strict";

  var call = window.aimCall;
  var MAX_ROWS = 6;
  var A = { ready: false, labels: null, sent: [] };

  function byId(id) { return document.getElementById(id); }
  function make(tag, text) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }
  function empty(node) { while (node.firstChild) { node.removeChild(node.firstChild); } return node; }
  function line(parent, text) { parent.appendChild(make("p", text)); }
  function parts(text) { return text.split(" | "); }
  function fill(template, values) {
    return template.replace(/\{(\w+)\}/g, function (all, name) { return String(values[name]); });
  }
  function head(row, text) {
    parts(text).forEach(function (cell) {
      var th = make("th", cell);
      th.scope = "col";
      row.appendChild(th);
    });
  }

  function rowsOf() { return Array.prototype.slice.call(byId("accessRowsBody").querySelectorAll("tr")); }
  function field(tr, name) { return tr.querySelector('[data-field="' + name + '"]'); }

  // One row of the form: its number, its variable name, its presence line, its what-if box and its one text area.
  function addRow(variable) {
    var L = A.labels;
    var tr = make("tr");
    var number = make("td", String(rowsOf().length + 1));
    number.setAttribute("data-field", "number");
    var nameCell = make("td");
    var nameLabel = make("label", L.access_name_help);
    var name = make("input");
    name.type = "text";
    name.autocomplete = "off";
    name.spellcheck = false;
    name.value = variable;
    name.setAttribute("data-field", "name");
    nameLabel.appendChild(name);
    nameCell.appendChild(nameLabel);
    var presence = make("p");
    presence.setAttribute("data-field", "presence");
    nameCell.appendChild(presence);
    var boxLabel = make("label");
    var box = make("input");
    box.type = "checkbox";
    box.setAttribute("data-field", "box");
    box.disabled = !A.ready;
    boxLabel.appendChild(box);
    boxLabel.appendChild(document.createTextNode(" " + L.access_what_if));
    nameCell.appendChild(boxLabel);
    name.addEventListener("input", function () { presence.textContent = ""; box.disabled = !A.ready; });
    var listCell = make("td");
    var list = make("textarea");
    list.rows = 3;
    list.setAttribute("data-field", "list");
    list.setAttribute("aria-labelledby", "accessListHelp");
    listCell.appendChild(list);
    tr.appendChild(number);
    tr.appendChild(nameCell);
    tr.appendChild(listCell);
    byId("accessRowsBody").appendChild(tr);
    return tr;
  }

  // Added rows that hold nothing are taken away, and the rows that are left are numbered from 1. Row 1 stays.
  function pruneRows() {
    rowsOf().forEach(function (tr, i) {
      if (i > 0 && field(tr, "name").value === "" && field(tr, "list").value === "" && !field(tr, "box").checked) {
        tr.parentNode.removeChild(tr);
      }
    });
    rowsOf().forEach(function (tr, i) { field(tr, "number").textContent = String(i + 1); });
    byId("accessAddRow").disabled = rowsOf().length >= MAX_ROWS;
  }

  // The rule of the text area: exactly one line that is not empty and that ends in ".json" is the path of a saved
  // listing; any other text that is not empty is a list of judges, one for each line that is not empty, as typed.
  function listOf(text) {
    var lines = text.split("\n").filter(function (one) { return one !== ""; });
    if (lines.length === 0) { return {}; }
    if (lines.length === 1 && /\.json$/.test(lines[0])) { return { listing: lines[0] }; }
    return { judges: lines };
  }

  function buildRequest() {
    pruneRows();
    var rows = rowsOf().map(function (tr) {
      var row = { key_variable: field(tr, "name").value, count_as_set: field(tr, "box").checked };
      var list = listOf(field(tr, "list").value);
      Object.keys(list).forEach(function (key) { row[key] = list[key]; });
      return row;
    });
    return { level: byId("accessLevel").value, as_of: byId("accessAsOf").value, rows: rows };
  }

  // The presence line of each row, from the letters the reach route sends: s, n or w for each row, in order.
  function showPresence(letters) {
    var L = A.labels;
    rowsOf().forEach(function (tr, i) {
      var letter = letters.charAt(i);
      var out = field(tr, "presence");
      var box = field(tr, "box");
      if (letter === "s") {
        out.textContent = fill(L.access_set, { variable: A.sent[i] });
        box.checked = false;
        box.disabled = true;
      } else if (letter === "n") {
        out.textContent = fill(L.access_not_set, { variable: A.sent[i] });
      } else if (letter === "w") {
        out.textContent = fill(L.access_counted, { row: i + 1 });
      } else {
        out.textContent = "";
      }
    });
  }

  function clearResult() {
    empty(byId("accessFormMsg"));
    empty(byId("accessResult"));
    empty(byId("accessJudgesHead"));
    empty(byId("accessJudgesBody"));
    byId("accessMcpkNote").textContent = "";
  }

  function showRefusal(res) {
    var msg = byId("accessFormMsg");
    var error = res.data && res.data.error ? res.data.error : null;
    if (error === null) { return; }
    line(msg, error.message);
    if (typeof error.detail === "string") { line(msg, error.detail); }
    if (typeof error.row === "number" && rowsOf()[error.row - 1]) { field(rowsOf()[error.row - 1], "name").value = ""; }
  }

  function drawJudges(doc) {
    head(byId("accessJudgesHead"), A.labels.access_judges_head);
    var body = byId("accessJudgesBody");
    doc.judges.forEach(function (judge) {
      var tr = make("tr");
      [judge.rank_within_order, judge.identity, judge.text].forEach(function (value) { tr.appendChild(make("td", value)); });
      body.appendChild(tr);
    });
  }

  // What the page shows of an answer: for a pause, its value and its detail; for a refusal document, its message and
  // its remedy line; for a reach document, its lines, each row's text, the judge table and the MCpk note, as given.
  function showDocument(doc) {
    var L = A.labels;
    var root = byId("accessResult");
    if (doc.pause !== undefined) {
      line(root, doc.pause);
      if (doc.detail !== undefined) { line(root, doc.detail); }
      return;
    }
    if (doc.scored === false) {
      line(root, doc.refusal.message);
      line(root, L.seat_remedy_prefix + doc.refusal.remedy);
      return;
    }
    doc.lines.concat(doc.rows).forEach(function (entry) {
      line(root, (entry.warning ? L.seat_warning_prefix : "") + entry.text);
    });
    drawJudges(doc);
    byId("accessMcpkNote").textContent = doc.mcpk_note;
  }

  function askReach() {
    if (!A.ready) { return; }
    clearResult();
    var request = buildRequest();
    A.sent = request.rows.map(function (row) { return row.key_variable; });
    call("POST", "/api/access/reach", request).then(function (res) {
      if (res.status !== 200 || !res.data) { showRefusal(res); return; }
      showPresence(res.presence || "");
      showDocument(res.data);
    });
  }

  function showState() {
    var show = byId("accessShow");
    show.disabled = true;
    if (A.ready && byId("accessLevel").value !== "") {
      show.disabled = false;
    }
  }

  function fillLevels(levels) {
    var select = byId("accessLevel");
    levels.forEach(function (text) {
      var option = make("option", "L" + text);
      option.value = text;
      select.appendChild(option);
    });
  }

  byId("accessAddRow").addEventListener("click", function () {
    if (A.labels === null || rowsOf().length === 0 || rowsOf().length >= MAX_ROWS) { return; }
    addRow("");
    if (rowsOf().length >= MAX_ROWS) { byId("accessAddRow").disabled = true; }
  });
  byId("accessLevel").addEventListener("change", showState);
  byId("accessShow").addEventListener("click", askReach);

  call("GET", "/api/config").then(function (res) {
    A.labels = res.data.labels;
    head(byId("accessRowsHead"), A.labels.access_rows_head);
    call("GET", "/api/access/status").then(function (st) {
      if (st.status !== 200 || !st.data) { return; }
      A.ready = st.data.reach_ready === true;
      fillLevels(st.data.levels);
      addRow(st.data.first_variable);
      A.sent = [st.data.first_variable];
      showPresence(st.data.first_set === true ? "s" : "n");
      if (st.data.reach_ready === true) {
        byId("accessWayOneNote").hidden = false;
        byId("accessWayNoneNote").hidden = false;
        byId("accessAsk").hidden = false;
        byId("accessShow").hidden = false;
        byId("accessPointer").hidden = false;
      } else {
        byId("accessNotReady").hidden = false;
        byId("accessWayNoneOff").hidden = false;
      }
      showState();
    });
  });
})();
