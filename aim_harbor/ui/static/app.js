// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 XLNC LLC
/* AIM Deploy local demo page script.
   Rules: no browser storage of any kind, no cookies, no external requests (CSP connect-src 'self'). The API key is read
   from the password field, POSTed once to this local app, and the field is cleared at once; it is never kept here.
   Results are HTML rendered and escaped by the local server (aim_harbor/ui/render.py); errors show as errors. */
(function () {
  "use strict";
  var state = { step: 0, mode: null, setup: null, recorded: false, polling: null };
  var APP_GONE = "This page cannot reach the app. It may have stopped. Start it again, then reload this page.";
  var KEY_CLEARED = "The provider changed, so the key you set for the previous provider was cleared.";
  var RATINGS_HELD = "(ratings held)";
  var NO_RATINGS = "(no ratings: shows an error)";

  // Small DOM helpers: look up by id, build a text-only node, empty a node.
  function byId(id) {
    return document.getElementById(id);
  }
  function make(tagName, className, textContent) {
    var node = document.createElement(tagName);
    if (className) { node.setAttribute("class", className); }
    if (textContent !== null && textContent !== undefined) { node.appendChild(document.createTextNode(String(textContent))); }
    return node;
  }
  function wipe(node) {
    node.textContent = "";
  }

  function api(method, path, body) {
    var opt = { method: method, headers: {}, credentials: "same-origin", cache: "no-store" };
    if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    return fetch(path, opt).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, data: j }; },
        function () { return { ok: false, status: r.status, data: { error: { type: "BadResponse", message: "HTTP " + r.status } } }; });
    }, function () { return { ok: false, status: 0, data: { error: { type: "NetworkError", message: APP_GONE } } }; });
  }

  function errBox(error, what) {
    var d = make("div", "err"); d.setAttribute("role", "alert");
    d.appendChild(make("strong", null, (what || "Error") + ": error"));
    d.appendChild(make("span", "err-type", (error && error.type) || "Error"));
    d.appendChild(make("span", "err-msg", (error && error.message) || ""));
    return d;
  }
  function say(target, text, isErr) {
    var n = byId(target); wipe(n);
    if (isErr) n.appendChild(errBox(text, "Setup")); else n.textContent = text || "";
  }

  // ------------------------------------------------------------------ navigation (wizard order is also enforced server side)
  function canContinue() {
    var s = state.setup || {};
    if (state.step === 1) return !!s.provider;
    if (state.step === 2) return !!s.ready;
    if (state.step === 3) return !!state.mode;
    return false;
  }
  function update() {
    var screens = document.querySelectorAll("section[data-screen]");
    Array.prototype.forEach.call(screens, function (sc) {
      sc.hidden = String(sc.getAttribute("data-screen")) !== String(state.recorded ? "rec" : state.step);
    });
    Array.prototype.forEach.call(document.querySelectorAll("#steps li"), function (li) {
      var n = Number(li.getAttribute("data-step"));
      li.className = (!state.recorded && n === state.step) ? "on" : (!state.recorded && n < state.step ? "done" : "");
      if (!state.recorded && n === state.step) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
    });
    byId("steps").hidden = state.recorded || state.step === 0;
    byId("recBanner").hidden = !state.recorded;
    byId("back").disabled = state.step === 0 && !state.recorded;
    var showNext = !state.recorded && state.step >= 1 && state.step <= 3;
    byId("next").hidden = !showNext;
    byId("next").disabled = !canContinue();
  }
  function go(step) {
    state.step = Math.max(0, Math.min(5, step));
    if (state.step === 2) renderKey();
    if (state.step === 4) prepareRun();
    update();
    window.scrollTo(0, 0);
    var h = byId(state.recorded ? "hrec" : "h" + state.step);
    if (h) { h.tabIndex = -1; h.focus(); }
  }

  function refreshState() {
    return api("GET", "/api/state").then(function (r) { if (r.ok) state.setup = r.data.setup; update(); return r; });
  }

  // ------------------------------------------------------------------ step 1: provider
  function chooseProvider() {
    var sel = document.querySelector('input[name="provider"]:checked');
    if (!sel) return;
    byId("baseUrlField").hidden = sel.value !== "openai_compatible";
    if (sel.value === "openai_compatible" && !byId("baseUrl").value.trim()) { say("providerMsg", "Enter the base URL."); state.setup = Object.assign({}, state.setup, { provider: null }); update(); return; }
    var body = { kind: sel.value };
    if (sel.value === "openai_compatible") body.base_url = byId("baseUrl").value.trim();
    var keyWasSet = !!(state.setup && state.setup.key_set);
    api("POST", "/api/setup/provider", body).then(function (r) {
      byId("keyClearedMsg").textContent = "";
      if (!r.ok) { state.setup = Object.assign({}, state.setup, { provider: null }); say("providerMsg", r.data.error, true); update(); return; }
      state.setup = r.data.setup;
      say("providerMsg", "Provider set: " + state.setup.provider_label + (state.setup.base_url ? " (" + state.setup.base_url + ")" : ""));
      if (keyWasSet && !state.setup.key_set) { byId("keyClearedMsg").textContent = KEY_CLEARED; }
      update();
    });
  }

  // ------------------------------------------------------------------ step 2: key
  function renderKey() {
    var s = state.setup || {};
    byId("keyForm").hidden = !s.needs_key;
    byId("keyIntro").textContent = s.needs_key
      ? "The key is sent once to this local app and held in its memory only. It is never written to a file, a log, a cookie or browser storage, and it is never shown again. Closing the app forgets it."
      : "Fake judges run offline and need no key. Nothing is sent anywhere and nothing is spent.";
    var ks = byId("keyState");
    ks.textContent = s.key_set ? "Key set" : (s.needs_key ? "No key set" : "No key needed");
    ks.className = "keystate" + (s.key_set || !s.needs_key ? "" : " off");
    byId("keyForget").hidden = !s.needs_key;
    byId("keyUse").hidden = !s.needs_key;
  }
  function saveKey() {
    var inp = byId("keyInput");
    var v = inp.value;
    inp.value = "";            // never kept in the page
    if (!v) { say("keyMsg", { type: "BadKey", message: "Paste a key first." }, true); return; }
    api("POST", "/api/setup/key", { key: v }).then(function (r) {
      v = null;
      if (!r.ok) { say("keyMsg", r.data.error, true); return; }
      state.setup = r.data.setup; say("keyMsg", ""); renderKey(); update();
    });
  }
  function forgetKey() {
    byId("keyInput").value = "";
    api("POST", "/api/setup/forget", {}).then(function (r) {
      if (r.ok) { state.setup = r.data.setup; say("keyMsg", "Keys forgotten."); renderKey(); update(); }
      else if (r.status === 0) { say("keyMsg", APP_GONE); }
    });
  }

  // ------------------------------------------------------------------ step 3: mode
  function chooseMode(m) {
    state.mode = m;
    Array.prototype.forEach.call(document.querySelectorAll("[data-mode]"), function (b) {
      b.setAttribute("aria-checked", String(b.getAttribute("data-mode") === m));
    });
    update();
  }

  // ------------------------------------------------------------------ step 4: run
  function fillSelect(sel, items, label, empty) {
    wipe(sel);
    if (!items.length) { var o = make("option", null, empty); o.value = ""; sel.appendChild(o); sel.disabled = true; return; }
    sel.disabled = false;
    items.forEach(function (it) { var o = make("option", null, label(it)); o.value = it.id; sel.appendChild(o); });
  }
  function prepareRun() {
    byId("runAim").hidden = state.mode !== "aim";
    byId("runHarbor").hidden = state.mode !== "harbor";
    wipe(byId("runMsg"));
    if (state.mode === "aim") {
      api("GET", "/api/fixture_texts").then(function (r) {
        state.fixtures = (r.data && r.data.texts) || [];
        var sel = byId("fixtureSel");
        fillSelect(sel, state.fixtures, function (t) { return t.id + " " + (t.ratings_held === true ? RATINGS_HELD : NO_RATINGS); }, r.status === 0 ? "" : "No fixture texts found");
        if (r.status === 0) { say("runMsg", APP_GONE); }
        if (state.fixtures.length) {
          var o = make("option", null, "(choose a fixture text)"); o.value = ""; sel.insertBefore(o, sel.firstChild); sel.value = "";
        }
      });
    }
    if (state.mode === "harbor") {
      api("GET", "/api/harbor/tasks").then(function (r) {
        fillSelect(byId("taskSel"), (r.data && r.data.tasks) || [], function (t) { return t.id + (t.kind === "dataset" ? " (dataset, " + t.n_tasks + " tasks)" : " (task)"); }, r.status === 0 ? "" : "No tasks found in harbor/datasets");
        if (r.status === 0) { say("runMsg", APP_GONE); }
      });
      api("GET", "/api/harbor/jobs").then(function (r) {
        var jobs = (r.data && r.data.jobs) || [];
        var lab = function (j) { return j.id + (j.finished ? "" : " (not finished)"); };
        fillSelect(byId("jobSel"), jobs, lab, r.status === 0 ? "" : "No saved jobs yet");
        fillSelect(byId("importSel"), jobs, lab, r.status === 0 ? "" : "No saved jobs yet");
        if (r.status === 0) { say("runMsg", APP_GONE); }
      });
    }
  }
  function startRun(path, body) {
    var msg = byId("runMsg"); wipe(msg);
    api("POST", path, body).then(function (r) {
      if (!r.ok) { msg.appendChild(errBox(r.data.error, "Run")); return; }
      go(5);
      var box = byId("resultBox"); wipe(box);
      box.appendChild(make("p", "progress", "Running. This page checks every second; you can leave it open."));
      poll(r.data.job);
    });
  }
  function poll(id) {
    if (state.polling) clearTimeout(state.polling);
    api("GET", "/api/jobs/" + encodeURIComponent(id)).then(function (r) {
      var box = byId("resultBox");
      if (!r.ok) { wipe(box); box.appendChild(errBox(r.data.error, "Run")); return; }
      if (r.data.status !== "done") {
        wipe(box); box.appendChild(make("p", "progress", "Running (" + r.data.elapsed_s + " s). This page checks every second."));
        state.polling = setTimeout(function () { poll(id); }, 1000);
        return;
      }
      wipe(box);
      box.innerHTML = r.data.html;   // rendered and escaped by the local server (render.py)
    });
  }
  function readFile(f) {
    if (!f) return;
    if (f.size > 2 * 1024 * 1024) { say("fileMsg", { type: "TooLarge", message: "The file is larger than 2 MB." }, true); return; }
    var fr = new FileReader();
    fr.onload = function () { byId("workText").value = String(fr.result || ""); say("fileMsg", "Loaded " + f.name + " (" + f.size + " bytes). It was read in this page."); state.fileName = f.name; };
    fr.onerror = function () { say("fileMsg", { type: "ReadError", message: "The file could not be read." }, true); };
    fr.readAsText(f);
  }

  // ------------------------------------------------------------------ recorded
  function startRecorded() {
    state.recorded = true; update();
    var h = byId("hrec"); h.tabIndex = -1; h.focus();
    api("GET", "/api/recorded").then(function (r) {
      var tabs = byId("recTabs"); wipe(tabs);
      if (!r.ok) { byId("recResult").appendChild(errBox(r.data.error, "Recorded examples")); return; }
      // The recorded seat examples come after the release 1 examples; each has a title and a summary only.
      var exs = r.data.examples.concat(r.data.seat_examples || []);
      exs.forEach(function (ex, i) {
        var b = make("button", "tab", (ex.id ? "Text " + ex.id : ex.title) + " (RECORDED EXAMPLE)");
        b.type = "button"; b.setAttribute("role", "tab");
        b.addEventListener("click", function () { showRecorded(exs, i); });
        tabs.appendChild(b);
      });
      if (exs.length) showRecorded(exs, 0);
    });
  }
  function showRecorded(exs, i) {
    var ex = exs[i];
    Array.prototype.forEach.call(byId("recTabs").children, function (b, j) { b.setAttribute("aria-selected", String(j === i)); });
    byId("recTitle").textContent = ex.title + " (RECORDED EXAMPLE)";
    byId("recText").textContent = ex.text || "";
    // A recorded seat example carries no text: its text lines are hidden rather than shown empty.
    byId("recText").hidden = !ex.text; byId("recText").previousElementSibling.hidden = !ex.text;
    byId("recSrc").textContent = (ex.source_note || "") + (ex.performer ? " Performer: " + ex.performer + "." : "");
    byId("recResult").innerHTML = ex.html;   // server-rendered; carries the RECORDED EXAMPLE label
  }

  // ------------------------------------------------------------------ wiring
  byId("startLive").addEventListener("click", function () { state.recorded = false; go(1); });
  byId("startRecorded").addEventListener("click", startRecorded);
  byId("next").addEventListener("click", function () { if (canContinue()) go(state.step + 1); });
  byId("back").addEventListener("click", function () {
    if (state.recorded) { state.recorded = false; go(0); return; }
    go(state.step === 5 ? 4 : state.step - 1);
  });
  Array.prototype.forEach.call(document.querySelectorAll('input[name="provider"]'), function (r) { r.addEventListener("change", chooseProvider); });
  byId("baseUrl").addEventListener("change", chooseProvider);
  byId("keySave").addEventListener("click", saveKey);
  byId("keyInput").addEventListener("keydown", function (e) { if (e.key === "Enter") saveKey(); });
  byId("keyForget").addEventListener("click", forgetKey);
  Array.prototype.forEach.call(document.querySelectorAll("[data-mode]"), function (b) {
    b.addEventListener("click", function () { chooseMode(b.getAttribute("data-mode")); });
  });
  byId("fixtureSel").addEventListener("change", function () {
    var id = byId("fixtureSel").value;
    (state.fixtures || []).forEach(function (t) {
      if (t.id === id) {
        byId("workText").value = t.text; state.fileName = "fixture:" + t.id;
        var perf = byId("perfKind"); perf.value = "ai";
        byId("fileMsg").textContent = "Loaded fixture " + t.id + ". The performer was set to " + perf.options[perf.selectedIndex].text + ".";
      }
    });
  });
  byId("workFile").addEventListener("change", function (e) { readFile(e.target.files[0]); });
  // Judge severities: the published table's scoring rows r3 (default), the Cal-2027.01 seats at a level the server lists, or one value the user enters for each judge.
  function sevSource() {
    var r = document.querySelector('input[name="sevSource"]:checked');
    return r ? r.value : "published";
  }
  function showSevRows() {
    var lvl = byId("sevLevel").value, body = byId("sevRows"); wipe(body);
    (state.sevTable ? state.sevTable.rows : []).forEach(function (row) {
      var tr = make("tr", row.level === lvl ? "on" : null);
      [row.judge, row.level, row.severity, row.standard_error].forEach(function (v, i) {
        tr.appendChild(make("td", i === 0 ? "mono" : null, v));
      });
      body.appendChild(tr);
    });
  }
  function toggleSev() {
    var src = sevSource();
    byId("judgeSeverity").disabled = src !== "entered"; byId("sevLevel").disabled = src !== "published";
    byId("seatLevel").disabled = src !== "seats";
  }
  // The seat levels come from the server (seat_levels, read from the release); none is typed in this page.
  function fillSeatLevels(levels) {
    var sel = byId("seatLevel"); wipe(sel);
    (levels || []).forEach(function (v) { var o = make("option", null, "L" + v); o.value = String(v); sel.appendChild(o); });
  }
  api("GET", "/api/severity_table").then(function (r) {
    if (!r.ok) { byId("sevTableNote").appendChild(errBox(r.data.error, "Published judge severities")); return; }
    state.sevTable = r.data;
    fillSeatLevels(r.data.seat_levels);
    byId("sevUnits").textContent = "Units: " + r.data.units + ".";
    byId("sevTableNote").textContent = r.data.note;
    showSevRows();
  });
  byId("sevLevel").addEventListener("change", showSevRows);
  Array.prototype.forEach.call(document.querySelectorAll('input[name="sevSource"]'), function (r) { r.addEventListener("change", toggleSev); });
  toggleSev();
  byId("runText").addEventListener("click", function () {
    var body = { text: byId("workText").value, performer_kind: byId("perfKind").value, performer: byId("perfName").value, source_name: state.fileName || "" };
    if (sevSource() === "published") { body.severity_source = "published"; body.severity_level = byId("sevLevel").value; }
    else if (sevSource() === "seats") { body.severity_source = "seats"; body.seat_level = Number(byId("seatLevel").value); }
    else { body.severity = byId("judgeSeverity").value; }
    startRun("/api/run/text", body);
  });
  byId("runTask").addEventListener("click", function () { startRun("/api/harbor/run", { task: byId("taskSel").value, agent: "oracle" }); });
  byId("runRegrade").addEventListener("click", function () { startRun("/api/harbor/regrade", { job: byId("jobSel").value }); });
  byId("runImport").addEventListener("click", function () {
    var p = byId("importPath").value.trim();
    startRun("/api/harbor/import", p ? { path: p } : { job: byId("importSel").value });
  });
  byId("again").addEventListener("click", function () { go(4); });

  refreshState().then(function () { go(0); });
})();
