// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 XLNC LLC
// Optional anonymous "first score completed" count. Off by default. The question is asked once, with two equal
// buttons, and No has the keyboard focus. Closing the question or pressing Escape counts as No.
(function () {
  "use strict";

  function byId(id) { return document.getElementById(id); }
  var call = window.aimCall;
  var dialog = window.aimDialog;
  var box = byId("telemetryAsk");
  if (!call || !dialog || !box) { return; }
  var noBtn = byId("telemetryNo");
  var yesBtn = byId("telemetryYes");
  var statusLine = byId("telemetryStatus");
  var onBtn = byId("telemetryTurnOn");
  var offBtn = byId("telemetryTurnOff");

  function show(state) {
    if (!statusLine) { return; }
    var text = state.enabled ? "The anonymous count is on." : "The anonymous count is off.";
    if (state.kept_off_by) { text = "The anonymous count is off, because the environment keeps it off."; }
    if (state.sent) { text += " It was sent once."; } else { text += " It has not been sent."; }
    statusLine.textContent = text;
    if (onBtn) { onBtn.disabled = state.answer === "yes"; }
    if (offBtn) { offBtn.disabled = state.answer === "no"; }
  }

  function answer(choice) {
    return call("POST", "/api/telemetry", { choice: choice }).then(function (res) {
      if (res && res.data) { show(res.data); }
    }, function () { /* the setting stays as it was; nothing is sent */ });
  }

  function close() {
    dialog.close(box);
  }

  function choose(choice) {
    return function () {
      close();
      answer(choice);
    };
  }

  noBtn.addEventListener("click", choose("no"));
  yesBtn.addEventListener("click", choose("yes"));
  if (onBtn) { onBtn.addEventListener("click", function () { answer("yes"); }); }
  if (offBtn) { offBtn.addEventListener("click", function () { answer("no"); }); }

  call("GET", "/api/telemetry").then(function (res) {
    var state = res && res.data;
    if (!state) { return; }
    show(state);
    if (state.ask) {
      var version = byId("telemetryVersion");
      if (version) { version.textContent = String(state.version); }
      dialog.open(box, noBtn, function () { close(); answer("no"); });
    }
  }, function () { /* no question; the count stays off */ });
})();
