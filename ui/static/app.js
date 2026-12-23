// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 XLNC LLC
// XLNC AIM Deploy local app, early preview: page script written for this release.
// Text is placed with textContent only. The key is sent once and never kept in the page.
(function () {
  "use strict";

  var SAMPLE = "This is a placeholder sentence for the early preview. It is not a calibration text.";
  var MADE_UP_KEY = "made_up_key_not_real";
  var S = { screen: 0, cfg: null, keyOk: false, keySource: null, madeUp: false, level: null, judge: null, judges: [], picked: [], job: null, report: null, timer: null, live: false };

  function byId(id) { return document.getElementById(id); }
  function make(tag, text, cls) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }
  function empty(node) { while (node.firstChild) { node.removeChild(node.firstChild); } return node; }

  function call(method, path, body) {
    var opts = { method: method, cache: "no-store", headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = typeof body === "string" ? body : JSON.stringify(body);
    }
    return fetch(path, opts).then(function (resp) {
      return resp.text().then(function (text) {
        var data = null;
        try { data = JSON.parse(text); } catch (err) { data = null; }
        return { status: resp.status, data: data, text: text };
      }).then(function (res) {
        res.presence = resp.headers.get("X-AIM-Presence");
        return res;
      });
    }, function () {
      byId("pageMsg").textContent = "This page cannot reach the app. It may have stopped. Start it again, then reload this page.";
      return new Promise(function () {});
    });
  }
  window.aimCall = call;
  function message(res) {
    return res.data && res.data.error ? res.data.error.message : "Something went wrong. Nothing was sent.";
  }

  function fillText() {
    var b = S.cfg.brand, l = S.cfg.labels;
    document.title = b.page_title;
    Array.prototype.forEach.call(document.querySelectorAll("[data-brand]"), function (n) { n.textContent = b[n.getAttribute("data-brand")] || ""; });
    Array.prototype.forEach.call(document.querySelectorAll("[data-label]"), function (n) { n.textContent = l[n.getAttribute("data-label")] || ""; });
    S.live = !S.cfg.provider.mock;
    byId("providerNote").textContent = S.cfg.provider.mock ? l.provider_note_mock : l.provider_note_live;
    byId("sampleNote").textContent = "The sample is labeled: " + l.sample_label + ".";
    byId("readsNote").textContent = "Default " + S.cfg.limits.reads_default + ", up to " + S.cfg.limits.reads_max + ". Mock reads that fail are shown and counted toward the cap.";
    byId("h0").textContent = S.live ? "Live wizard: paste a Venice API key" : "Mock wizard: the key is not used";
    byId("keyScreenNote").hidden = !S.live;
    byId("pasteKeyLive").hidden = !(S.live && !S.cfg.key.key_present);
    byId("promptBox").hidden = !S.live;
    byId("demoToggle").checked = !S.live;
    byId("keyMadeUp").hidden = S.live;
  }

  function keyWords(st) {
    if (!st.key_present) {
      return "No key set";
    }
    if (st.source === "env") {
      return S.live ? ("Key found in the variable " + st.env_name + ".") : ("Key found in the variable " + st.env_name + ". This mock wizard sends it nowhere and does not test it.");
    }
    return S.madeUp ? "Made-up key set (this session)" : "Key held in memory (not tested)";
  }
  function showKey(st) {
    S.keyOk = !!st.key_present;
    S.keySource = st.key_present ? st.source : null;
    var out = byId("keyStatus");
    out.textContent = keyWords(st);
    out.className = st.key_present ? "ok" : "";
    refresh();
  }
  byId("envCheck").addEventListener("click", function () {
    call("POST", "/api/key/env", { name: byId("envName").value }).then(function (res) {
      if (res.status === 200) { showKey(res.data); } else { byId("keyStatus").textContent = message(res); byId("keyStatus").className = ""; refresh(); }
    });
  });
  byId("keyUse").addEventListener("click", function () {
    var box = byId("keyPaste");
    var typed = box.value;
    box.value = "";
    call("POST", "/api/key", { key: typed }).then(function (res) {
      typed = "";
      if (res.status === 200) { S.madeUp = false; showKey(res.data); } else { byId("keyStatus").textContent = message(res); byId("keyStatus").className = ""; refresh(); }
    });
  });
  byId("keyMadeUp").addEventListener("click", function () {
    byId("keyPaste").value = "";
    call("POST", "/api/key", { key: MADE_UP_KEY }).then(function (res) {
      if (res.status === 200) { S.madeUp = true; showKey(res.data); } else { byId("keyStatus").textContent = message(res); byId("keyStatus").className = ""; refresh(); }
    });
  });
  byId("keyForget").addEventListener("click", function () {
    var shownBefore = S.madeUp ? null : S.keySource;
    byId("keyPaste").value = "";
    call("POST", "/api/key/forget", {}).then(function (res) {
      S.judges = []; S.judge = null; S.madeUp = false;
      showKey(res.data);
      if (res.data.key_present) {
        var still = "The key in " + res.data.env_name + " is still available to this app. To remove it, unset that variable in your terminal and restart the app.";
        byId("keyStatus").textContent = shownBefore === "session" ? "Pasted key forgotten. " + still : still;
      }
    });
  });

  function choice(text, desc, checked, disabled) {
    var btn = make("button", null, "choice");
    btn.type = "button";
    btn.setAttribute("role", "radio");
    btn.setAttribute("aria-checked", String(checked));
    btn.appendChild(make("span", text));
    if (desc) { btn.appendChild(make("small", " " + desc)); }
    if (disabled) { btn.setAttribute("aria-disabled", "true"); }
    return btn;
  }
  function drawLevels() {
    var box = empty(byId("levelGrid"));
    S.cfg.levels.forEach(function (lv) {
      var btn = choice(lv.id, lv.selectable ? "" : S.cfg.refusals.L12_NOT_COVERED, S.level === lv.id, !lv.selectable);
      if (lv.selectable) { btn.addEventListener("click", function () { S.level = lv.id; S.picked = []; S.judge = null; drawLevels(); fetchJudges(); refresh(); }); }
      box.appendChild(btn);
    });
  }
  function drawJudges() {
    var box = empty(byId("judgeGrid"));
    byId("judgeCaption").textContent = S.live ? S.cfg.labels.reachable_live : S.cfg.labels.reachable;
    S.judges.forEach(function (j) {
      var on = S.live ? S.picked.indexOf(j.id) !== -1 : S.judge === j.id;
      var btn = choice(j.label, j.id + ", " + j.role, on, false);
      btn.addEventListener("click", function () {
        if (S.live) {
          var at = S.picked.indexOf(j.id);
          if (at === -1) { S.picked.push(j.id); } else { S.picked.splice(at, 1); }
          S.judge = S.picked[0] || null;
        } else {
          S.judge = j.id;
        }
        drawJudges();
        refresh();
      });
      box.appendChild(btn);
    });
  }
  function fetchJudges() {
    byId("judgeMsg").textContent = "";
    var path = "/api/judges";
    if (S.live && S.level) { path += "?level=" + encodeURIComponent(S.level); }
    call("GET", path).then(function (res) {
      if (res.status === 200) { S.judges = res.data.judges; } else { S.judges = []; byId("judgeMsg").textContent = message(res); }
      drawJudges();
      refresh();
    });
  }
  function severityNumber() {
    var v = byId("severity").value.trim();
    if (v === "" || !/^[+-]?(\d+\.?\d*|\.\d+)$/.test(v)) { return null; }
    return Number(v);
  }

  byId("useSample").addEventListener("click", function () { byId("ratedText").value = SAMPLE; refresh(); });
  byId("ratedText").addEventListener("input", refresh);
  byId("promptPath").addEventListener("input", refresh);
  byId("promptText").addEventListener("input", refresh);
  byId("demoToggle").addEventListener("change", function () {
    call("POST", "/api/mode", { demo: byId("demoToggle").checked }).then(function (res) {
      if (res.status !== 200) { byId("keyStatus").textContent = message(res); return; }
      call("GET", "/api/config").then(function (cfgRes) {
        S.cfg = cfgRes.data;
        fillText();
        showKey(S.cfg.key);
        refresh();
      });
    });
  });
  byId("severity").addEventListener("input", refresh);

  function drawReview() {
    var dl = empty(byId("reviewSummary"));
    var picked = S.judges.filter(function (j) { return j.id === S.judge; })[0];
    var judgeText = S.live ? (S.picked.join(", ") || "") : (picked ? picked.label : S.judge);
    [["Level", S.level], ["Judge", judgeText], ["Severity", S.live ? "calibrated seats" : (byId("severity").value + " (EXAMPLE SEVERITY, no sign applied)")]].forEach(function (pair) {
      dl.appendChild(make("dt", pair[0]));
      dl.appendChild(make("dd", pair[1]));
    });
    var entry = byId("reads").value.trim();
    if (entry !== "" && !/^[0-9]+$/.test(entry)) { byId("runMsg").textContent = ""; return; }
    var n = entry === "" ? S.cfg.limits.reads_default : parseInt(entry, 10);
    n = Math.min(Math.max(n, 1), S.cfg.limits.reads_max);
    byId("runMsg").textContent = S.live ? (n * Math.max(S.picked.length, 1) + " live reads will be made with your key.") : (n + " mock reads will be made. Nothing leaves this computer and nothing is billed.");
  }
  byId("reads").addEventListener("input", drawReview);

  function stopPolling() {
    if (S.timer) { clearTimeout(S.timer); S.timer = null; }
    byId("runBtn").disabled = false;
    byId("cancelBtn").hidden = true;
  }
  function poll() {
    call("GET", "/api/status?job=" + encodeURIComponent(S.job)).then(function (res) {
      if (res.status !== 200) { byId("runMsg").textContent = message(res); stopPolling(); return; }
      var s = res.data;
      byId("progress").value = s.calls_made;
      byId("progressText").textContent = "Reads made: " + s.calls_made + " of " + s.reads_requested + ". Usable: " + s.reads_ok + ". Failed: " + s.reads_failed + ".";
      if (s.status === "done") { stopPolling(); S.report = s.report; go(4); }
      else if (s.status === "canceled") { byId("runMsg").textContent = "Run canceled after " + s.calls_made + " mock reads. Nothing left this computer."; stopPolling(); }
      else if (s.status === "failed") { byId("runMsg").textContent = s.error || "The run stopped before it finished."; stopPolling(); }
      else { S.timer = setTimeout(poll, 400); }
    });
  }
  byId("runBtn").addEventListener("click", function () {
    var reads = byId("reads").value.trim();
    var body = { level: S.level, judge: S.judge, severity: severityNumber(), text: byId("ratedText").value };
    if (S.live) {
      body.judges = S.picked.slice();
      body.prompt_path = byId("promptPath").value;
      body.prompt = byId("promptText").value;
    }
    if (reads !== "") { body.reads = reads; }
    var certainty = byId("certainty").value;
    if (certainty) { body.certainty = certainty; }
    var maxDollars = byId("maxDollars").value.trim();
    if (maxDollars !== "") { body.max_dollars = maxDollars; }
    var costTable = byId("costTable").value.trim();
    if (costTable !== "") { body.cost_table = costTable; }
    var maxSeconds = byId("maxSeconds").value.trim();
    if (maxSeconds !== "") { body.max_seconds = maxSeconds; }
    byId("runBtn").disabled = true;
    call("POST", "/api/run", body).then(function (res) {
      if (res.status !== 200) { byId("runMsg").textContent = message(res); byId("runBtn").disabled = false; return; }
      S.job = res.data.job;
      byId("runMsg").textContent = res.data.calls_note;
      byId("progress").max = res.data.reads_requested;
      byId("progress").value = 0;
      byId("progressBox").hidden = false;
      byId("cancelBtn").hidden = false;
      poll();
    });
  });
  byId("cancelBtn").addEventListener("click", function () { if (S.job) { call("POST", "/api/cancel", { job: S.job }); } });

  function line(parent, text, cls) { parent.appendChild(make("p", text, cls)); }
  function drawReport() {
    var r = S.report, root = empty(byId("report"));
    var head = make("div");
    line(head, "AIM Deploy local app.", "warnline");
    line(head, r.labels.stub, "warnline");
    line(head, r.labels.scoring_placeholder, "warnline");
    if (!S.live) { line(head, r.labels.example_severity, "warnline"); }
    root.appendChild(head);
    var sc = r.score, box = make("div");
    var value;
    if (S.live) {
      var doc = sc.document || {};
      value = doc.scored ? String((doc.location !== undefined ? doc.location : (doc.theta !== undefined ? doc.theta : ""))) : "No calibrated score";
      line(box, "Calibrated seat score: " + value, "scorevalue");
      if (doc.block_lines) { doc.block_lines.forEach(function (t) { line(box, t); }); }
    } else {
    if (sc.location === null) {
      value = sc.state === "EXTREME" ? "No location (all reads gave the same category)" : "No location (no usable reads)";
    } else {
      value = String(sc.location);
    }
    line(box, "Placeholder score (not a result): " + value, "scorevalue");
    line(box, "Standard error: " + (sc.standard_error === null ? "not available" : String(sc.standard_error)) + " (placeholder)");
    }
    line(box, r.labels.se_note);
    line(box, r.labels.stop_status);
    line(box, r.level_claim.label);
    line(box, r.level_claim.message);
    root.appendChild(box);
    var rd = make("div");
    line(rd, "Reads requested: " + r.reads.requested + (r.reads.clamped ? " (limited to the cap of " + r.reads.cap + ")" : "") + ". Calls made: " + r.reads.calls_made + ". Usable: " + r.reads.ok + ". Failed: " + r.reads.failed + ".");
    line(rd, r.reads.note);
    if (r.adaptive_stop) {
      line(rd, "Stop reason: " + r.adaptive_stop.stop_reason + ". Decision status: " + r.adaptive_stop.decision_status + ".");
    }
    if (r.cost_note) { line(rd, r.cost_note); }
    if (!S.live && r.dollars_simulated) { line(rd, "Simulated dollar cost: " + String(r.dollars_counted) + "."); }
    line(rd, r.labels.one_judge);
    root.appendChild(rd);
    var lb = make("div");
    [r.labels.trial, r.labels.coverage, r.labels.l12_state, r.labels.plug_in, r.labels.picker].forEach(function (t) { line(lb, t); });
    root.appendChild(lb);
    line(root, "Level " + r.level + ", judge " + r.judge + ", severity " + r.severity_entered + ". " + r.severity_sign);
  }
  byId("saveReport").addEventListener("click", function () {
    var blob = new Blob([JSON.stringify(S.report, null, 2)], { type: "application/json" });
    var a = make("a");
    a.href = URL.createObjectURL(blob);
    a.download = "aim-deploy-preview-report.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  });

  function ready() {
    if (S.screen === 0) { return S.keyOk; }
    if (S.screen === 1) { return S.live ? (!!S.level && S.picked.length > 0) : (!!S.level && !!S.judge && severityNumber() !== null); }
    if (S.screen === 2) { return byId("ratedText").value.trim().length > 0; }
    return false;
  }
  function notReadyWords() {
    if (S.screen === 0) { return S.live ? S.cfg.labels.paste_key_live : "Set a key to continue. A made-up key works: this wizard is a mock."; }
    if (S.screen === 1) { return "Pick a level, a judge and a severity to continue."; }
    if (S.screen === 2) { return "Add a text to continue."; }
    return "";
  }
  function refresh() {
    Array.prototype.forEach.call(document.querySelectorAll(".screen"), function (s) { s.hidden = Number(s.getAttribute("data-screen")) !== S.screen; });
    Array.prototype.forEach.call(document.querySelectorAll("#steps li"), function (li) {
      var on = Number(li.getAttribute("data-step")) === S.screen;
      li.className = on ? "on" : "";
      if (on) { li.setAttribute("aria-current", "step"); } else { li.removeAttribute("aria-current"); }
    });
    byId("back").disabled = S.screen === 0 || S.screen === 4;
    byId("next").hidden = S.screen >= 3;
    byId("next").disabled = !ready();
    byId("nextWhy").textContent = byId("next").disabled && !byId("next").hidden ? notReadyWords() : "";
  }
  function go(n) {
    S.screen = Math.max(0, Math.min(4, n));
    if (S.screen === 1) { drawLevels(); fetchJudges(); }
    if (S.screen === 3) { drawReview(); }
    if (S.screen === 4) { drawReport(); }
    refresh();
    window.scrollTo(0, 0);
    var h = document.querySelector('.screen[data-screen="' + S.screen + '"] h1');
    if (h) { h.tabIndex = -1; h.focus(); }
  }
  byId("next").addEventListener("click", function () { go(S.screen + 1); });
  byId("back").addEventListener("click", function () { go(S.screen - 1); });

  call("GET", "/api/config").then(function (res) {
    S.cfg = res.data;
    fillText();
    showKey(S.cfg.key);
    refresh();
  });
})();
