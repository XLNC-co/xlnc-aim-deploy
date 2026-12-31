// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 XLNC LLC
// XLNC AIM Deploy local app: the seat scorer panel. Every request goes through the request helper of app.js.
// Text is placed with textContent only. The page holds no example ratings and no sentence of the scorer: it shows the
// labels of this app and the scorer's own documents as given, and branches on scored and refusal.kind only.
(function () {
  "use strict";

  var call = window.aimCall;
  var P = { ready: false, labels: null, schema: null, level: null, saved: null };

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
  function errorText(res) { return res.data && res.data.error ? res.data.error.message : ""; }
  function positionWords(list) {
    if (list.length === 1) { return String(list[0]); }
    return list.slice(0, -1).join(", ") + " and " + list[list.length - 1];
  }

  // The lines of a scorer document: the warning lines above block_lines for a result; the message and the remedy line
  // for a refusal.
  function documentLines(doc) {
    var L = P.labels;
    if (doc.scored === true) {
      return doc.warnings.map(function (w) { return L.seat_warning_prefix + w.text; }).concat(doc.block_lines);
    }
    return [doc.refusal.message, L.seat_remedy_prefix + doc.refusal.remedy];
  }

  function showLimits(box) {
    call("GET", "/api/seats/limits").then(function (res) {
      empty(box);
      if (res.status === 200) {
        res.data.lines.forEach(function (text) { line(box, text); });
      } else if (res.status === 404) {
        line(box, P.labels.seat_limits_missing);
      }
    });
  }

  // What this page copies and saves: the scorer's document as it was given, beside where its ratings came from.
  function suppliedResult(text) {
    return "{\"ratings_source\": \"supplied\", \"seat_result\": " + text + "}";
  }

  function saveResult() {
    var blob = new Blob([P.saved], { type: "application/json" });
    var a = make("a");
    a.href = URL.createObjectURL(blob);
    a.download = "aim-deploy-seat-result.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  }
  function copyResult() {
    if (navigator.clipboard) { navigator.clipboard.writeText(P.saved); }
  }
  function resultControls(root) {
    var names = parts(P.labels.seat_result_controls);
    var bar = make("p");
    var box = make("div");
    [[names[0], copyResult], [names[1], saveResult], [names[2], function () { showLimits(box); }]].forEach(function (pair) {
      var button = make("button", pair[0]);
      button.type = "button";
      button.addEventListener("click", pair[1]);
      bar.appendChild(button);
      bar.appendChild(document.createTextNode(" "));
    });
    root.appendChild(bar);
    root.appendChild(box);
  }

  function showDocument(res, note) {
    var root = empty(byId("seatResult"));
    var doc = res.data;
    if (res.status !== 200 || !doc || typeof doc.scored !== "boolean") {
      line(root, errorText(res));
      return;
    }
    P.saved = suppliedResult(res.text);
    if (note) { line(root, note); }
    if (doc.calibration_age && doc.calibration_age.notice) {
      var banner = make("p", doc.calibration_age.notice, "calibration-age-notice freshness-stale");
      banner.setAttribute("role", "status");
      root.appendChild(banner);
    }
    documentLines(doc).forEach(function (text) { line(root, text); });
    if (doc.scored === true) {
      line(root, P.labels.seat_copy_note);
    } else if (doc.refusal.kind === "environment") {
      line(root, P.labels.seat_python_hint);
    }
    resultControls(root);
  }

  function readRatings() {
    var out = [];
    byId("seatRatings").value.split("\n").forEach(function (row) {
      if (row === "") { return; }
      var cut = row.lastIndexOf(",");
      var identity = cut < 0 ? row : row.slice(0, cut);
      var rest = cut < 0 ? "" : row.slice(cut + 1);
      out.push({ identity: identity, category: /^[0-9]+$/.test(rest) ? Number(rest) : rest });
    });
    return out;
  }
  function orderText(ratings, level, schema) {
    return JSON.stringify({ schema: schema, level: level, ratings: ratings });
  }

  function scoreText(text, note) {
    if (!P.ready) { return; }
    call("POST", "/api/seats/score", text).then(function (res) { showDocument(res, note); });
  }

  function showCheck(doc, ratings, level, schema) {
    var root = empty(byId("seatResult"));
    var L = P.labels;
    line(root, doc.summary);
    doc.ratings.forEach(function (entry) {
      line(root, entry.position + " " + entry.identity + " passes_checks=" + entry.passes_checks);
      if (entry.refusal !== null) {
        line(root, entry.refusal.message);
        line(root, L.seat_remedy_prefix + entry.refusal.remedy);
      }
    });
    doc.order_checks.forEach(function (refusal) {
      line(root, refusal.message);
      line(root, L.seat_remedy_prefix + refusal.remedy);
    });
    line(root, doc.note);
    if (doc.n_passing > 0) {
      var kept = [], left = [];
      doc.ratings.forEach(function (entry) {
        if (entry.passes_checks === true) { kept.push(ratings[entry.position - 1]); } else { left.push(entry.position); }
      });
      var note = fill(L.seat_left_out_note, { left: doc.n_failing, total: doc.n_ratings, positions: positionWords(left), kept: doc.n_passing });
      var button = make("button", fill(L.seat_score_passing, { count: doc.n_passing }));
      button.type = "button";
      button.addEventListener("click", function () {
        if (kept.length === 0) { return; }
        scoreText(orderText(kept, level, schema), note);
      });
      root.appendChild(make("p")).appendChild(button);
    }
  }

  function checkRatings() {
    if (!P.ready) { return; }
    var root = empty(byId("seatResult"));
    if (P.schema === null) { if (P.level === null) { line(root, P.labels.seat_choose_level); } return; }
    var level = P.level, schema = P.schema;
    var ratings = readRatings();
    var text = orderText(ratings, level, schema);
    call("POST", "/api/seats/check", text).then(function (res) {
      var doc = res.data;
      if (res.status !== 200 || !doc || !("would_be_refused" in doc)) { showDocument(res, null); return; }
      if (doc.n_failing === 0) { scoreText(text, null); return; }
      showCheck(doc, ratings, level, schema);
    });
  }

  function drawTable(doc) {
    var L = P.labels;
    var head = byId("seatTableHead");
    parts(L.seat_table_head).forEach(function (text) {
      var th = make("th", text);
      th.scope = "col";
      head.appendChild(th);
    });
    var body = byId("seatTableBody");
    var used = {};
    doc.seats.forEach(function (seat) {
      var tr = make("tr");
      [seat.identity, seat.rank_within_order, seat.mcpk, seat.mcpk_se, seat.tags.join(" "),
        seat.seat_se === null ? L.seat_no_se : seat.seat_scoring,
        seat.not_pickable_after_utc === null ? "" : seat.not_pickable_after_utc].forEach(function (value) {
        tr.appendChild(make("td", value));
      });
      body.appendChild(tr);
      seat.tags.forEach(function (tag) { used[tag] = true; });
    });
    byId("seatMcpkNote").textContent = doc.mcpk_note;
    var glosses = byId("seatTagGlosses");
    Object.keys(doc.tag_glosses).sort().forEach(function (tag) {
      if (used[tag]) { glosses.appendChild(make("li", doc.tag_glosses[tag])); }
    });
  }

  function loadLevel() {
    var value = byId("seatLevel").value;
    var level = Number(value);
    P.level = level;
    P.schema = null;
    byId("seatChoose").hidden = true;
    var msg = empty(byId("seatListMsg"));
    empty(byId("seatTableHead"));
    empty(byId("seatTableBody"));
    empty(byId("seatTagGlosses"));
    byId("seatMcpkNote").textContent = "";
    call("GET", "/api/seats?level=" + encodeURIComponent(value)).then(function (res) {
      if (P.level !== level) { return; }
      var doc = res.data;
      if (res.status !== 200 || !doc) { line(msg, errorText(res)); return; }
      if (doc.scored === false) {
        documentLines(doc).forEach(function (text) { line(msg, text); });
        return;
      }
      P.schema = doc.order_schema;
      var noticeBox = byId("seatCalibrationNotice");
      if (noticeBox) {
        if (doc.calibration_age && doc.calibration_age.notice) {
          noticeBox.hidden = false;
          noticeBox.textContent = doc.calibration_age.notice;
          noticeBox.className = "calibration-age-notice freshness-stale";
        } else {
          noticeBox.hidden = true;
          noticeBox.textContent = "";
        }
      }
      drawTable(doc);
    });
  }

  function loadExample() {
    if (P.level === null) { line(empty(byId("seatResult")), P.labels.seat_choose_level); return; }
    call("GET", "/api/seats/example?level=" + P.level).then(function (res) {
      if (res.status !== 200 || !res.data) { line(empty(byId("seatResult")), errorText(res)); return; }
      byId("seatRatings").value = res.data.ratings.map(function (r) { return r.identity + "," + r.category; }).join("\n");
    });
  }


  function syncSeatLevels(packInfo) {
    var sel = byId("seatLevel");
    if (!sel || !packInfo || !Array.isArray(packInfo.levels) || !packInfo.levels.length) { return; }
    var prev = sel.value;
    empty(sel);
    packInfo.levels.forEach(function (lv) {
      var n = typeof lv === "number" ? lv : Number(String(lv).replace(/^L/i, ""));
      if (!isFinite(n)) { return; }
      var opt = document.createElement("option");
      opt.value = String(n);
      opt.textContent = "L" + n;
      sel.appendChild(opt);
    });
    if (prev && Array.prototype.some.call(sel.options, function (o) { return o.value === prev; })) {
      sel.value = prev;
      loadLevel();
    } else {
      sel.selectedIndex = -1;
      P.level = null;
      empty(byId("seatTableHead"));
      empty(byId("seatTableBody"));
      empty(byId("seatTagGlosses"));
      byId("seatMcpkNote").textContent = "";
    }
  }

  document.addEventListener("aim:packchange", function (ev) {
    syncSeatLevels(ev && ev.detail ? ev.detail : null);
  });
  if (typeof window.aimActivePack === "function") {
    syncSeatLevels(window.aimActivePack());
  }

  byId("seatLevel").selectedIndex = -1;
  byId("seatLevel").addEventListener("change", loadLevel);
  byId("seatExample").addEventListener("click", loadExample);
  byId("seatScore").addEventListener("click", checkRatings);
  byId("seatLimitsLead").addEventListener("click", function () { showLimits(byId("seatLimitsLeadText")); });

  call("GET", "/api/config").then(function (res) {
    P.labels = res.data.labels;
    byId("seatLimitsLead").textContent = parts(P.labels.seat_result_controls)[2];
    byId("seatStatus").textContent = P.labels.seat_looking;
    call("GET", "/api/seats/status").then(function (st) {
      if (st.status === 200 && st.data && st.data.scoring_ready === true) {
        P.ready = true;
        byId("seatScore").disabled = false;
        byId("seatStatus").textContent = P.labels.seat_ready;
      } else {
        byId("seatStatus").textContent = P.labels.seat_off;
      }
    });
  });
})();
