// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 XLNC LLC
// Offline Help drawer, inline tooltips, and Copy diagnostics. Memory only.
(function () {
  "use strict";

  var call = window.aimCall;
  var TIPS = [
    "tipCertainty", "tipJudgePanel", "tipPackTrust", "tipScaleLocation",
    "tipSessionKeys", "tipMcpk", "tipFailover", "tipPassiveActive", "tipCalAge",
    "tipMeasureSample", "tipDomainDif", "tipCostTime", "tipSeRange",
    "tipLikelyStage", "tipSaveStandard", "tipEvaluatePerformer"
  ];
  var TABS = [
    ["helpTabWorkflow", "helpPanelWorkflow"],
    ["helpTabReading", "helpPanelReading"],
    ["helpTabJudges", "helpPanelJudges"],
    ["helpTabPacks", "helpPanelPacks"],
    ["helpTabPrivacy", "helpPanelPrivacy"],
    ["helpTabReadingList", "helpPanelReadingList"],
    ["helpTabDiagnostics", "helpPanelDiagnostics"]
  ];
  var lastFocus = null;
  var copyTimer = null;

  function byId(id) { return document.getElementById(id); }

  function closeTips(except) {
    TIPS.forEach(function (id) {
      if (id === except) { return; }
      var btn = byId(id);
      var panel = byId(id + "Panel");
      if (btn) { btn.setAttribute("aria-expanded", "false"); }
      if (panel) { panel.hidden = true; }
    });
  }

  function toggleTip(id) {
    var btn = byId(id);
    var panel = byId(id + "Panel");
    if (!btn || !panel) { return; }
    var open = btn.getAttribute("aria-expanded") === "true";
    closeTips(id);
    btn.setAttribute("aria-expanded", open ? "false" : "true");
    panel.hidden = open;
  }

  function showTab(tabId) {
    TABS.forEach(function (pair) {
      var tab = byId(pair[0]);
      var panel = byId(pair[1]);
      var on = pair[0] === tabId;
      if (tab) { tab.setAttribute("aria-selected", on ? "true" : "false"); }
      if (panel) { panel.hidden = !on; }
    });
  }

  function drawerOpen() {
    var drawer = byId("helpDrawer");
    return drawer && !drawer.hidden;
  }

  function openDrawer() {
    var drawer = byId("helpDrawer");
    var btn = byId("helpDrawerBtn");
    if (!drawer) { return; }
    lastFocus = document.activeElement;
    drawer.hidden = false;
    if (btn) { btn.setAttribute("aria-expanded", "true"); }
    closeTips();
    var closeBtn = byId("helpDrawerClose");
    if (closeBtn) { closeBtn.focus(); }
  }

  function closeDrawer() {
    var drawer = byId("helpDrawer");
    var btn = byId("helpDrawerBtn");
    if (!drawer) { return; }
    drawer.hidden = true;
    if (btn) { btn.setAttribute("aria-expanded", "false"); }
    if (lastFocus && lastFocus.focus) { lastFocus.focus(); }
    lastFocus = null;
  }

  function setCopyState(label, status) {
    var btn = byId("copyDiagnosticsBtn");
    var note = byId("copyDiagnosticsStatus");
    if (btn) { btn.textContent = label; }
    if (note) { note.textContent = status; }
  }

  function showBlock(text) {
    var block = byId("diagnosticsBlock");
    if (!block) { return; }
    block.hidden = false;
    block.textContent = text;
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return Promise.reject(new Error("clipboard"));
  }

  function loadDiagnostics() {
    return call("GET", "/api/diagnostics").then(function (res) {
      if (!res || res.status !== 200 || !res.data) { throw new Error("diagnostics"); }
      return res.data.text ? String(res.data.text) : "";
    });
  }

  function copyDiagnostics() {
    setCopyState("Copying…", "Collecting local diagnostics.");
    loadDiagnostics().then(function (text) {
      showBlock(text);
      return copyText(text).then(function () {
        setCopyState("Copied", "Diagnostics copied. Key values are not included.");
      }, function () {
        setCopyState("Copy diagnostics", "Diagnostics are shown below. Copy the block if the clipboard is blocked.");
      });
    }).catch(function () {
      setCopyState("Copy diagnostics", "Diagnostics could not be collected.");
    }).then(function () {
      if (copyTimer) { clearTimeout(copyTimer); }
      copyTimer = setTimeout(function () {
        var btn = byId("copyDiagnosticsBtn");
        if (btn && btn.textContent === "Copied") { btn.textContent = "Copy diagnostics"; }
      }, 2400);
    });
  }

  function onKey(ev) {
    if (ev.key === "Escape") {
      if (drawerOpen()) {
        ev.preventDefault();
        closeDrawer();
        return;
      }
      closeTips();
    }
  }

  function onDocClick(ev) {
    var node = ev.target;
    if (!node) { return; }
    if (node.closest && (node.closest(".help-tip") || node.closest(".help-tip-panel"))) { return; }
    closeTips();
  }

  function bind() {
    var helpBtn = byId("helpDrawerBtn");
    var closeBtn = byId("helpDrawerClose");
    var copyBtn = byId("copyDiagnosticsBtn");
    if (helpBtn) {
      helpBtn.addEventListener("click", function () {
        if (drawerOpen()) { closeDrawer(); } else { openDrawer(); }
      });
    }
    if (closeBtn) { closeBtn.addEventListener("click", closeDrawer); }
    if (copyBtn) { copyBtn.addEventListener("click", copyDiagnostics); }
    TIPS.forEach(function (id) {
      var btn = byId(id);
      if (!btn) { return; }
      btn.addEventListener("click", function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        toggleTip(id);
      });
      btn.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          toggleTip(id);
        }
      });
    });
    TABS.forEach(function (pair) {
      var tab = byId(pair[0]);
      if (!tab) { return; }
      tab.addEventListener("click", function () { showTab(pair[0]); });
    });
    document.addEventListener("keydown", onKey);
    document.addEventListener("click", onDocClick);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
}());
