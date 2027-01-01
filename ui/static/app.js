// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 XLNC LLC
// XLNC AIM Deploy local app, early preview: page script written for this release.
// Text is placed with textContent only. The key is sent once and never kept in the page.
(function () {
  "use strict";
  /* Scale: the Model of Hierarchical Complexity (MHC) scale */

  var SAMPLE = "This is a placeholder sentence for the early preview. It is not a calibration text.";
  var UNSIGNED_STAMP = "COMMUNITY / UNSIGNED — Not an XLNC credential";
  var UPGRADE_LINE = "Current signed packs: xlnc.co/aim-deploy · matt@xlnc.co";
  var MADE_UP_KEY = "made_up_key_not_real";
  var SVG_NS = "http://www.w3.org/2000/svg";

  var S = {
    screen: 2,
    view: "measure",
    measureMode: "standard",
    sampleMode: "single",
    cmpStep: 0,
    cfg: null,
    keyOk: false,
    keySource: null,
    keyEnvName: null,
    keys: [],
    activeKeyProvider: "venice",
    madeUp: false,
    level: "L10",
    judge: null,
    judges: [],
    picked: [],
    panelSeats: [],
    seatMap: {},
    showAllJudges: false,
    disabledJudges: {},
    job: null,
    report: null,
    timer: null,
    live: false,
    savedStandards: [],
    cmpModels: [],
    cmpRunning: false,
    cmpCanceled: false,
    cmpActiveJob: null,
    spoken: { quarter: 0, failed: false },
    cmpResults: null,
    cmpPlan: null,
    cmpExpandedModel: null,
    cmpExpandedSample: 0,
    cmpAppliedStandard: null,
    cmpStartedAt: null,
    cmpElapsedTimer: null,
    packsApiAvailable: false,
    packsData: null,
    activeScaleId: "mhc",
    activePackId: null,
    packSheetFile: null,
    packSheetBuffer: null,
    packSheetVerify: null,
    viewOpener: null,
    scaleMode: "passive",
    activePack: null,
    activeScore: null
  };

  // The session token comes in the address the app printed, after the # sign. It is held in this page only.
  var SESSION_HEADER = "X-AIM-Session";
  function tokenInAddress() {
    var found = /^#token=([\w-]+)$/.exec(window.location.hash);
    return found ? found[1] : null;
  }
  var sessionToken = tokenInAddress();
  // A new address opened in the same tab changes only the part after the #, so the browser does not load the page again.
  window.addEventListener("hashchange", function () {
    var next = tokenInAddress();
    if (next && next !== sessionToken) { window.location.reload(); }
  });

  function byId(id) { return document.getElementById(id); }
  function make(tag, text, cls) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }
  function makeSvg(tag, attrs) {
    var el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) { el.setAttribute(k, String(attrs[k])); });
    }
    return el;
  }
  function empty(node) {
    if (!node) { return node; }
    while (node.firstChild) { node.removeChild(node.firstChild); }
    return node;
  }
  function say(id, text) {
    var el = byId(id);
    if (el) { el.textContent = text || ""; }
  }
  function setTextKeepHelp(el, text) {
    var tips = Array.prototype.slice.call(el.children || []).filter(function (child) {
      return child.classList && child.classList.contains("help-tip");
    });
    el.textContent = text || "";
    tips.forEach(function (tip) {
      el.appendChild(document.createTextNode(" "));
      el.appendChild(tip);
    });
  }

  // For text that a poll repeats: the page is written, and a live region speaks, only when the words change.
  function sayChanged(id, text) {
    var el = byId(id);
    if (el && el.textContent !== text) { el.textContent = text; }
  }

  function call(method, path, body) {
    var extraHeaders = arguments[3];
    var opts = { method: method, cache: "no-store", headers: {} };
    if (sessionToken) { opts.headers[SESSION_HEADER] = sessionToken; }
    if (extraHeaders) {
      Object.keys(extraHeaders).forEach(function (k) { opts.headers[k] = extraHeaders[k]; });
    }
    if (body !== undefined) {
      if (typeof ArrayBuffer !== "undefined" && body instanceof ArrayBuffer) {
        opts.headers["Content-Type"] = "application/octet-stream";
        opts.body = body;
      } else {
        opts.headers["Content-Type"] = "application/json";
        opts.body = typeof body === "string" ? body : JSON.stringify(body);
      }
    }
    return fetch(path, opts).then(function (resp) {
      return resp.text().then(function (text) {
        var data = null;
        try { data = JSON.parse(text); } catch (err) { data = null; }
        return { status: resp.status, data: data, text: text };
      }).then(function (res) {
        res.presence = resp.headers.get("X-AIM-Presence");
        var gone = byId("pageMsg");
        if (gone && gone.textContent) { gone.textContent = ""; }
        if (res.status === 401 && res.data && res.data.error && res.data.error.code === "SESSION_TOKEN_REQUIRED") {
          byId("pageMsg").textContent = res.data.error.message;
          return { status: 401, data: null, text: "" };  // an answer without data, so that no caller waits for ever
        }
        return res;
      });
    }).then(null, function () {
      byId("pageMsg").textContent = "This page cannot reach the app. It may have stopped. Start it again, then open the address it prints.";
      return { status: 0, data: null, text: "" };
    });
  }
  window.aimCall = call;

  // Asks again while the app gives no usable answer, because a run can go on, and cost money, without this page.
  // The waits get longer, up to 5 seconds. say(text), when given, shows what is going on. giveUp(n), when given, says
  // after n more tries whether the last answer is final.
  function askAgain(path, say, tries, giveUp) {
    var n = tries || 0;
    return call("GET", path).then(function (res) {
      if ((res.status !== 0 && res.status < 500 && !(res.status === 200 && !res.data)) || (giveUp && giveUp(n))) {
        if (n && say) { say(""); }
        return res;
      }
      if (say) { say("Reconnecting to the app. A run that was started goes on, and its calls are still made."); }
      return new Promise(function (resolve) {
        setTimeout(function () { resolve(askAgain(path, say, n + 1, giveUp)); }, Math.min(5000, 250 * Math.pow(2, Math.min(n, 5))));
      });
    });
  }

  /* ------------------------------------------------------------------
     Keyboard focus and modal dialogs (shared with help.js)
     ------------------------------------------------------------------ */
  function focusView(heading) {
    if (!heading) { return; }
    heading.tabIndex = -1;
    heading.focus();
  }

  function stepHeading() {
    return document.querySelector(S.measureMode === "compare"
      ? '#compareFlow .compare-screen[data-cmp-step="' + S.cmpStep + '"] h1'
      : '#standardFlow .screen[data-screen="' + S.screen + '"] h1');
  }

  function viewHeading() {
    var own = { panel: "h1", seats: "seatHeading", access: "accessHeading" }[S.view];
    return own ? byId(own) : stepHeading();
  }

  // Moves focus on when it sits on a control that is about to go, or on nothing. Any other focus stays.
  function moveFocus(fromIds, toId) {
    var was = document.activeElement;
    if (was && was !== document.body && fromIds.indexOf(was.id) === -1) { return; }
    var to = byId(toId);
    if (to) { to.focus(); }
  }

  // Redraws a list and puts focus back on the matching control, or on the one its data-focus-else names.
  function redrawKeepingFocus(box, draw) {
    var was = document.activeElement;
    var keys = box && was && was.id && box.contains(was) ? [was.id, was.getAttribute("data-focus-else")] : [];
    draw();
    keys.some(function (id) {
      var node = id ? byId(id) : null;
      if (node) { node.focus(); }
      return !!node && document.activeElement === node;
    });
  }

  // A stop button that is already working keeps focus, so it is not disabled.
  function holdButton(btn, on) {
    ["aria-disabled", "aria-busy"].forEach(function (name) {
      if (on) { btn.setAttribute(name, "true"); } else { btn.removeAttribute(name); }
    });
  }
  function isHeld(btn) { return btn.getAttribute("aria-disabled") === "true"; }

  // Both dialogs sit outside these three parts. inert keeps focus and screen readers in the open dialog.
  var DIALOG_BACKGROUND = ["topbar", "workbenchMain", "pageFooter"];
  var openedDialog = null;

  function setBackgroundInert(on) {
    DIALOG_BACKGROUND.forEach(function (id) {
      var part = byId(id);
      if (on) { part.setAttribute("inert", ""); } else { part.removeAttribute("inert"); }
    });
  }

  function openDialog(node, first, close) {
    if (openedDialog) { return; }
    openedDialog = { node: node, close: close, returnTo: document.activeElement };
    node.hidden = false;
    setBackgroundInert(true);
    first.focus();
  }

  function closeDialog(node) {
    if (!openedDialog || openedDialog.node !== node) { return; }
    var returnTo = openedDialog.returnTo;
    openedDialog = null;
    node.hidden = true;
    setBackgroundInert(false);
    if (!returnTo || returnTo === document.body) { return; }
    returnTo.focus();
    if (document.activeElement !== returnTo) { focusView(viewHeading()); }
  }

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && openedDialog) {
      ev.preventDefault();
      openedDialog.close();
    }
  });
  window.aimDialog = { open: openDialog, close: closeDialog };

  function callBinary(method, path, buffer, extraHeaders) {
    return call(method, path, buffer, extraHeaders);
  }

  function message(res) {
    return res.data && res.data.error ? res.data.error.message : "Something went wrong. In live mode some calls may already have been made.";
  }

  /* ------------------------------------------------------------------
     Provider mark mapping (dynamic from family_group / identity)
     ------------------------------------------------------------------ */
  function providerInfo(familyGroup, identity) {
    var fam = String(familyGroup || "").toLowerCase();
    var id = String(identity || "").toLowerCase();
    if (fam.indexOf("nvidia") !== -1 || id.indexOf("nvidia") !== -1 || id.indexOf("nemotron") !== -1) {
      return { slug: "nvidia", label: "NVIDIA", badge: "NV" };
    }
    if (fam.indexOf("mistral") !== -1 || id.indexOf("mistral") !== -1) {
      return { slug: "mistral", label: "Mistral AI", badge: "MI" };
    }
    if (fam.indexOf("alibaba") !== -1 || fam.indexOf("qwen") !== -1 || id.indexOf("qwen") !== -1) {
      return { slug: "qwen", label: "Alibaba / Qwen", badge: "QW" };
    }
    if (fam.indexOf("meta") !== -1 || id.indexOf("llama") !== -1) {
      return { slug: "meta", label: "Meta", badge: "ME" };
    }
    if (fam.indexOf("zhipu") !== -1 || fam.indexOf("z.ai") !== -1 || id.indexOf("glm") !== -1 || id.indexOf("z-ai") !== -1) {
      return { slug: "zai", label: "Zhipu AI / Z.ai", badge: "Z" };
    }
    if (fam.indexOf("cloudflare") !== -1 || id.indexOf("clef") !== -1) {
      return { slug: "cloudflare", label: "Cloudflare", badge: "CF" };
    }
    if (fam.indexOf("anthropic") !== -1 || id.indexOf("claude") !== -1) {
      return { slug: "anthropic", label: "Anthropic", badge: "AI" };
    }
    if (fam.indexOf("google") !== -1 || id.indexOf("gemma") !== -1 || id.indexOf("gemini") !== -1) {
      return { slug: "google", label: "Google", badge: "G" };
    }
    if (fam.indexOf("thinking") !== -1 || id.indexOf("inkling") !== -1) {
      return { slug: "", label: "Thinking Machines", badge: "TM" };
    }
    if (fam.indexOf("deepseek") !== -1 || id.indexOf("deepseek") !== -1) {
      return { slug: "", label: "DeepSeek", badge: "DS" };
    }
    if (fam.indexOf("amazon") !== -1 || id.indexOf("amazon") !== -1) {
      return { slug: "", label: "Amazon", badge: "AM" };
    }
    var fallback = (familyGroup && familyGroup !== "unknown") ? familyGroup : "Judge";
    return { slug: "", label: fallback, badge: fallback.slice(0, 2).toUpperCase() };
  }

  function makeProviderMark(familyGroup, identity, small) {
    var info = providerInfo(familyGroup, identity);
    var cls = "provider-mark" + (small ? " provider-mark--sm" : "");
    if (info.slug) { cls += " provider-mark--" + info.slug; }
    var el = make("span", info.slug ? "" : info.badge, cls);
    el.setAttribute("aria-hidden", "true");
    el.title = info.label;
    return el;
  }

  function fmtNum(v, digits) {
    if (v === null || v === undefined || typeof v !== "number" || !isFinite(v)) { return "—"; }
    return v.toFixed(digits === undefined ? 4 : digits);
  }

  function levelNumber(lv) {
    if (!lv) { return "10"; }
    return String(lv).replace(/^L/i, "");
  }

  function extractReportLocation(rep) {
    if (rep && rep.portfolio && typeof rep.portfolio.theta_hat === "number") {
      var pse = typeof rep.portfolio.se_target === "number" ? rep.portfolio.se_target : null;
      return { theta: rep.portfolio.theta_hat, se: pse, isPlaceholder: !S.live };
    }
    if (!rep || !rep.score) { return { theta: null, se: null, isPlaceholder: !S.live }; }
    var sc = rep.score;
    if (S.live) {
      var doc = sc.document || {};
      var th = doc.location !== undefined ? doc.location : (doc.theta !== undefined ? doc.theta : null);
      var se = doc.standard_error !== undefined ? doc.standard_error : (doc.se !== undefined ? doc.se : null);
      return { theta: typeof th === "number" ? th : null, se: typeof se === "number" ? se : null, isPlaceholder: false };
    }
    return {
      theta: typeof sc.location === "number" ? sc.location : null,
      se: typeof sc.standard_error === "number" ? sc.standard_error : null,
      isPlaceholder: true
    };
  }

  /* ------------------------------------------------------------------
     Pack Summary (22 calibrated judges across L8-L12 + per-level counts)
     ------------------------------------------------------------------ */
  function formatPackLabel(rawId) {
    if (!rawId) { return "Cal-2027.01 r5"; }
    var m = /^cal_(\d{4})_(\d{2}).*_r(\d+)$/i.exec(String(rawId));
    if (m) { return "Cal-" + m[1] + "." + m[2] + " r" + m[3]; }
    return String(rawId);
  }

  /* The API's calibration_version is an internal fingerprint
     (engine prefix, pack id and hash). Show the human release label instead. */
  // The app puts these words before text that an unsigned or unverified pack supplies about itself.
  function isPackClaim(text) { return String(text || "").indexOf("pack says:") === 0; }

  function displayVersion(pack) {
    if (!pack) { return formatPackLabel(null); }
    var fromId = formatPackLabel(pack.pack_id);
    var rel = typeof pack.release_label === "string" ? pack.release_label.trim() : "";
    if (isPackClaim(rel)) { return rel; }
    var ver = typeof pack.calibration_version === "string" ? pack.calibration_version.trim() : "";
    var fp = "aim-deploy-" + "seats-";
    if (fromId !== String(pack.pack_id || "")) { return fromId; }
    if (rel && rel.indexOf(fp) !== 0) { return rel; }
    if (ver && ver.indexOf(fp) !== 0) { return ver; }
    return fromId;
  }

  function packSummaryInfo(levelId) {
    var lv = levelId || S.level || "L10";
    var ps = S.cfg && S.cfg.pack_summary ? S.cfg.pack_summary : null;
    var activeSd = S.packsApiAvailable ? getScaleDisplay() : null;
    var packMatchesCfg = !activeSd || !ps || ps.pack_id === activeSd.packId;
    var packId = activeSd ? activeSd.calVersion : formatPackLabel(ps && ps.pack_id);
    var totalCal = activeSd
      ? activeSd.totalCal
      : ((ps && typeof ps.calibrated_identities_total === "number") ? ps.calibrated_identities_total : 22);
    var levelRange = activeSd ? formatLevelList(activeSd.levels) : "L8\u2013L12";
    if (!activeSd && ps && Array.isArray(ps.levels) && ps.levels.length >= 2) {
      var fmtLv = function (x) { return typeof x === "number" ? ("L" + x) : String(x); };
      levelRange = fmtLv(ps.levels[0]) + "\u2013" + fmtLv(ps.levels[ps.levels.length - 1]);
    }
    var staying = packMatchesCfg ? S.picked.length : 0;
    var seatable = packMatchesCfg ? S.panelSeats.length : 0;
    if (packMatchesCfg && ps && ps.by_level && ps.by_level[lv]) {
      if (typeof ps.by_level[lv].staying === "number") { staying = ps.by_level[lv].staying; }
      if (typeof ps.by_level[lv].seatable === "number") { seatable = ps.by_level[lv].seatable; }
    }
    var itemCount = ps && typeof ps.item_count === "number" && isFinite(ps.item_count) ? ps.item_count : null;
    var activeBank = S.cfg && S.cfg.item_bank;
    if (activeBank && activeBank.present && typeof activeBank.item_count === "number" &&
        isFinite(activeBank.item_count) && activeBank.item_count >= 1) {
      itemCount = activeBank.item_count;
    }
    if (typeof difCurrent === "function") {
      var dif = difCurrent();
      if (dif) { itemCount = dif.items_active.length; }
    }
    return {
      level: lv,
      packId: packId,
      totalCal: totalCal,
      levelRange: levelRange,
      staying: staying,
      seatable: seatable,
      itemCount: itemCount
    };
  }

  function poolItemSuffix(info) {
    if (info.itemCount === null || info.itemCount === undefined) { return ""; }
    var suffix = " · " + info.itemCount + (info.itemCount === 1 ? " item" : " items");
    var bank = S.cfg && S.cfg.item_bank;
    if (bank && bank.present && bank.bank_id === "mhc_passive_narrowband_v3") {
      suffix += " (Passive v3.0)";
    } else if (bank && bank.present && bank.legacy) {
      suffix += " (legacy v1)";
    }
    return suffix;
  }

  function judgeCountText(n) {
    return n + (n === 1 ? " judge" : " judges");
  }

  function packSummaryLine(levelId) {
    var info = packSummaryInfo(levelId);
    if (info.seatable > 0) {
      return info.staying + " staying " + (info.staying === 1 ? "judge" : "judges") + " at " + info.level +
        " of " + info.seatable + " seatable judges; " +
        info.totalCal + " calibrated " + (info.totalCal === 1 ? "judge" : "judges") + " across " + info.levelRange +
        poolItemSuffix(info) + " (" + info.packId + ")";
    }
    return info.totalCal + " calibrated " + (info.totalCal === 1 ? "judge" : "judges") + " across " + info.levelRange +
      poolItemSuffix(info) + " (" + info.packId + ")";
  }

  function updatePackSummaryDisplays() {
    var lineText = packSummaryLine(S.level || "L10");
    var bankMeta = byId("passiveBankMeta");
    var bank = S.cfg && S.cfg.item_bank;
    if (bankMeta && bank) {
      if (!bank.present) {
        bankMeta.textContent = "No Passive MHC item bank is loaded.";
      } else {
        var bankName = bank.bank_id === "mhc_passive_narrowband_v3"
          ? "Passive Narrow-Band MHC pack v3.0"
          : (bank.legacy ? "Legacy canonical MHC passive scale pack v1" : "Passive MHC item bank");
        var bankCount = bank.item_count;
        if (typeof difCurrent === "function") {
          var dif = difCurrent();
          if (dif) { bankCount = dif.items_active.length; }
        }
        bankMeta.textContent = bankName + ": " + bankCount + (bank.uncalibrated ? " " : " calibrated ") +
          "L8–L12 " + (bankCount === 1 ? "item" : "items") +
          (bank.bank_id === "mhc_passive_narrowband_v3" && !bank.domain ? " (active by default)." : ".");
        var v3 = S.cfg.passive_narrowband_v3;
        if (bank.bank_id === "mhc_passive_narrowband_v3" && v3 && v3.item_count) {
          bankMeta.textContent = bankName + ": " + bankCount + " of the " + v3.item_count +
            " admitted items (L8 to L12)" + (bank.domain ? "." : ", active by default.");
        }
        if (bank.fallback_reason) { bankMeta.textContent +=" " + bank.fallback_reason; }
      }
    }
    var autoNote = byId("autoPanelNote");
    if (autoNote) { autoNote.textContent = lineText; }
    var panelMeta = byId("panelMeta");
    if (panelMeta && S.panelSeats.length) {
      panelMeta.textContent = lineText + " \u00b7 ranked by MCpk.";
    }
  }

  /* ------------------------------------------------------------------
     Active Scale & Offline Pack Manager (/api/packs)
     ------------------------------------------------------------------ */
  function formatLevelList(levels) {
    if (!Array.isArray(levels) || !levels.length) { return "L8–L12"; }
    var nums = levels.map(function (x) { return typeof x === "number" ? x : Number(String(x).replace(/^L/i, "")); }).filter(function (n) { return isFinite(n); });
    if (!nums.length) { return "L8–L12"; }
    nums.sort(function (a, b) { return a - b; });
    if (nums.length === 1) { return "L" + nums[0]; }
    return "L" + nums[0] + "–L" + nums[nums.length - 1];
  }

  function formatUtcDate(iso) {
    if (!iso) { return "Not specified"; }
    var d = new Date(iso);
    if (isNaN(d.getTime())) { return String(iso); }
    return d.toISOString().slice(0, 10) + " UTC";
  }

  function formatFileBytes(bytes) {
    if (typeof bytes !== "number" || !isFinite(bytes)) { return ""; }
    if (bytes < 1024) { return bytes + " B"; }
    if (bytes < 1024 * 1024) { return (bytes / 1024).toFixed(1) + " KB"; }
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function shortScaleName(scaleId, scaleName) {
    var name = String(scaleName || "").trim();
    var id = String(scaleId || "").toLowerCase();
    if (isPackClaim(name) && id !== "mhc") { return String(scaleId || "Scale"); }
    if (id === "mhc" || name.indexOf("(MHC)") !== -1) { return "MHC"; }
    return name || scaleId || "Scale";
  }

  // An installed pack that did not verify. It is never shown as signed, current or unsigned.
  function packFailed(pack) {
    return !!pack && (pack.ok === false || pack.trust === "UNVERIFIED");
  }

  function packProblemText(problem) {
    var text = String(problem);
    return /^[A-Z][A-Z_]+$/.test(text) ? text + ": " + packErrorExplanation(text) : text;
  }

  function trustPillSpec(pack) {
    if (packFailed(pack)) {
      return {
        cls: "trust-pill trust-pill--failed",
        text: "FAILED VERIFICATION · " + displayVersion(pack),
        shortText: "FAILED VERIFICATION",
        title: "The installed copy of this pack did not verify. It cannot be used. Remove it and install the pack file again."
      };
    }
    var status = String((pack && pack.status_label) || "").toUpperCase();
    var trust = String((pack && pack.trust) || "").toUpperCase();
    var ver = displayVersion(pack);
    if (trust === "XLNC_SIGNED" && status.indexOf("UPDATE") !== -1) {
      return {
        cls: "trust-pill trust-pill--update",
        text: "● Update available · " + ver,
        shortText: "● Update available",
        title: "Signed XLNC pack past local validity date; still runnable offline."
      };
    }
    if (trust === "XLNC_SIGNED") {
      return {
        cls: "trust-pill trust-pill--signed",
        text: "✓ Signed · " + ver,
        shortText: "✓ Signed",
        title: "Verified offline against XLNC bundled public key."
      };
    }
    return {
      cls: "trust-pill trust-pill--unsigned",
      text: "Unsigned · " + ver,
      shortText: "Unsigned",
      title: "Unsigned pack (COMMUNITY / UNSIGNED). Not certified, validated, or credentialed."
    };
  }

  function getActiveScaleObj() {
    if (S.packsData && Array.isArray(S.packsData.scales) && S.packsData.scales.length) {
      var found = S.packsData.scales.filter(function (sc) { return sc.scale_id === S.activeScaleId; })[0];
      return found || S.packsData.scales[0];
    }
    var ps = S.cfg && S.cfg.pack_summary ? S.cfg.pack_summary : null;
    return {
      scale_id: "mhc",
      scale_name: "Model of Hierarchical Complexity (MHC)",
      active_pack_id: (ps && ps.pack_id) ? ps.pack_id : "cal_2027_01_b9offset_only_r5",
      active_source: "shipped"
    };
  }

  function getActivePackObj() {
    var sc = getActiveScaleObj();
    if (S.packsData && Array.isArray(S.packsData.packs)) {
      var byIdMatch = S.packsData.packs.filter(function (p) { return p.pack_id === sc.active_pack_id; })[0];
      if (byIdMatch) { return byIdMatch; }
      var byScale = S.packsData.packs.filter(function (p) { return p.scale_id === sc.scale_id && p.active; })[0];
      if (byScale) { return byScale; }
    }
    var ps = S.cfg && S.cfg.pack_summary ? S.cfg.pack_summary : null;
    var pid = sc.active_pack_id || "cal_2027_01_b9offset_only_r5";
    return {
      pack_id: pid,
      source: "shipped",
      scale_id: sc.scale_id || "mhc",
      release_label: formatPackLabel(pid),
      calibration_version: formatPackLabel(pid),
      levels: (ps && Array.isArray(ps.levels) && ps.levels.length) ? ps.levels : [],
      trust: "UNSIGNED",
      status_label: "COMMUNITY / UNSIGNED",
      key_id: null,
      valid_until_utc: null,
      calibrated_identities_total: (ps && typeof ps.calibrated_identities_total === "number") ? ps.calibrated_identities_total : 22,
      manifest_sha256: null,
      supersedes: [],
      installed_at_utc: null,
      active: true,
      removable: false
    };
  }

  function getScaleDisplay() {
    var sc = getActiveScaleObj();
    var pk = getActivePackObj();
    var shortName = shortScaleName(sc.scale_id, sc.scale_name);
    var fullName = sc.scale_name || shortName;
    var calVersion = displayVersion(pk);
    return {
      id: sc.scale_id || "mhc",
      shortName: shortName,
      fullName: fullName,
      packId: pk.pack_id,
      calVersion: calVersion,
      trust: pk.trust || "UNSIGNED",
      statusLabel: pk.status_label || "COMMUNITY / UNSIGNED",
      keyId: pk.key_id || null,
      validUntil: pk.valid_until_utc || null,
      levels: Array.isArray(pk.levels) && pk.levels.length ? pk.levels : [],
      totalCal: typeof pk.calibrated_identities_total === "number" ? pk.calibrated_identities_total : 22,
      source: pk.source || "shipped"
    };
  }
  window.aimActivePack = getScaleDisplay;

  function activePackTaskCount() {
    var cfgPack = (S.cfg && S.cfg.active_pack) ? S.cfg.active_pack : null;
    var n = cfgPack && cfgPack.task_count;
    if (!(typeof n === "number" && n > 0) && S.activePack) {
      n = S.activePack.task_count;
    }
    if (!(typeof n === "number" && n > 0)) { n = 20; }
    return n;
  }

  var DISCLOSURE_WORDS = [
    ["Linking anchor MHC-ACT-L12-07 is disclosed as ANCHOR_UNDERFIT_DISCLOSED", "One linking anchor is disclosed as fitting the measurement model poorly"],
    ["ANCHOR_UNDERFIT_DISCLOSED", "anchor fitting the measurement model poorly"],
    ["panel_jackknife_se", "panel jackknife standard error"],
    ["boot_se", "bootstrap standard error"],
    ["se_cut", "boundary standard error"]
  ];

  function plainDisclosure(text) {
    var out = String(text);
    DISCLOSURE_WORDS.forEach(function (pair) { out = out.split(pair[0]).join(pair[1]); });
    return out;
  }

  function disclosureNode(el, text) {
    var plain = plainDisclosure(text);
    el.textContent = plain;
    if (plain !== String(text)) { el.setAttribute("data-original-disclosure", String(text)); }
    else { el.removeAttribute("data-original-disclosure"); }
    return el;
  }

  function renderNewMhcPackNotes() {
    var passive = S.cfg && S.cfg.passive_narrowband_v1_1;
    var passiveNote = byId("passiveNarrowbandNote");
    if (passiveNote && passive && passive.present === false) {
      passiveNote.hidden = true;
    } else if (passiveNote) {
      passiveNote.hidden = false;
    }
    var cat = S.cfg && S.cfg.active_cat_v1;
    var catNote = byId("activeCatNote");
    if (catNote && cat && cat.present && cat.qa_disclosure) {
      var catDisclosure = cat.qa_disclosure;
      var responsibility = "If you use results in decisions about a person, you are responsible for the validity evidence and legal duties of that use.";
      var scopeAt = cat.scope_boundary ? catDisclosure.indexOf(cat.scope_boundary) : -1;
      if (scopeAt !== -1) {
        var scopeEnd = scopeAt + cat.scope_boundary.length;
        catDisclosure = catDisclosure.slice(0, scopeEnd) + " " + responsibility + catDisclosure.slice(scopeEnd);
      } else {
        catDisclosure = catDisclosure + " " + responsibility;
      }
      disclosureNode(catNote, catDisclosure + " " + (cat.unsigned_note || "COMMUNITY / UNSIGNED. Not a credential."));
    }
  }

  function applyActivePackTaskCount() {
    var n = activePackTaskCount();
    var pill = byId("activePackTaskPill");
    if (pill) { pill.textContent = "Apache-2.0 · " + n + " tasks"; }
    var copy = byId("activePackTaskCountCopy");
    if (copy) { copy.textContent = n + " calibrated L8–L12 tasks"; }
    var scaleIdEl = byId("activePackScaleId");
    var activeCfg = S.cfg && S.cfg.active_pack;
    if (scaleIdEl && activeCfg && activeCfg.scale_id) { scaleIdEl.textContent = activeCfg.scale_id; }
    var meta = byId("activePackMeta");
    if (meta && !(S.activePack && S.activePack.sha256)) {
      meta.textContent = "Inspect or export the " + n + " calibrated task prompts, then paste or import performer responses.";
    }
  }

  function applyActiveScaleCopy() {
    var sd = getScaleDisplay();
    applyActivePackTaskCount();

    var h2 = byId("h2");
    if (h2) { setTextKeepHelp(h2, "Measure a work sample on " + sd.shortName); }
    var rated = byId("ratedText");
    if (rated) { rated.placeholder = "Paste the task prompt, rubric response, or gold-standard work sample to locate on " + sd.shortName + "…"; }
    var certLabel = byId("certaintyLabel");
    if (certLabel) { certLabel.textContent = "certainty about the location on " + sd.shortName; }
    var runBtn = byId("runBtn");
    if (runBtn) { runBtn.textContent = "Measure on " + sd.shortName; }
    var h4 = byId("h4");
    if (h4) { setTextKeepHelp(h4, sd.shortName + " measurement"); }

    var cmpIntro = byId("cmpIntroHelp");
    if (cmpIntro) {
      cmpIntro.textContent = "Measure candidate performers (LLMs, robots, or humans) on " + sd.shortName + " using the full adaptive judge pool. Compare against a target standard, or uncheck the target to compare raw scale locations.";
    }
    var cmpLegend = byId("cmpTargetLegend");
    if (cmpLegend) { cmpLegend.textContent = "Target " + sd.shortName + " standard (optional)"; }
    var cmpThetaLabel = byId("cmpTargetThetaLabel");
    if (cmpThetaLabel) { cmpThetaLabel.textContent = "Target " + sd.shortName + " location"; }
    var cmpCertLabel = byId("cmpCertaintyLabel");
    if (cmpCertLabel) { cmpCertLabel.textContent = "Certainty about the location on " + sd.shortName; }

    var poolPill = byId("poolScalePill");
    if (poolPill) { poolPill.textContent = "Active: " + sd.fullName + " · " + sd.calVersion; }
    var poolRegion = byId("poolRegionHeading");
    if (poolRegion) { poolRegion.textContent = sd.shortName + " region"; }
    var poolBrowse = byId("poolBrowseHelp");
    if (poolBrowse) {
      setTextKeepHelp(poolBrowse, "AIM adaptively selects the highest-ranked available judge by MCpk for the current θ from the active calibrated pool. Turn a judge off if you do not want that endpoint called. Browse by " + sd.shortName + " region below to inspect how the pool ranks.");
    }
    var promptNote = byId("bundledPromptNote");
    if (promptNote) {
      promptNote.textContent = "Scoring prompt is bundled with the selected scale pack (" + sd.shortName + " built in).";
    }
    applyReadsCap();
    if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }

    var seatPill = byId("seatScalePill");
    if (seatPill) {
      seatPill.textContent = sd.shortName + " · " + sd.calVersion + " · " + sd.statusLabel;
      seatPill.hidden = false;
    }
    var accessPill = byId("accessScalePill");
    if (accessPill) {
      accessPill.textContent = sd.shortName + " · " + sd.calVersion + " · " + sd.statusLabel;
      accessPill.hidden = false;
    }

    updatePackSummaryDisplays();
    renderPackFreshness(byId("packFreshnessBox"), currentCalibrationAudit());
    updateContextRail();
    if (S.screen === 3 && S.measureMode === "standard") { drawReview(); }
    if (S.screen === 4 && S.report && S.measureMode === "standard") { drawReport(); }
    if (S.measureMode === "compare" && typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
    if (S.measureMode === "compare" && S.cmpStep === 1) { drawCompareReview(); }
    if (S.measureMode === "compare" && S.cmpStep === 2 && S.cmpResults) { drawCompareResults(); }

    try {
      document.dispatchEvent(new CustomEvent("aim:packchange", { detail: sd }));
    } catch (err) { /* ignore */ }
  }

  function renderScaleSwitcher() {
    redrawKeepingFocus(byId("scaleList"), drawScaleList);
  }

  // Every button that would change or remove the pack. drawScaleList fills it.
  var packButtons = [];

  function runInProgress() {
    return !byId("cancelBtn").hidden || S.cmpRunning || !!S.activeJob;
  }

  // The app refuses a pack change during a run, so the buttons say so first.
  function syncPackSwitch() {
    var held = runInProgress();
    var why = held && S.cfg ? S.cfg.labels.pack_switch_held : "";
    packButtons.forEach(function (btn) { btn.disabled = held; btn.title = why; });
    var note = byId("packSwitchHeld");
    if (note.hidden === held) {
      note.textContent = why;
      note.hidden = !held;
    }
  }

  function drawScaleList() {
    var list = empty(byId("scaleList"));
    if (!list) { return; }
    packButtons = [];
    var scales = (S.packsData && Array.isArray(S.packsData.scales) && S.packsData.scales.length)
      ? S.packsData.scales
      : [getActiveScaleObj()];
    var packs = (S.packsData && Array.isArray(S.packsData.packs))
      ? S.packsData.packs
      : [getActivePackObj()];

    var countEl = byId("scaleActiveCount");
    if (countEl) {
      countEl.textContent = scales.length === 1 ? "1 scale" : (scales.length + " scales");
    }

    scales.forEach(function (sc) {
      var isSelected = sc.scale_id === S.activeScaleId;
      var scalePacks = packs.filter(function (p) { return p.scale_id === sc.scale_id; });
      var activePk = scalePacks.filter(function (p) { return p.pack_id === sc.active_pack_id; })[0] || scalePacks[0] || getActivePackObj();
      var pill = trustPillSpec(activePk);

      var entry = make("div", null, "scale-entry");
      var btn = make("button", null, "scale-item" + (isSelected ? " is-active" : ""));
      btn.type = "button";
      btn.setAttribute("role", "radio");
      btn.setAttribute("aria-checked", isSelected ? "true" : "false");
      btn.id = sc.scale_id === "mhc" ? "scaleMhcBtn" : "scaleBtn:" + sc.scale_id;
      btn.appendChild(make("span", shortScaleName(sc.scale_id, sc.scale_name), "scale-item-name"));
      var pillEl = make("span", null, pill.cls);
      pillEl.appendChild(make("span", pill.shortText + " ·"));
      pillEl.appendChild(make("span", displayVersion(activePk), "trust-pill-ver"));
      pillEl.title = pill.title;
      btn.appendChild(pillEl);

      btn.addEventListener("click", function () {
        setScaleMode("passive");
        if (S.activeScaleId === sc.scale_id && S.activePackId === activePk.pack_id) { return; }
        selectScaleAndPack(sc.scale_id, activePk.pack_id);
      });
      entry.appendChild(btn);
      if (S.activeScaleId !== sc.scale_id || S.activePackId !== activePk.pack_id) { packButtons.push(btn); }

      if (scalePacks.length > 1 || scalePacks.some(function (p) { return p.removable; })) {
        var det = make("details", null, "scale-versions");
        det.open = scalePacks.some(packFailed);
        var sum = make("summary", scalePacks.length > 1 ? ("Versions (" + scalePacks.length + ")") : "Manage pack", "scale-versions-summary");
        sum.id = "packVersions:" + sc.scale_id;
        det.appendChild(sum);
        var vList = make("div", null, "scale-version-list");

        scalePacks.forEach(function (pk) {
          var row = make("div", null, "scale-version-row");
          var top = make("div", null, "scale-version-top");
          var vLabel = displayVersion(pk);
          top.appendChild(make("span", vLabel, "scale-version-label"));
          var vp = trustPillSpec(pk);
          var vPill = make("span", vp.shortText, vp.cls);
          vPill.title = vp.title;
          top.appendChild(vPill);
          row.appendChild(top);

          var isCurrent = pk.pack_id === sc.active_pack_id;
          var failed = packFailed(pk);
          var metaText = (pk.source === "shipped" ? "Shipped" : "Local") +
            " · " + formatLevelList(pk.levels) +
            (isCurrent ? " · Active" : "");
          row.appendChild(make("span", metaText, "scale-version-meta"));
          if (failed) {
            var problems = make("ul", null, "pack-problems-list");
            (pk.problems && pk.problems.length ? pk.problems : ["PACK_VERIFY_FAILED"]).forEach(function (problem) {
              problems.appendChild(make("li", packProblemText(problem)));
            });
            row.appendChild(problems);
          }

          if (!isCurrent || pk.removable) {
            var actions = make("div", null, "scale-version-actions");
            if (!isCurrent && !failed) {
              var useBtn = make("button", "Use", "scale-version-btn");
              useBtn.type = "button";
              useBtn.id = "packUse:" + pk.pack_id;
              useBtn.setAttribute("data-focus-else", sum.id);
              useBtn.addEventListener("click", function () {
                selectScaleAndPack(sc.scale_id, pk.pack_id);
              });
              actions.appendChild(useBtn);
              packButtons.push(useBtn);
            }
            if (pk.removable) {
              var rmBtn = make("button", failed ? "Remove and reinstall" : "Remove", "scale-version-btn scale-version-btn--danger");
              rmBtn.type = "button";
              rmBtn.id = "packRemove:" + pk.pack_id;
              rmBtn.setAttribute("data-focus-else", scalePacks.length > 2 ? sum.id : btn.id);
              rmBtn.addEventListener("click", function () {
                removeLocalPack(pk.pack_id, failed);
              });
              actions.appendChild(rmBtn);
              packButtons.push(rmBtn);
            }
            row.appendChild(actions);
          }
          vList.appendChild(row);
        });
        det.appendChild(vList);
        entry.appendChild(det);
      }

      list.appendChild(entry);
    });
    syncPackSwitch();
  }

  function refreshConfigAfterPackChange() {
    var cfgPath = "/api/config";
    if (S.packsApiAvailable && S.activePackId) {
      cfgPath += "?pack=" + encodeURIComponent(S.activePackId);
    }
    return call("GET", cfgPath).then(function (res) {
      if (res.status === 200 && res.data) {
        S.cfg = res.data;
        drawLevels();
        fetchJudges();
      }
      applyActiveScaleCopy();
    });
  }

  function loadPacks(preferredScaleId) {
    return call("GET", "/api/packs").then(function (res) {
      if (res.status === 200 && res.data && Array.isArray(res.data.scales)) {
        S.packsApiAvailable = true;
        S.packsData = res.data;
        var scales = res.data.scales;
        if (preferredScaleId && scales.some(function (sc) { return sc.scale_id === preferredScaleId; })) {
          S.activeScaleId = preferredScaleId;
        } else if (!scales.some(function (sc) { return sc.scale_id === S.activeScaleId; })) {
          S.activeScaleId = scales.length ? scales[0].scale_id : "mhc";
        }
        var cur = getActiveScaleObj();
        S.activePackId = cur.active_pack_id || null;
      } else {
        S.packsApiAvailable = false;
        S.packsData = null;
        S.activeScaleId = "mhc";
        S.activePackId = getActiveScaleObj().active_pack_id;
      }
      renderScaleSwitcher();
      applyActiveScaleCopy();
      setScaleMode(S.scaleMode || "passive");
    });
  }

  function selectScaleAndPack(scaleId, packId) {
    var scaleBefore = S.activeScaleId;
    S.activeScaleId = scaleId;
    S.activePackId = packId;
    if (!S.packsApiAvailable) {
      renderScaleSwitcher();
      applyActiveScaleCopy();
      return Promise.resolve();
    }
    return call("POST", "/api/packs/select", { scale_id: scaleId, pack_id: packId }).then(function (res) {
      if (res.status === 200) {
        say("scaleActionMsg", "");
        return loadPacks(scaleId).then(refreshConfigAfterPackChange);
      }
      say("scaleActionMsg", (res.data && res.data.message) ? res.data.message : message(res));
      return loadPacks(scaleBefore);  // the pack did not change
    });
  }

  // With reinstall, the import sheet opens after the removal so that the pack file can be chosen again.
  function removeLocalPack(packId, reinstall) {
    if (!S.packsApiAvailable) { return; }
    call("POST", "/api/packs/remove", { pack_id: packId }).then(function (res) {
      if (res.status === 200) {
        say("scaleActionMsg", "");
        loadPacks(S.activeScaleId).then(refreshConfigAfterPackChange).then(function () {
          if (reinstall) { openPackSheet(null); }
        });
      } else {
        say("scaleActionMsg", (res.data && res.data.message) ? res.data.message : message(res));
      }
    });
  }

  /* ------------------------------------------------------------------
     2-Step Local .aimpack Import Sheet
     ------------------------------------------------------------------ */
  function packErrorExplanation(code, serverMessage) {
    var map = {
      PACK_SIGNATURE_INVALID: "The cryptographic signature did not verify against XLNC's bundled public key. This file may have been altered or signed by an unrecognized key.",
      PACK_VERIFY_FAILED: "The files of this pack did not verify.",
      PACK_HASH_MISMATCH: "One or more files inside this pack do not match the signed SHA-256 manifest.",
      PACK_ARCHIVE_UNSAFE: "This archive contains unsafe paths or symlinks and was blocked before extraction.",
      PACK_TOO_LARGE: "This pack exceeds the local 32 MiB upload limit.",
      PACK_SCHEMA_UNSUPPORTED: "This pack uses an unsupported schema or levels outside the supported range (L8–L12).",
      PACK_ID_RESERVED: "This pack ID is reserved by a shipped pack and cannot be overwritten.",
      PACK_ALREADY_INSTALLED: "This exact pack is already installed in your local store.",
      NO_TRUSTED_KEY: "No trusted XLNC public key is configured for this pack's signer key ID."
    };
    if (serverMessage) { return serverMessage; }
    return map[code] || "This file could not be verified as a valid local pack.";
  }

  function resetPackSheetToStepOne() {
    S.packSheetFile = null;
    S.packSheetBuffer = null;
    S.packSheetVerify = null;
    var kicker = byId("packSheetStepKicker");
    if (kicker) { kicker.textContent = "Step 1 of 2 · Local file verification"; }
    var s1 = byId("packStepSelect");
    var s2 = byId("packStepVerify");
    if (s1) { s1.hidden = false; }
    if (s2) { s2.hidden = true; }
    var inp = byId("packFileInput");
    if (inp) { inp.value = ""; }
    empty(byId("packVerifyResult"));
    say("packInstallMsg", "");
    var optBox = byId("packUnsignedOptInBox");
    var optCheck = byId("packUnsignedOptIn");
    if (optBox) { optBox.hidden = true; }
    if (optCheck) { optCheck.checked = false; }
    var bSw = byId("packInstallSwitchBtn");
    var bOnly = byId("packInstallOnlyBtn");
    var bUns = byId("packInstallUnsignedBtn");
    if (bSw) { bSw.hidden = true; bSw.disabled = false; }
    if (bOnly) { bOnly.hidden = true; bOnly.disabled = false; }
    if (bUns) { bUns.hidden = true; bUns.disabled = true; }
  }

  function openPackSheet(fileToVerify) {
    resetPackSheetToStepOne();
    openDialog(byId("packImportOverlay"), byId("packSheetClose"), closePackSheet);
    if (fileToVerify) { handlePackFileChosen(fileToVerify); }
  }

  function closePackSheet() {
    resetPackSheetToStepOne();
    closeDialog(byId("packImportOverlay"));
  }

  function renderPackMetaList(container, items) {
    var dl = make("dl", null, "pack-meta-dl");
    items.forEach(function (pair) {
      dl.appendChild(make("dt", pair[0]));
      var dd = make("dd", pair[1], pair[2] || "");
      dl.appendChild(dd);
    });
    container.appendChild(dl);
  }

  function renderPackVerifyResult(res) {
    var root = empty(byId("packVerifyResult"));
    var optBox = byId("packUnsignedOptInBox");
    var optCheck = byId("packUnsignedOptIn");
    var bSw = byId("packInstallSwitchBtn");
    var bOnly = byId("packInstallOnlyBtn");
    var bUns = byId("packInstallUnsignedBtn");
    if (optBox) { optBox.hidden = true; }
    if (optCheck) { optCheck.checked = false; }
    if (bSw) { bSw.hidden = true; bSw.disabled = false; }
    if (bOnly) { bOnly.hidden = true; bOnly.disabled = false; }
    if (bUns) { bUns.hidden = true; bUns.disabled = true; }

    var d = res.data || {};
    var card = make("div", null, "pack-verify-card");

    if (res.status === 404) {
      var b404 = make("div", null, "pack-verify-banner pack-verify-banner--refused");
      b404.appendChild(make("p", "Local pack verification endpoint unavailable", "pack-verify-banner-title"));
      b404.appendChild(make("p", "This server build does not expose /api/packs yet. Update the local backend to verify and install .aimpack files.", "pack-verify-banner-sub"));
      card.appendChild(b404);
      root.appendChild(card);
      return;
    }

    if (res.status !== 200 || d.ok !== true) {
      var code = d.code || (d.error && d.error.code) || "PACK_VERIFY_FAILED";
      var msgText = packErrorExplanation(code, d.message || (d.error && d.error.message));
      var errBanner = make("div", null, "pack-verify-banner pack-verify-banner--refused");
      errBanner.appendChild(make("p", "Pack refused — not installed", "pack-verify-banner-title"));
      errBanner.appendChild(make("p", code + ": " + msgText, "pack-verify-banner-sub"));
      card.appendChild(errBanner);
      if (Array.isArray(d.problems) && d.problems.length) {
        var ul = make("ul", null, "pack-problems-list");
        d.problems.forEach(function (pr) { ul.appendChild(make("li", String(pr))); });
        card.appendChild(ul);
      }
      root.appendChild(card);
      return;
    }

    S.packSheetVerify = d;
    var trust = String(d.trust || "UNSIGNED").toUpperCase();
    var isSigned = trust === "XLNC_SIGNED";
    var isUpdate = Array.isArray(d.would_supersede) && d.would_supersede.length > 0;
    var actionSummary = isUpdate
      ? ("Updates existing scale (supersedes " + d.would_supersede.join(", ") + ")")
      : "Adds a new measurement scale to your local library";

    if (isSigned) {
      var isPastValid = String(d.status_label || "").toUpperCase().indexOf("UPDATE") !== -1;
      var sBanner = make("div", null, "pack-verify-banner " + (isPastValid ? "pack-verify-banner--unsigned" : "pack-verify-banner--signed"));
      sBanner.appendChild(make("p", isPastValid ? "● XLNC Signed · Update available" : "✓ XLNC Signed · Verified offline", "pack-verify-banner-title"));
      sBanner.appendChild(make("p", isPastValid
        ? "Signature verified on this computer. Local clock is past the pack validity date; the scale is still runnable offline."
        : "Signature and SHA-256 manifest verified offline against XLNC's bundled public key.", "pack-verify-banner-sub"));
      card.appendChild(sBanner);

      renderPackMetaList(card, [
        ["Scale", (d.scale_name || d.scale_id) + (d.scale_id ? (" (" + d.scale_id + ")") : "")],
        ["Calibration", displayVersion(d) + (d.pack_id ? (" · " + d.pack_id) : "")],
        ["Covered levels", formatLevelList(d.levels)],
        ["Calibrated judges", typeof d.calibrated_identities_total === "number" ? String(d.calibrated_identities_total) : "See pack"],
        ["Signer key", d.key_id || "XLNC bundled key", "pack-meta-mono"],
        ["Valid through", formatUtcDate(d.valid_until_utc)],
        ["Action", actionSummary]
      ]);
      root.appendChild(card);

      if (bSw) { bSw.hidden = false; }
      if (bOnly) { bOnly.hidden = false; }
    } else {
      var uBanner = make("div", null, "pack-verify-banner pack-verify-banner--unsigned");
      uBanner.appendChild(make("p", "Unsigned pack (" + (d.status_label || "COMMUNITY / UNSIGNED") + ")", "pack-verify-banner-title"));
      uBanner.appendChild(make("p", "No XLNC signature found. Unsigned packs are not certified, validated, or credentialed.", "pack-verify-banner-sub"));
      card.appendChild(uBanner);

      renderPackMetaList(card, [
        ["Scale", (d.scale_name || d.scale_id) + (d.scale_id ? (" (" + d.scale_id + ")") : "")],
        ["Calibration", displayVersion(d) + (d.pack_id ? (" · " + d.pack_id) : "")],
        ["Covered levels", formatLevelList(d.levels)],
        ["Calibrated judges", typeof d.calibrated_identities_total === "number" ? String(d.calibrated_identities_total) : "See pack"],
        ["Trust status", d.status_label || "COMMUNITY / UNSIGNED"],
        ["Action", actionSummary]
      ]);
      root.appendChild(card);

      if (optBox) { optBox.hidden = false; }
      if (bUns) { bUns.hidden = false; bUns.disabled = true; }
    }
  }

  function handlePackFileChosen(file) {
    if (!file) { return; }
    S.packSheetFile = file;
    S.packSheetVerify = null;
    var kicker = byId("packSheetStepKicker");
    if (kicker) { kicker.textContent = "Step 2 of 2 · Verify & install"; }
    var s1 = byId("packStepSelect");
    var s2 = byId("packStepVerify");
    if (s1) { s1.hidden = true; }
    if (s2) { s2.hidden = false; }
    byId("packSheetDialog").focus();
    say("packFileName", file.name || "local.aimpack");
    say("packFileSize", formatFileBytes(file.size));
    say("packInstallMsg", "");
    empty(byId("packVerifyResult"));
    var loading = byId("packVerifyLoading");
    if (loading) { loading.hidden = false; }

    var reader = new FileReader();
    reader.onload = function () {
      S.packSheetBuffer = reader.result;
      callBinary("POST", "/api/packs/verify", S.packSheetBuffer).then(function (res) {
        if (loading) { loading.hidden = true; }
        renderPackVerifyResult(res);
      });
    };
    reader.onerror = function () {
      if (loading) { loading.hidden = true; }
      renderPackVerifyResult({ status: 400, data: { ok: false, code: "FILE_READ_FAILED", message: "Could not read the selected local file." } });
    };
    reader.readAsArrayBuffer(file);
  }

  function runPackInstall(options) {
    if (!S.packSheetBuffer) { return; }
    var allowUnsigned = !!(options && options.allowUnsigned);
    var switchAfter = !!(options && options.switchAfter);
    var headers = allowUnsigned ? { "X-AIM-Allow-Unsigned": "1" } : null;
    var bSw = byId("packInstallSwitchBtn");
    var bOnly = byId("packInstallOnlyBtn");
    var bUns = byId("packInstallUnsignedBtn");
    byId("packSheetDialog").focus();
    if (bSw) { bSw.disabled = true; }
    if (bOnly) { bOnly.disabled = true; }
    if (bUns) { bUns.disabled = true; }
    say("packInstallMsg", "");

    callBinary("POST", "/api/packs/install", S.packSheetBuffer, headers).then(function (res) {
      var d = res.data || {};
      if ((res.status === 201 || res.status === 200) && d.ok === true) {
        var newScaleId = d.scale_id || (S.packSheetVerify && S.packSheetVerify.scale_id) || S.activeScaleId;
        var newPackId = d.pack_id || (S.packSheetVerify && S.packSheetVerify.pack_id);
        if (switchAfter && newScaleId && newPackId) {
          return selectScaleAndPack(newScaleId, newPackId).then(function () {
            closePackSheet();
          });
        }
        return loadPacks(S.activeScaleId).then(function () {
          closePackSheet();
        });
      }
      var code = d.code || (d.error && d.error.code) || "PACK_INSTALL_FAILED";
      say("packInstallMsg", code + ": " + packErrorExplanation(code, d.message || (d.error && d.error.message)));
      if (bSw) { bSw.disabled = false; }
      if (bOnly) { bOnly.disabled = false; }
      if (bUns) { bUns.disabled = !(byId("packUnsignedOptIn") && byId("packUnsignedOptIn").checked); }
    });
  }


  /* ------------------------------------------------------------------
     Top-bar 3-Tab View Switcher, Live/Simulation Mode & API Key Setup
     ------------------------------------------------------------------ */
  // True for a server started with --mock. Such a server refuses live mode.
  function mockLocked() { return !!(S.cfg && S.cfg.mock_locked); }

  function syncModeChrome() {
    var demoLine = byId("demoLockBanner");
    if (demoLine) { demoLine.hidden = !mockLocked(); }
    var isSim = S.view === "simulation";
    var isMeasure = S.view === "measure";
    var preview = byId("simPreviewLine");
    if (preview) { preview.hidden = true; }
    var simBanner = byId("simulationBanner");
    if (simBanner) { simBanner.hidden = !isSim; }
    var sevSec = byId("severitySection");
    if (sevSec) { sevSec.hidden = !isSim; }
    var h0 = byId("h0");
    if (h0) { h0.textContent = "Connect API keys"; }
    var keyNote = byId("keyScreenNote");
    if (keyNote) { keyNote.hidden = isSim; }
    var pasteLive = byId("pasteKeyLive");
    if (pasteLive) { pasteLive.hidden = true; }
    var simBadge = byId("simKeyBadge");
    if (simBadge) {
      simBadge.textContent = S.keyOk ? (S.madeUp ? "Demo key active for simulation" : "Key ready for simulation") : "Click to set a made-up key";
    }
    syncKeyDrawerVisibility();
  }

  function switchBackendMode(demoFlag) {
    if (mockLocked()) { demoFlag = true; }
    S.live = !demoFlag;
    syncModeChrome();
    return call("POST", "/api/mode", { demo: !!demoFlag }).then(function (res) {
      if (res.status === 200 && res.data) {
        S.live = !res.data.provider.mock;
        if (S.cfg) { S.cfg.provider = res.data.provider; fillText(); }
        if (S.live && S.madeUp) {
          return syncKeysFromServer(false).then(function () { showKey(S.cfg.key); });
        }
      } else {
        S.live = !!(S.cfg && S.cfg.provider && !S.cfg.provider.mock);
        syncModeChrome();
      }
      updateContextRail();
      refresh();
    });
  }

  // Focus goes to the heading of the new view, except where the caller places it.
  function setView(viewName, keepFocus) {
    if (viewName === "measure" && mockLocked()) { viewName = "simulation"; }
    S.view = viewName;
    var mainEl = byId("workbenchMain");
    if (mainEl) { mainEl.setAttribute("data-view", viewName); }
    var accKeys = byId("accessConnectedKeys");
    if (accKeys) { accKeys.hidden = viewName !== "access"; }
    if (viewName === "access") { renderProviderKeys(); }
    var navHighlight = viewName === "panel" ? "measure" : viewName;
    Array.prototype.forEach.call(document.querySelectorAll(".nav-tab"), function (btn) {
      var active = btn.getAttribute("data-view-target") === navHighlight;
      if (active) { btn.setAttribute("aria-current", "page"); } else { btn.removeAttribute("aria-current"); }
    });
    if (viewName === "panel") {
      drawLevels();
      drawJudges();
      updatePackSummaryDisplays();
    }
    if (viewName === "measure") {
      switchBackendMode(false);
    } else if (viewName === "simulation") {
      switchBackendMode(true);
    } else {
      syncModeChrome();
    }
    window.scrollTo(0, 0);
    if (!keepFocus) { focusView(viewHeading()); }
  }

  // Back returns focus to the control that opened the view.
  function openView(viewName, opener) {
    S.viewOpener = opener;
    setView(viewName);
  }

  function closeView() {
    var opener = S.viewOpener;
    S.viewOpener = null;
    setView("measure");
    if (opener) { opener.focus(); }
  }

  // The first view of a page load. The server says whether it is locked to mock and whether the key is made up.
  function openFirstView() {
    if (mockLocked() || S.madeUp) {
      setView("simulation", true);
    } else if (S.cfg.provider && S.cfg.provider.mock) {
      setView("measure", true);
    } else {
      syncModeChrome();
      refresh();
    }
  }

  Array.prototype.forEach.call(document.querySelectorAll(".nav-tab"), function (btn) {
    btn.addEventListener("click", function () {
      S.viewOpener = null;
      setView(btn.getAttribute("data-view-target"));
    });
  });

  function connectedProviderList() {
    if (!Array.isArray(S.keys) || !S.keys.length) { return []; }
    var anyExplicit = S.keys.some(function (k) { return k && k.explicit_connected; });
    return S.keys.filter(function (k) {
      if (!k) { return false; }
      if (anyExplicit) { return !!k.explicit_connected; }
      return !!k.key_present;
    });
  }

  function hasAnyLiveKey() {
    if (S.madeUp) { return false; }
    var connected = connectedProviderList();
    return connected.length > 0 || !!S.keyOk;
  }

  function connectedSummaryLabel() {
    var connected = connectedProviderList();
    if (!connected.length) {
      return S.keyOk ? "Venice.ai connected" : "Add an API key to begin";
    }
    if (connected.length === 1) {
      return connected[0].label + " connected";
    }
    return connected.length + " providers connected";
  }

  function syncKeyDrawerVisibility() {
    var drawer = byId("keyDrawer");
    var btn = byId("keyDrawerBtn");
    if (!drawer) { return; }
    var hasLiveKey = hasAnyLiveKey();
    if (S.view === "measure" && !hasLiveKey && !S.keyDrawerDismissed) {
      drawer.hidden = false;
    } else if (hasLiveKey && S.keyDrawerDismissed) {
      drawer.hidden = true;
    } else if (S.view !== "measure" && S.view !== "access") {
      drawer.hidden = true;
    }
    if (btn) { btn.setAttribute("aria-expanded", String(!drawer.hidden)); }
  }

  function toggleKeyDrawer(forceOpen) {
    var drawer = byId("keyDrawer");
    var btn = byId("keyDrawerBtn");
    if (!drawer || !btn) { return; }
    var open = forceOpen !== undefined ? !!forceOpen : drawer.hidden;
    if (!open) { S.keyDrawerDismissed = true; } else { S.keyDrawerDismissed = false; }
    drawer.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open) {
      renderProviderKeys();
      var inp = byId("keyPaste");
      if (inp) { inp.value = ""; }
      var pinp = byId("providerKeyInput");
      if (pinp) { pinp.value = ""; }
      if (S.activeKeyProvider === "venice" && inp) { inp.focus(); }
    }
  }

  byId("keyDrawerBtn").addEventListener("click", function () {
    if (S.view !== "measure" && S.view !== "access") { setView("measure", true); }
    toggleKeyDrawer(true);
  });
  byId("keyDrawerClose").addEventListener("click", function () { toggleKeyDrawer(false); });
  byId("keyReplaceBtn").addEventListener("click", function () {
    if (S.view !== "measure" && S.view !== "access") { setView("measure", true); }
    toggleKeyDrawer(true);
  });
  byId("keyForgetQuickBtn").addEventListener("click", function () {
    var connected = connectedProviderList();
    if (connected.length === 1 && connected[0].provider !== "venice") {
      forgetProviderById(connected[0].provider);
      return;
    }
    var forgetBtn = byId("keyForget");
    if (forgetBtn) { forgetBtn.click(); }
  });
  var accManageBtn = byId("accessManageKeysBtn");
  if (accManageBtn) {
    accManageBtn.addEventListener("click", function () {
      toggleKeyDrawer(true);
    });
  }
  byId("inspectPanelBtn").addEventListener("click", function () { openView("panel", this); });
  if (byId("panelReenableAll")) {
    byId("panelReenableAll").addEventListener("click", function () {
      S.disabledJudges = {};
      applyActivePicked();
      drawJudges();
      updatePackSummaryDisplays();
      refresh();
      focusView(byId("judgeCaption"));
    });
  }
  byId("panelBackBtn").addEventListener("click", closeView);
  byId("openSeatScorerLink").addEventListener("click", function () { openView("seats", this); });
  byId("seatBackBtn").addEventListener("click", closeView);

  function updateKeyPill() {
    var btn = byId("keyDrawerBtn");
    var lbl = byId("keyPillLabel");
    var alertMark = byId("keyPillAlert");
    var savedBar = byId("keySavedBar");
    var savedLbl = byId("keySavedLabel");
    var locked = mockLocked();
    var hasLiveKey = hasAnyLiveKey() && !locked;
    var banner = byId("keyStepBanner");
    var runNote = byId("runKeyNote");
    var runBtn = byId("runBtn");
    var needsKey = S.live && !hasLiveKey && !(S.madeUp && S.keyOk);
    if (banner) { banner.hidden = !needsKey; }
    if (runNote) { runNote.hidden = !needsKey; }
    if (runBtn && needsKey) { runBtn.disabled = true; }
    if (savedBar) {
      savedBar.hidden = !hasLiveKey;
      if (savedLbl && hasLiveKey) {
        savedLbl.textContent = connectedSummaryLabel();
      }
    }
    if (btn && lbl) {
      btn.hidden = hasLiveKey || locked;
      if (S.madeUp && S.keyOk) {
        btn.className = "key-pill is-set";
        lbl.textContent = "Simulation key";
        if (alertMark) { alertMark.hidden = true; }
      } else if (needsKey) {
        btn.className = "key-pill is-error";
        lbl.textContent = "Add an API key to begin";
        if (alertMark) { alertMark.hidden = false; }
        btn.hidden = false;
      } else {
        btn.className = "key-pill";
        lbl.textContent = "Connect API key";
        if (alertMark) { alertMark.hidden = true; }
      }
    }
    var simBadge = byId("simKeyBadge");
    if (simBadge) {
      simBadge.textContent = S.keyOk ? (S.madeUp ? "Demo key active for simulation" : "Key ready for simulation") : "Click to set a made-up key";
    }
  }

  function findProviderSpec(providerId) {
    for (var i = 0; i < S.keys.length; i++) {
      if (S.keys[i].provider === providerId) { return S.keys[i]; }
    }
    return null;
  }

  function openProviderEditor(providerId) {
    var spec = findProviderSpec(providerId);
    if (!spec) { return; }
    S.activeKeyProvider = providerId;
    var veniceGrid = byId("veniceKeyGrid");
    var editor = byId("providerKeyEditor");
    var statusEl = byId("providerEditorStatus");
    if (statusEl) { statusEl.textContent = ""; }
    if (providerId === "venice") {
      if (editor) { editor.hidden = true; }
      if (veniceGrid) { veniceGrid.hidden = false; }
      var vp = byId("keyPaste");
      if (vp) { vp.value = ""; vp.focus(); }
      return;
    }
    if (veniceGrid) { veniceGrid.hidden = true; }
    if (!editor) { return; }
    editor.hidden = false;
    say("providerEditorTitle", (spec.key_present ? "Replace " : "Connect ") + spec.label + " key");
    say("providerEditorNote", "Judges calibrated on Venice.ai and routed through " + spec.label + " will display a clear non-Venice host notice on the measurement result.");
    say("providerPasteLegend", "Paste " + spec.label + " key for this session");
    say("providerKeyLabel", spec.label + " API key");
    var urlWrap = byId("providerBaseUrlWrap");
    var urlInput = byId("providerBaseUrl");
    if (urlWrap && urlInput) {
      urlWrap.hidden = !spec.supports_base_url;
      urlInput.value = spec.base_url || "";
    }
    var envInput = byId("providerEnvName");
    if (envInput) { envInput.value = spec.env_name || ""; }
    var keyInput = byId("providerKeyInput");
    if (keyInput) { keyInput.value = ""; }
    var forgetBtn = byId("providerKeyForget");
    if (forgetBtn) { forgetBtn.hidden = !spec.key_present; }
    if (spec.supports_base_url && urlInput && !urlInput.value) {
      urlInput.focus();
    } else if (keyInput) {
      keyInput.focus();
    }
  }

  function applyKeysUpdate(keysArr, collapseOnSave) {
    if (Array.isArray(keysArr)) {
      S.keys = keysArr;
      if (S.cfg) { S.cfg.keys = keysArr; }
    }
    var any = connectedProviderList().length > 0;
    S.keyOk = any || S.madeUp || !!(S.cfg && S.cfg.key && S.cfg.key.key_present);
    var venice = findProviderSpec("venice");
    if (venice && venice.key_present) {
      S.keySource = venice.source;
      S.keyEnvName = venice.env_name;
    } else if (any) {
      var first = connectedProviderList()[0];
      S.keySource = first.source;
      S.keyEnvName = first.env_name;
    } else {
      S.keySource = null;
      S.keyEnvName = null;
    }
    if (collapseOnSave && !S.madeUp) {
      var vp = byId("keyPaste");
      if (vp) { vp.value = ""; }
      var pi = byId("providerKeyInput");
      if (pi) { pi.value = ""; }
      var ed = byId("providerKeyEditor");
      if (ed) { ed.hidden = true; }
      var vg = byId("veniceKeyGrid");
      if (vg) { vg.hidden = false; }
      S.activeKeyProvider = "venice";
      S.keyDrawerDismissed = true;
      var drawer = byId("keyDrawer");
      if (drawer) { drawer.hidden = true; }
    }
    renderProviderKeys();
    updateKeyPill();
    syncKeyDrawerVisibility();
    updateContextRail();
    refresh();
  }

  function syncKeysFromServer(collapseOnSave) {
    return call("GET", "/api/config").then(function (res) {
      if (res.status === 200 && res.data) {
        if (S.cfg) {
          S.cfg.key = res.data.key;
          S.cfg.keys = res.data.keys || [];
        }
        S.madeUp = !!res.data.made_up;
        applyKeysUpdate(res.data.keys || [], collapseOnSave);
      }
    });
  }

  // The server answers a made-up key with demo mode, so the page goes there too.
  function showDemoIfMadeUp() {
    if (S.madeUp && S.view !== "simulation") { setView("simulation"); }
  }

  function forgetProviderById(providerId) {
    call("POST", "/api/keys/forget", { provider: providerId }).then(function (res) {
      if (res.status === 200) {
        S.judges = [];
        S.judge = null;
        syncKeysFromServer(false).then(function () {
          var spec = findProviderSpec(providerId);
          var lbl = spec ? spec.label : providerId;
          if (spec && spec.key_present && spec.source === "env") {
            say("keyStatus", "Session key forgotten for " + lbl + ". The environment variable " + spec.env_name + " is still set.");
          } else {
            say("keyStatus", lbl + " key forgotten for this session.");
          }
        });
      } else {
        say("keyStatus", message(res));
      }
    });
  }

  function useProviderEnvQuick(providerId) {
    var spec = findProviderSpec(providerId);
    if (!spec) { return; }
    if (spec.supports_base_url && !spec.base_url) {
      openProviderEditor(providerId);
      return;
    }
    var payload = { provider: providerId, env_name: spec.env_name };
    if (spec.supports_base_url && spec.base_url) { payload.base_url = spec.base_url; }
    call("POST", "/api/keys/env", payload).then(function (res) {
      if (res.status === 200) {
        syncKeysFromServer(true);
      } else {
        say("keyStatus", message(res));
      }
    });
  }

  function buildProviderListInto(ulEl, isAccessSummary) {
    if (!ulEl) { return; }
    empty(ulEl);
    var list = S.keys || [];
    if (!list.length) { return; }
    list.forEach(function (k) {
      var li = make("li", null, "provider-key-row" + (k.key_present ? " is-connected" : ""));
      var info = make("div", null, "provider-key-info");
      var titleRow = make("div", null, "provider-key-title-row");
      titleRow.appendChild(make("span", k.label, "provider-key-name"));
      if (k.is_default) {
        titleRow.appendChild(make("span", "Default", "provider-default-tag"));
      }
      var statusPill = make("span", null, "provider-status-pill " + (k.key_present ? "provider-status-pill--ok" : "provider-status-pill--idle"));
      var glyph = make("span", k.key_present ? "✓" : "○");
      glyph.setAttribute("aria-hidden", "true");
      statusPill.appendChild(glyph);
      var statusText = k.key_present
        ? (k.source === "env" ? ("Connected (env: " + k.env_name + ")") : "Connected (session)")
        : "Not connected";
      statusPill.appendChild(make("span", statusText));
      titleRow.appendChild(statusPill);
      info.appendChild(titleRow);

      if (k.supports_base_url && k.base_url) {
        info.appendChild(make("span", "Endpoint: " + k.base_url, "provider-key-meta"));
      } else if (!k.key_present && k.env_present) {
        info.appendChild(make("span", "Environment variable " + k.env_name + " detected", "provider-key-meta"));
      }
      li.appendChild(info);

      var actions = make("div", null, "provider-key-actions");
      if (isAccessSummary) {
        var manageBtn = make("button", k.key_present ? "Replace" : "Connect", "btn-quiet provider-row-btn");
        manageBtn.type = "button";
        manageBtn.addEventListener("click", function () {
          toggleKeyDrawer(true);
          openProviderEditor(k.provider);
        });
        actions.appendChild(manageBtn);
        if (k.key_present) {
          var fBtn = make("button", "Forget", "btn-quiet provider-row-btn");
          fBtn.type = "button";
          fBtn.addEventListener("click", function () { forgetProviderById(k.provider); });
          actions.appendChild(fBtn);
        }
      } else {
        if (!k.key_present && k.env_present) {
          var envBtn = make("button", "Use " + k.env_name, "btn-quiet provider-row-btn");
          envBtn.type = "button";
          envBtn.addEventListener("click", function () { useProviderEnvQuick(k.provider); });
          actions.appendChild(envBtn);
        }
        var editBtn = make("button", k.key_present ? "Replace" : "Connect", "btn-quiet provider-row-btn");
        editBtn.type = "button";
        editBtn.addEventListener("click", function () { openProviderEditor(k.provider); });
        actions.appendChild(editBtn);
        if (k.key_present) {
          var forgetBtn = make("button", "Forget", "btn-quiet provider-row-btn");
          forgetBtn.type = "button";
          forgetBtn.addEventListener("click", function () { forgetProviderById(k.provider); });
          actions.appendChild(forgetBtn);
        }
      }
      li.appendChild(actions);
      ulEl.appendChild(li);
    });
  }

  function renderProviderKeys() {
    buildProviderListInto(byId("providerKeyList"), false);
    buildProviderListInto(byId("accessProviderList"), true);
  }

  var pSaveBtn = byId("providerKeySave");
  if (pSaveBtn) {
    pSaveBtn.addEventListener("click", function () {
      var providerId = S.activeKeyProvider;
      var spec = findProviderSpec(providerId);
      if (!spec) { return; }
      var keyInp = byId("providerKeyInput");
      var typed = keyInp ? keyInp.value : "";
      if (keyInp) { keyInp.value = ""; }
      var payload = { provider: providerId, api_key: typed };
      if (spec.supports_base_url) {
        var urlInp = byId("providerBaseUrl");
        payload.base_url = urlInp ? urlInp.value.trim() : "";
      }
      call("POST", "/api/keys", payload).then(function (res) {
        typed = "";
        if (res.status === 200) {
          say("providerEditorStatus", "");
          syncKeysFromServer(true).then(showDemoIfMadeUp);
        } else {
          say("providerEditorStatus", message(res));
        }
      });
    });
  }

  var pEnvBtn = byId("providerEnvUse");
  if (pEnvBtn) {
    pEnvBtn.addEventListener("click", function () {
      var providerId = S.activeKeyProvider;
      var spec = findProviderSpec(providerId);
      if (!spec) { return; }
      var envInp = byId("providerEnvName");
      var payload = { provider: providerId, env_name: envInp ? envInp.value.trim() : "" };
      if (spec.supports_base_url) {
        var urlInp = byId("providerBaseUrl");
        payload.base_url = urlInp ? urlInp.value.trim() : "";
      }
      call("POST", "/api/keys/env", payload).then(function (res) {
        if (res.status === 200) {
          say("providerEditorStatus", "");
          syncKeysFromServer(true).then(showDemoIfMadeUp);
        } else {
          say("providerEditorStatus", message(res));
        }
      });
    });
  }

  var pForgetBtn = byId("providerKeyForget");
  if (pForgetBtn) {
    pForgetBtn.addEventListener("click", function () {
      var providerId = S.activeKeyProvider;
      var ed = byId("providerKeyEditor");
      if (ed) { ed.hidden = true; }
      var vg = byId("veniceKeyGrid");
      if (vg) { vg.hidden = false; }
      S.activeKeyProvider = "venice";
      forgetProviderById(providerId);
    });
  }

  var pCancelBtn = byId("providerEditorCancel");
  if (pCancelBtn) {
    pCancelBtn.addEventListener("click", function () {
      var pi = byId("providerKeyInput");
      if (pi) { pi.value = ""; }
      var ed = byId("providerKeyEditor");
      if (ed) { ed.hidden = true; }
      var vg = byId("veniceKeyGrid");
      if (vg) { vg.hidden = false; }
      S.activeKeyProvider = "venice";
    });
  }

  /* ------------------------------------------------------------------
     Measure Intent Switcher (Mode A: Standard vs Mode B: Evaluate Performer (LLM, Robot, Human))
     ------------------------------------------------------------------ */
  function setMeasureMode(mode) {
    S.measureMode = mode === "compare" ? "compare" : "standard";
    Array.prototype.forEach.call(document.querySelectorAll(".mode-tab"), function (btn) {
      btn.setAttribute("aria-selected", String(btn.getAttribute("data-mode") === S.measureMode));
    });
    byId("standardFlow").hidden = S.measureMode !== "standard";
    byId("compareFlow").hidden = S.measureMode !== "compare";
    if (S.measureMode === "compare") {
      renderSavedStandardsDropdown();
      if (S.cmpModels.length === 0) {
        S.cmpModels = [
          { name: "Candidate A", samples: [""] },
          { name: "Candidate B", samples: [""] }
        ];
        renderCompareModels();
      }
      carryLimitsToCompare();
      if (S.cmpStep === 1) { drawCompareReview(); }
    }
    refresh();
  }

  Array.prototype.forEach.call(document.querySelectorAll(".mode-tab"), function (btn) {
    btn.addEventListener("click", function () {
      setMeasureMode(btn.getAttribute("data-mode"));
    });
  });

  /* ------------------------------------------------------------------
     Stopping Rules Synchronization
     ------------------------------------------------------------------ */
  function validateCostInput() {
    var costCheck = byId("stopCostCheck");
    var costSel = byId("stopCostSelect");
    var costInput = byId("maxDollars");
    if (!costCheck || !costCheck.checked || !costSel || costSel.value !== "custom") {
      say("stopCostError", "");
      return true;
    }
    var raw = costInput.value.trim();
    if (!raw || !/^[0-9]+(\.[0-9]{1,2})?$/.test(raw) || Number(raw) <= 0) {
      say("stopCostError", "Enter a positive dollar amount.");
      return false;
    }
    say("stopCostError", "");
    return true;
  }

  function timeLimitUsable(raw) {
    return /^[0-9]+(\.[0-9]+)?$/.test(raw) && isFinite(Number(raw)) && Number(raw) > 0;
  }

  /* The cost and time limits of Compare (cmp) and of active scoring (active). They are on until someone turns them
     off. Returns the request fields, or null with the reason on the page. A limit that is on is never left out. */
  function readLimits(prefix) {
    var out = {};
    var error = "";
    if (byId(prefix + "CostCheck").checked) {
      var dollars = byId(prefix + "MaxDollars").value.trim();
      var table = byId(prefix + "CostTable").value.trim();
      if (!/^[0-9]+(\.[0-9]{1,2})?$/.test(dollars)) {
        error = "Enter a dollar amount, such as 5.00.";
      } else if (table) {
        out.max_dollars = Number(dollars);
        out.cost_table = table;
      } else if (S.live) {
        error = "Enter the path of a local cost table, or turn the cost limit off.";
      }
    }
    if (byId(prefix + "TimeCheck").checked) {
      var minutes = byId(prefix + "MaxMinutes").value.trim();
      if (timeLimitUsable(minutes)) { out.max_seconds = Number(minutes) * 60; }
      else { error = error || "Enter a positive number of minutes, such as 60."; }
    }
    say(prefix + "LimitError", error);
    return error ? null : out;
  }

  function limitsText(prefix) {
    var parts = [];
    // A demo run without a cost table has no prices: readLimits sends no dollar limit, so none is shown.
    if (byId(prefix + "CostCheck").checked && (S.live || byId(prefix + "CostTable").value.trim())) {
      parts.push("$" + byId(prefix + "MaxDollars").value.trim());
    }
    if (byId(prefix + "TimeCheck").checked) { parts.push(byId(prefix + "MaxMinutes").value.trim() + " min"); }
    return parts.join(" and ") || "None";
  }

  // Limits set for Measure a sample are the starting limits of Compare until someone edits them there.
  function carryLimitsToCompare() {
    if (S.cmpLimitsEdited) { return; }
    var table = byId("costTable").value.trim();
    if (table) { byId("cmpCostTable").value = table; }
    if (byId("stopCostCheck").checked && validateCostInput()) { byId("cmpMaxDollars").value = byId("maxDollars").value.trim(); }
  }

  ["CostCheck", "MaxDollars", "CostTable", "TimeCheck", "MaxMinutes"].forEach(function (name) {
    ["cmp", "active"].forEach(function (prefix) {
      byId(prefix + name).addEventListener("change", function () {
        if (prefix === "cmp") { S.cmpLimitsEdited = true; drawCompareReview(); }
        readLimits(prefix);
      });
    });
  });

  function validateTimeInput() {
    var timeCheck = byId("stopTimeCheck");
    var timeSel = byId("stopTimeSelect");
    var ok = !timeCheck || !timeCheck.checked || !timeSel || timeSel.value !== "custom" ||
      timeLimitUsable(byId("maxSeconds").value.trim());
    say("stopTimeError", ok ? "" : "Enter a positive number of seconds, such as 300.");
    return ok;
  }

  function syncStoppingControls() {
    var certCheck = byId("stopCertaintyCheck");
    var certSel = byId("certainty");
    if (certCheck && certSel) {
      if (!certCheck.checked) {
        certSel.value = "";
        certSel.disabled = true;
      } else {
        certSel.disabled = false;
        if (!certSel.value) { certSel.value = "95%"; }
      }
    }

    var costCheck = byId("stopCostCheck");
    var costCtrl = byId("stopCostControl");
    var costSel = byId("stopCostSelect");
    var costWrap = byId("stopCostCustomWrap");
    var costInput = byId("maxDollars");
    var costTableRow = byId("costTableRow");
    if (costCheck && costCtrl && costSel && costWrap && costInput) {
      costCtrl.hidden = !costCheck.checked;
      if (costTableRow) { costTableRow.hidden = !costCheck.checked; }
      if (!costCheck.checked) {
        costInput.value = "";
        say("stopCostError", "");
      } else if (costSel.value === "custom") {
        costWrap.hidden = false;
        validateCostInput();
      } else {
        costWrap.hidden = true;
        costInput.value = costSel.value;
        say("stopCostError", "");
      }
    }

    var timeCheck = byId("stopTimeCheck");
    var timeCtrl = byId("stopTimeControl");
    var timeSel = byId("stopTimeSelect");
    var timeWrap = byId("stopTimeCustomWrap");
    var timeInput = byId("maxSeconds");
    if (timeCheck && timeCtrl && timeSel && timeWrap && timeInput) {
      timeCtrl.hidden = !timeCheck.checked;
      if (!timeCheck.checked) {
        timeInput.value = "";
      } else if (timeSel.value === "custom") {
        timeWrap.hidden = false;
      } else {
        timeWrap.hidden = true;
        timeInput.value = timeSel.value;
      }
      validateTimeInput();
    }
    updateContextRail();
  }

  function stoppingSummaryText() {
    var parts = [];
    var certVal = byId("certainty") ? byId("certainty").value : "";
    var sName = getScaleDisplay().shortName;
    if (certVal === "full" || certVal === "95" || certVal === "95%") { parts.push("95% " + sName + " certainty"); }
    else if (certVal === "fast" || certVal === "80" || certVal === "80%") { parts.push("80% " + sName + " certainty"); }
    else if (certVal === "strict" || certVal === "99" || certVal === "99%") { parts.push("99% " + sName + " certainty"); }
    else { parts.push("Fixed reads"); }

    var maxD = byId("maxDollars") ? byId("maxDollars").value.trim() : "";
    if (byId("stopCostCheck") && byId("stopCostCheck").checked && maxD) {
      parts.push("$" + maxD + " max");
    }
    var maxS = byId("maxSeconds") ? byId("maxSeconds").value.trim() : "";
    if (byId("stopTimeCheck") && byId("stopTimeCheck").checked && timeLimitUsable(maxS)) {
      var secs = Number(maxS);
      if (secs >= 60 && secs % 60 === 0) {
        parts.push(String(secs / 60) + " min max");
      } else {
        parts.push(maxS + " s max");
      }
    }
    return parts.join(" · ");
  }

  /* Domain DIF filtering for the Passive MHC v3.0 bank */
  var difState = { selection: "auto", open: { sample: false, review: false, context: false }, signature: null };

  function difConfig() {
    var cfg = S.cfg;
    if (!cfg || !cfg.domain_filter || !cfg.item_bank || !cfg.item_bank.present ||
        cfg.item_bank.bank_id !== "mhc_passive_narrowband_v3") { return null; }
    if (S.measureMode === "compare") { return null; }
    return cfg.domain_filter;
  }

  function difConfigCompare() {
    var cfg = S.cfg;
    if (!cfg || !cfg.domain_filter || !cfg.item_bank || !cfg.item_bank.present ||
        cfg.item_bank.bank_id !== "mhc_passive_narrowband_v3") { return null; }
    return cfg.domain_filter;
  }

  function cmpDomainForText(text) {
    var cfg = difConfigCompare();
    if (!cfg) { return null; }
    var mode = difState.selection === "auto" ? "auto" : "manual";
    var domain = mode === "auto" ? difDetect(text, cfg.detector) : (difState.selection || "general");
    return { domain_mode: mode, domain: domain };
  }

  function difText() {
    if (isPortfolioMode()) { return collectPortfolioTexts().join("\n"); }
    var el = document.getElementById("ratedText");
    return el && typeof el.value === "string" ? el.value : "";
  }

  function difDetect(text, detector) {
    if (!detector || !text) { return "general"; }
    var lower = String(text).toLowerCase();
    var separated = "";
    for (var i = 0; i < lower.length; i++) {
      var code = lower.charCodeAt(i);
      separated += ((code >= 97 && code <= 122) || (code >= 48 && code <= 57)) ? lower.charAt(i) : " ";
    }
    var normalized = " " + separated.split(" ").filter(function (part) { return part.length > 0; }).join(" ") + " ";
    var best = 0;
    var winners = [];
    Object.keys(detector.vocabulary).forEach(function (domain) {
      var score = 0;
      detector.vocabulary[domain].forEach(function (word) {
        if (normalized.indexOf(" " + word + " ") !== -1) { score += 1; }
      });
      if (score > best) { best = score; winners = [domain]; }
      else if (score === best && score > 0) { winners.push(domain); }
    });
    return best >= detector.min_signals && winners.length === 1 ? winners[0] : "general";
  }

  function difLabel(domain) {
    var labels = {
      general: "General / undetected",
      banking_model_risk: "Banking Model Risk",
      clinical_protocols: "Clinical Protocols",
      multi_agent_rfcs: "Multi-Agent RFCs",
      robotics_control: "Robotics Control"
    };
    return labels[domain] || String(domain || "");
  }

  function difCurrent() {
    var cfg = difConfig();
    if (!cfg) { return null; }
    var text = difText();
    var detected = difDetect(text, cfg.detector);
    var mode = difState.selection === "auto" ? "auto" : "manual";
    var active = mode === "auto" ? detected : (difState.selection || "general");
    var data = cfg.breakdowns[active];
    if (!data) { return null; }
    return {
      domain_mode: mode,
      domain_detected: detected,
      domain_active: active,
      items_active: data.items_active,
      items_routed_around: data.items_routed_around,
      total: cfg.total_items,
      hasText: text.trim().length > 0
    };
  }

  function difSummary(d) {
    var m = d.items_active.length;
    var n = d.items_routed_around.length;
    var core = d.items_active.filter(function (x) { return x.tier === "core"; }).length;
    var conditional = m - core;
    if (d.domain_active === "general") {
      return "Using " + m + " of " + d.total + " items · " + n + " routed around (domain not specified)";
    }
    if (n === 0) {
      return "Using all " + d.total + " items (" + core + " core, " + conditional + " conditional) · 0 routed around";
    }
    return "Using " + m + " of " + d.total + " items · " + n + " routed around for Domain DIF";
  }

  function difBreakdown(d) {
    var region = make("div", null, "dif-breakdown");
    var m = d.items_active.length;
    var n = d.items_routed_around.length;
    var total = m + n;
    region.appendChild(make("div", "v3.0 Passive MHC Bank · " + total + " calibrated items", "dif-breakdown-header"));

    var routed = make("div", null, "dif-section");
    routed.appendChild(make("div", "Routed around (" + n + ")", n ? "dif-section-title dif-routed" : "dif-section-title"));
    if (n > 0) {
      var list = make("ul", null, "dif-routed-list");
      d.items_routed_around.forEach(function (item) {
        var li = make("li");
        li.appendChild(make("code", item.id, "dif-id"));
        li.appendChild(document.createTextNode(" · "));
        li.appendChild(make("span", "Routed around", "dif-routed"));
        li.appendChild(document.createTextNode(" · " + item.reason));
        list.appendChild(li);
      });
      routed.appendChild(list);
    } else {
      var conditionalTotal = d.items_active.filter(function (x) { return x.tier === "conditional"; }).length;
      routed.appendChild(make("p", "No items routed around. All " + conditionalTotal + " conditional items are active.", "dif-empty"));
    }

    var active = make("div", null, "dif-section");
    var activeTitle = make("div", null, "dif-section-title");
    activeTitle.appendChild(make("span", "Active items (" + m + ")"));
    activeTitle.appendChild(make("span", " · Used", "dif-used"));
    active.appendChild(activeTitle);
    [["core", "Core items", "unconditional"], ["conditional", "Conditional items", "active"]].forEach(function (group) {
      var items = d.items_active.filter(function (x) { return x.tier === group[0]; });
      var wrap = make("div", null, "dif-group");
      wrap.appendChild(make("div", group[1] + " (" + items.length + " " + group[2] + ")", "dif-group-title"));
      var ul = make("ul", null, "dif-chips");
      items.forEach(function (item) {
        var li = make("li", null, "dif-chip");
        li.setAttribute("title", item.id + " · Used");
        li.appendChild(make("code", item.id, "dif-id"));
        ul.appendChild(li);
      });
      if (items.length) { wrap.appendChild(ul); }
      else { wrap.appendChild(make("p", "None", "dif-empty")); }
      active.appendChild(wrap);
    });
    region.appendChild(routed);
    region.appendChild(active);
    region.appendChild(make("p", "Items flagged for Differential Item Functioning (DIF) in the active domain are excluded from adaptive selection to prevent domain bias.", "dif-caption"));
    return region;
  }

  function difToggle(where, label, region) {
    var btn = make("button", label, "dif-link");
    btn.type = "button";
    region.id = "difBreakdown-" + where;
    region.hidden = !difState.open[where];
    btn.setAttribute("aria-controls", region.id);
    btn.setAttribute("aria-expanded", difState.open[where] ? "true" : "false");
    btn.addEventListener("click", function () {
      difState.open[where] = !difState.open[where];
      region.hidden = !difState.open[where];
      btn.setAttribute("aria-expanded", difState.open[where] ? "true" : "false");
    });
    return btn;
  }

  function difAppendSummary(dl, where) {
    var d = null;
    if (where === "context" && S.screen === 4 && S.measureMode === "standard" &&
        S.report && S.report.scoring_mode === "holistic") {
      return;  // one overall prompt was used, so no item was used or routed around
    }
    if (where === "context" && S.screen === 4 && S.measureMode === "standard" &&
        S.report && S.report.domain_active && Array.isArray(S.report.items_active) &&
        Array.isArray(S.report.items_routed_around) &&
        S.report.item_bank_id === "mhc_passive_narrowband_v3") {
      d = S.report;
    } else {
      d = difCurrent();
    }
    if (!d) { return; }
    var dt = make("dt", "Domain DIF", "dif-summary-key");
    var dd = make("dd", null, "dif-summary-cell");
    var line = make("div", null, "dif-summary-line");
    var value = make("span", difLabel(d.domain_active) + " (" + d.domain_mode + ") · " +
      d.items_active.length + " used, " + d.items_routed_around.length + " routed around", "dif-summary-value");
    value.setAttribute("title", d.domain_active);
    var region = difBreakdown(d);
    line.appendChild(value);
    line.appendChild(difToggle(where, "View items", region));
    dd.appendChild(line);
    dd.appendChild(region);
    dl.appendChild(dt);
    dl.appendChild(dd);
  }

  function difRender() {
    var box = document.getElementById("domainDif");
    if (!box || !box.appendChild) { return; }
    var d = difCurrent();
    box.hidden = !d;
    if (!d) {
      difState.signature = null;
      return;
    }
    var anchor = document.getElementById(isPortfolioMode() ? "portfolioPaste" : "ratedText");
    if (anchor && anchor.parentNode && anchor.nextSibling !== box) {
      anchor.parentNode.insertBefore(box, anchor.nextSibling);
    }
    var select = document.getElementById("domainSelect");
    var status = document.getElementById("domainDetected");
    var manual = document.getElementById("domainManual");
    var reset = document.getElementById("domainReset");
    select.value = difState.selection;
    select.setAttribute("title", difState.selection);
    status.hidden = !(d.domain_mode === "auto" && d.hasText);
    status.textContent = status.hidden ? "" : "Detected: " + difLabel(d.domain_detected);
    status.setAttribute("title", d.domain_detected);
    manual.hidden = d.domain_mode !== "manual";
    reset.hidden = d.domain_mode !== "manual";
    document.getElementById("domainDifSummary").textContent = difSummary(d);

    var signature = JSON.stringify([d.domain_active, d.items_active, d.items_routed_around]);
    var old = document.getElementById("difBreakdown-sample");
    if (!old || difState.signature !== signature) {
      var region = difBreakdown(d);
      var button = difToggle("sample", "Details", region);
      button.id = "domainDifDetails";
      var previous = document.getElementById("domainDifDetails");
      var hadFocus = previous && document.activeElement === previous;
      if (previous) { previous.parentNode.replaceChild(button, previous); }
      else { document.getElementById("domainDifCounts").appendChild(button); }
      if (old) { box.replaceChild(region, old); }
      else { box.appendChild(region); }
      if (hadFocus) { button.focus(); }
      difState.signature = signature;
    }
  }

  function difChanged() {
    applyReadsCap();
    if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
    updateReadsNote();
    updatePackSummaryDisplays();
    difRender();
    updateContextRail();
    if (S.screen === 3) { drawReview(); }
  }

  function difRenderAudit(audit, report) {
    if (!report || !report.domain_active || !Array.isArray(report.items_active) ||
        !Array.isArray(report.items_routed_around)) { return; }
    var dl = make("dl", null, "dif-audit");
    dl.id = "domainDifAudit";
    ["domain_mode", "domain_detected", "domain_active", "items_active", "items_routed_around"].forEach(function (key) {
      dl.appendChild(make("dt", key));
      var dd = make("dd");
      var value = report[key];
      if (Array.isArray(value)) {
        if (!value.length) { dd.textContent = "None (0)"; }
        else {
          var ul = make("ul", null, "dif-audit-list");
          value.forEach(function (item) {
            var text = item.id + " · " + item.tier;
            if (key === "items_routed_around") {
              text += " · Routed around · " + item.reason;
              if (item.route_around_domain) { text += " · route_around_domain: " + item.route_around_domain; }
            } else {
              text += " · Used";
            }
            ul.appendChild(make("li", text));
          });
          dd.appendChild(ul);
        }
      } else {
        dd.textContent = String(value);
      }
      dl.appendChild(dd);
    });
    audit.appendChild(dl);
  }

  function difSyncReads() {
    var d = difCurrent();
    var key = d ? String(d.items_active.length) + ":" + String(isPortfolioMode() ? portfolioSampleCount() : 1) : "none";
    if (difState.readsKey !== key) {
      difState.readsKey = key;
      if (S.cfg) {
        applyReadsCap();
        if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
        updateReadsNote();
        updatePackSummaryDisplays();
      }
    }
  }

  if (document.getElementById("domainSelect")) {
    document.getElementById("domainSelect").addEventListener("change", function () {
      difState.selection = this.value || "general";
      difChanged();
    });
    document.getElementById("domainReset").addEventListener("click", function () {
      difState.selection = "auto";
      difChanged();
      document.getElementById("domainSelect").focus();
    });
  }

  function updateContextRail() {
    if (typeof difRender === "function") {
      difSyncReads();
      difRender();
    }
    var dl = empty(byId("contextList"));
    if (!dl) { return; }
    var rows = [];
    rows.push(["Scale", getScaleDisplay().fullName]);
    rows.push(["Intent", S.measureMode === "compare" ? "Evaluate Performer (LLM, Robot, Human)" : "Measure a sample"]);
    var connKeys = connectedProviderList();
    var keyRailText = S.madeUp
      ? "Demo key"
      : (connKeys.length > 1
        ? (connKeys.length + " providers connected")
        : (connKeys.length === 1
          ? (connKeys[0].label + " (" + connKeys[0].source + ")")
          : (S.keyOk ? (S.keySource === "env" ? "Env variable" : "Session key") : "Not set")));
    rows.push(["Key", keyRailText]);
    var pInfo = packSummaryInfo(S.level || "L10");
    var cov = panelCoverageState();
    var poolLead = pInfo.staying ? (pInfo.staying + " staying " + (pInfo.staying === 1 ? "judge" : "judges") + " at " + pInfo.level + " · ") : "";
    if (cov.staying && cov.disabled) {
      poolLead = cov.active + " of " + cov.staying + " staying judges active at " + (S.level || pInfo.level) + " · ";
    }
    rows.push(["Pool", poolLead +
      pInfo.totalCal + " calibrated " + (pInfo.totalCal === 1 ? "judge" : "judges") + " (" + pInfo.levelRange + ")" + poolItemSuffix(pInfo)]);

    if (S.measureMode === "standard") {
      var nm = byId("standardName") ? byId("standardName").value.trim() : "";
      if (nm) { rows.push(["Label", nm]); }
      if (isPortfolioMode()) {
        var samples = collectPortfolioTexts();
        rows.push(["Portfolio", samples.length + " samples"]);
      } else {
        var txt = byId("ratedText") ? byId("ratedText").value.trim() : "";
        rows.push(["Sample", txt ? (txt.length + " chars") : "Empty"]);
      }
      rows.push(["Stop", stoppingSummaryText()]);
    } else {
      var useTarget = !byId("cmpUseTarget") || byId("cmpUseTarget").checked;
      var tName = byId("cmpTargetName") ? byId("cmpTargetName").value.trim() : "";
      var tVal = byId("cmpTargetTheta") ? byId("cmpTargetTheta").value.trim() : "";
      rows.push(["Target", useTarget ? ((tName || "Standard") + (tVal ? (" (" + tVal + ")") : "")) : "None (raw locations)"]);
      var validModels = getValidCompareModels();
      var totalS = validModels.reduce(function (acc, m) { return acc + m.samples.length; }, 0);
      rows.push(["Candidates", validModels.length + " LLMs · " + totalS + " samples"]);
      var cCert = byId("cmpCertainty") ? byId("cmpCertainty").value : "";
      rows.push(["Stop", cCert ? (ciSpec(cCert).level + " certainty") : "Fixed reads"]);
    }

    rows.forEach(function (pair) {
      dl.appendChild(make("dt", pair[0]));
      dl.appendChild(make("dd", pair[1]));
    });
    difAppendSummary(dl, "context");
  }

  /* ------------------------------------------------------------------
     Config & Key Screen (verbatim test-checked paths)
     ------------------------------------------------------------------ */
  function isPortfolioMode() {
    return S.sampleMode === "portfolio";
  }

  function splitPortfolioPaste(text) {
    return String(text || "").split(/\n\s*---\s*\n/).map(function (part) { return part.trim(); }).filter(function (part) { return part.length > 0; });
  }

  function collectPortfolioTexts() {
    var texts = [];
    var paste = byId("portfolioPaste") ? byId("portfolioPaste").value : "";
    splitPortfolioPaste(paste).forEach(function (part) { texts.push(part); });
    Array.prototype.forEach.call(document.querySelectorAll("#portfolioSampleList textarea"), function (box) {
      var value = (box.value || "").trim();
      if (value) { texts.push(value); }
    });
    return texts;
  }

  function portfolioSampleCount() {
    return isPortfolioMode() ? Math.max(collectPortfolioTexts().length, 0) : 1;
  }

  function businessGoalLsl() {
    if (S.savedStandards && S.savedStandards.length && typeof S.savedStandards[0].theta === "number") {
      return S.savedStandards[0].theta;
    }
    var cuts = S.cfg && S.cfg.cut_table;
    var level = String(S.level || "L10").replace(/^L/i, "");
    if (cuts && cuts[level] && typeof cuts[level].cut === "number") { return cuts[level].cut; }
    return null;
  }

  function positiveCount(value) {
    return typeof value === "number" && isFinite(value) && value >= 1;
  }

  function readsDimensions() {
    var cfg = S.cfg || {};
    var summary = cfg.pack_summary || {};
    var bank = cfg.item_bank;
    var items = bank && bank.present && positiveCount(bank.item_count) ? bank.item_count :
      (positiveCount(cfg.item_count) ? cfg.item_count : (positiveCount(summary.item_count) ? summary.item_count : 1));
    var judges = positiveCount(cfg.distinct_judge_count) ? cfg.distinct_judge_count :
      (positiveCount(summary.distinct_judge_count) ? summary.distinct_judge_count :
      (positiveCount(summary.calibrated_identities_total) ? summary.calibrated_identities_total : null));
    if (typeof difCurrent === "function") {
      var dif = difCurrent();
      if (dif) { items = dif.items_active.length; }
    }
    return { items: items, judges: judges };
  }

  function readsMax() {
    var nTexts = isPortfolioMode() ? Math.max(portfolioSampleCount(), 1) : 1;
    if (S.cfg && S.cfg.item_bank && S.cfg.item_bank.present && positiveCount(S.cfg.item_bank.item_count)) {
      var activeDims = readsDimensions();
      if (activeDims.judges !== null) { return activeDims.items * activeDims.judges * nTexts; }
    }
    if (S.cfg && positiveCount(S.cfg.max_usable_reads)) {
      return S.cfg.max_usable_reads * nTexts;
    }
    if (S.cfg && S.cfg.pack_summary && positiveCount(S.cfg.pack_summary.max_usable_reads)) {
      return S.cfg.pack_summary.max_usable_reads * nTexts;
    }
    var dims = readsDimensions();
    if (dims.judges !== null) { return dims.items * dims.judges * nTexts; }
    if (S.cfg && S.cfg.limits && positiveCount(S.cfg.limits.reads_max)) {
      return S.cfg.limits.reads_max * nTexts;
    }
    return 100 * nTexts;
  }

  // With certainty Off, the reads number is what each judge makes. The total is judges x reads.
  function certaintyOff() {
    var sel = byId("certainty");
    return !!sel && sel.value === "";
  }

  function fixedJudgeCount() {
    var panel = S.live && S.cfg && S.cfg.fixed_panels ? S.cfg.fixed_panels[S.level || "L10"] : null;
    if (!Array.isArray(panel)) { return S.picked ? S.picked.length : 0; }
    return panel.filter(function (id) { return !(S.disabledJudges && S.disabledJudges[id]); }).length;
  }

  function fixedCallsText(reads) {
    var judges = fixedJudgeCount();
    var calls = judges * reads;
    return judges + (judges === 1 ? " judge x " : " judges x ") + reads + (reads === 1 ? " read = " : " reads = ") +
      calls + (calls === 1 ? " call" : " calls");
  }

  function upToReadsText(reads) {
    return "Up to " + reads + (reads === 1 ? " read" : " reads") +
      ". The run stops earlier if the selected stopping rule is met.";
  }

  // Says why the count for the pack, the count for the level and the count for the run can differ.
  function judgeCountsText() {
    var level = S.level || "L10";
    var summary = S.cfg && S.cfg.pack_summary;
    var total = readsDimensions().judges;
    var atLevel = summary && summary.by_level && summary.by_level[level] ? summary.by_level[level].staying : null;
    if (total === null || !positiveCount(atLevel)) { return ""; }
    var text = " The " + total + " judges are all the calibrated judges in this pack. " + atLevel +
      " of them are staying judges at " + level + ".";
    if (S.live && certaintyOff()) {
      text += " With certainty Off, this run uses " + fixedJudgeCount() + " of those, at most one from each judge family.";
    }
    return text;
  }

  function applyReadsCap() {
    var cap = readsMax();
    var input = byId("reads");
    if (input) {
      input.setAttribute("max", String(cap));
      if (input.getAttribute("data-reads-manual") !== "1") {
        input.value = String(cap);
        input.setAttribute("data-reads-defaulted", "1");
      } else if (/^[0-9]+$/.test(String(input.value).trim()) && parseInt(input.value, 10) > cap) {
        input.value = String(cap);
      }
    }
  }

  function updateReadsNote() {
    if (!S.cfg || !byId("readsNote")) { return; }
    var dims = readsDimensions();
    var items = dims.items;
    var judges = dims.judges !== null ? dims.judges : readsMax();
    var nTexts = isPortfolioMode() ? Math.max(portfolioSampleCount(), 1) : 1;
    var itemWord = typeof difCurrent === "function" && difCurrent() ? " active items" : " items";
    var maxWords = certaintyOff() ? "Max reads per judge: " : "Max reads: ";
    var capLine = nTexts > 1
      ? (maxWords + nTexts + " samples x " + items + itemWord + " x " + judges + " judges = " + readsMax() + ".")
      : (maxWords + items + itemWord + " x " + judges + " judges = " + readsMax() + ".");
    byId("readsNote").textContent = S.live
      ? ("Failed or timed-out calls do not count toward the usable-reads cap. " + capLine)
      : ("Default " + readsMax() + ", up to " + readsMax() + ". Mock reads that fail are shown and counted toward the cap.");
    if (!S.live) {
      byId("readsNote").textContent = byId("readsNote").textContent + " " + capLine;
    }
    byId("readsNote").textContent = (certaintyOff() ? "Each judge makes this many reads. " : "") +
      byId("readsNote").textContent + judgeCountsText();
    var label = byId("readsLabel");
    if (label) { label.textContent = certaintyOff() ? "Reads per judge" : "Maximum reads"; }
  }

  function fillText() {
    var b = S.cfg.brand, l = S.cfg.labels;
    document.title = b.page_title;
    Array.prototype.forEach.call(document.querySelectorAll("[data-brand]"), function (n) { n.textContent = b[n.getAttribute("data-brand")] || ""; });
    Array.prototype.forEach.call(document.querySelectorAll("[data-label]"), function (n) { n.textContent = l[n.getAttribute("data-label")] || ""; });
    S.live = !S.cfg.provider.mock;
    byId("providerNote").textContent = S.cfg.provider.mock ? l.provider_note_mock : l.provider_note_live;
    byId("sampleNote").textContent = "The sample is labeled: " + l.sample_label + ".";
    applyReadsCap();
    if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
    updateReadsNote();
    var caveat = byId("itemBankCaveat");
    if (caveat) {
      var bank = S.cfg && S.cfg.item_bank;
      caveat.hidden = !(bank && bank.uncalibrated);
      caveat.textContent = (bank && bank.uncalibrated)
        ? "Item locations are declared uncalibrated. Scores use provisional item difficulties until a calibrated bank is installed."
        : "";
    }
    byId("h0").textContent = "Connect API keys";
    syncModeChrome();
    updatePackSummaryDisplays();
    renderPackFreshness(byId("packFreshnessBox"), currentCalibrationAudit());
    updateContextRail();
  }

  function cmpCertaintyOff() {
    var sel = byId("cmpCertainty");
    return !sel || sel.value === "";
  }

  function cmpReadsManual() {
    var input = byId("cmpReads");
    return !!(input && input.getAttribute("data-reads-manual") === "1");
  }

  function cmpJudgeCount() {
    var dims = readsDimensions();
    return dims.judges;
  }

  function cmpPoolCapForText(text) {
    var judges = cmpJudgeCount();
    var domain = cmpDomainForText(text);
    if (domain && judges !== null) {
      var cfg = difConfigCompare();
      var data = cfg && cfg.breakdowns ? cfg.breakdowns[domain.domain] : null;
      if (data && data.items_active && data.items_active.length) {
        return data.items_active.length * judges;
      }
    }
    var cfgBank = S.cfg || {};
    var bank = cfgBank.item_bank;
    var items = bank && bank.present && positiveCount(bank.item_count) ? bank.item_count :
      (positiveCount(cfgBank.item_count) ? cfgBank.item_count :
      (cfgBank.pack_summary && positiveCount(cfgBank.pack_summary.item_count) ? cfgBank.pack_summary.item_count : 1));
    if (judges !== null) { return items * judges; }
    if (positiveCount(cfgBank.max_usable_reads)) { return cfgBank.max_usable_reads; }
    if (cfgBank.pack_summary && positiveCount(cfgBank.pack_summary.max_usable_reads)) {
      return cfgBank.pack_summary.max_usable_reads;
    }
    if (cfgBank.limits && positiveCount(cfgBank.limits.reads_max)) { return cfgBank.limits.reads_max; }
    return 100;
  }

  function cmpPoolCap() {
    var models = typeof getValidCompareModels === "function" ? getValidCompareModels() : [];
    var texts = [];
    models.forEach(function (model) {
      (model.samples || []).forEach(function (text) { texts.push(text); });
    });
    if (!texts.length) { texts = [""]; }
    var cap = 1;
    texts.forEach(function (text) {
      var next = cmpPoolCapForText(text);
      if (next > cap) { cap = next; }
    });
    return cap;
  }

  function cmpReadsDefault() {
    if (cmpCertaintyOff() && !cmpReadsManual()) { return 6; }
    return cmpPoolCap();
  }

  function applyCmpReadsCap() {
    var input = byId("cmpReads");
    if (!input) { return; }
    var poolCap = cmpPoolCap();
    input.setAttribute("max", String(poolCap));
    if (!cmpReadsManual()) {
      input.value = String(cmpReadsDefault());
      input.setAttribute("data-reads-defaulted", "1");
    } else if (/^[0-9]+$/.test(String(input.value).trim()) && parseInt(input.value, 10) > poolCap) {
      input.value = String(poolCap);
    }
  }

  function keyWords(st) {
    if (S.madeUp) { return "Made-up key set (this session)"; }
    if (!st.key_present) {
      return "No key set";
    }
    if (st.source === "env") {
      return S.live ? ("Key found in the variable " + st.env_name + ".") : ("Key found in the variable " + st.env_name + ". This mock wizard sends it nowhere and does not test it.");
    }
    return "Key held in memory (not tested)";
  }
  function showKey(st) {
    S.keyOk = !!st.key_present || S.madeUp;
    S.keySource = st.key_present ? st.source : null;
    S.keyEnvName = st.key_present ? st.env_name : null;
    var out = byId("keyStatus");
    out.textContent = keyWords(st);
    out.className = S.keyOk ? "ok" : "";
    if (st.key_present && !S.madeUp) {
      byId("keyPaste").value = "";
      S.keyDrawerDismissed = true;
      var drawer = byId("keyDrawer");
      if (drawer) { drawer.hidden = true; }
    } else if (!S.keyOk && S.view === "measure") {
      S.keyDrawerDismissed = false;
    }
    updateKeyPill();
    syncKeyDrawerVisibility();
    if (S.cfg && Array.isArray(S.cfg.keys)) {
      S.keys = S.cfg.keys.map(function (item) {
        if (item.provider !== "venice") { return item; }
        return Object.assign({}, item, {
          key_present: !!st.key_present,
          source: st.key_present ? st.source : null,
          env_name: st.env_name || item.env_name
        });
      });
      S.cfg.keys = S.keys;
      renderProviderKeys();
    }
    refresh();
  }
  byId("envCheck").addEventListener("click", function () {
    call("POST", "/api/key/env", { name: byId("envName").value }).then(function (res) {
      if (res.status === 200) { S.madeUp = !!res.data.made_up; showKey(res.data); } else { byId("keyStatus").textContent = message(res); byId("keyStatus").className = ""; refresh(); }
    });
  });
  byId("keyUse").addEventListener("click", function () {
    var box = byId("keyPaste");
    var typed = box.value;
    box.value = "";
    call("POST", "/api/key", { key: typed }).then(function (res) {
      typed = "";
      if (res.status === 200) { S.madeUp = !!res.data.made_up; showKey(res.data); showDemoIfMadeUp(); } else { byId("keyStatus").textContent = message(res); byId("keyStatus").className = ""; refresh(); }
    });
  });
  byId("keyMadeUp").addEventListener("click", function () {
    byId("keyPaste").value = "";
    call("POST", "/api/key", { key: MADE_UP_KEY }).then(function (res) {
      if (res.status === 200) { S.madeUp = !!res.data.made_up; showKey(res.data); } else { byId("keyStatus").textContent = message(res); byId("keyStatus").className = ""; refresh(); }
    });
  });
  byId("keyForget").addEventListener("click", function () {
    var shownBefore = S.madeUp ? null : S.keySource;
    byId("keyPaste").value = "";
    call("POST", "/api/key/forget", {}).then(function (res) {
      if (!res.data) { byId("keyStatus").textContent = message(res); return; }
      S.judges = []; S.judge = null; S.madeUp = false;
      showKey(res.data);
      if (res.data.key_present) {
        var still = "The key in " + res.data.env_name + " is still available to this app. To remove it, unset that variable in your terminal and restart the app.";
        byId("keyStatus").textContent = shownBefore === "session" ? "Pasted key forgotten. " + still : still;
      }
    });
  });

  /* ------------------------------------------------------------------
     Secondary View: Calibrated Panel Explorer (auto-initialized on load)
     ------------------------------------------------------------------ */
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
    redrawKeepingFocus(byId("levelGrid"), drawLevelGrid);
  }

  function drawLevelGrid() {
    var box = empty(byId("levelGrid"));
    if (!box || !S.cfg) { return; }
    S.cfg.levels.forEach(function (lv) {
      var btn = choice(lv.id, lv.selectable ? "" : S.cfg.refusals.L12_NOT_COVERED, S.level === lv.id, !lv.selectable);
      btn.id = "level:" + lv.id;
      if (lv.selectable) {
        btn.addEventListener("click", function () {
          S.level = lv.id;
          S.picked = [];
          S.judge = null;
          say("judgeMsg", "");
          drawLevels();
          fetchJudges();
          refresh();
        });
      }
      box.appendChild(btn);
    });
  }

  function selectTopCrossFamily(seats) {
    var staying = seats.filter(function (row) {
      return row.rank_after_hosting_cutoffs !== null && row.rank_after_hosting_cutoffs !== undefined;
    });
    staying.sort(function (a, b) {
      return (a.rank_after_hosting_cutoffs || 999) - (b.rank_after_hosting_cutoffs || 999);
    });
    var seen = {};
    var chosen = [];
    staying.forEach(function (row) {
      if (chosen.length >= 3) { return; }
      var fam = (row.family_group || row.identity).toLowerCase();
      if (!seen[fam]) {
        seen[fam] = true;
        chosen.push(row.identity);
      }
    });
    staying.forEach(function (row) {
      if (chosen.length >= 3) { return; }
      if (chosen.indexOf(row.identity) === -1) { chosen.push(row.identity); }
    });
    return chosen;
  }

  function ensureMockSeverityDefault() {
    if (S.live) { return; }
    var sevEl = byId("severity");
    if (sevEl && sevEl.value.trim() === "") {
      sevEl.value = S.level === "L11" ? "-0.150" : "-0.386";
    }
  }

  function sortPickedByRank() {
    S.picked.sort(function (a, b) {
      var sa = S.seatMap[a];
      var sb = S.seatMap[b];
      var ra = (sa && sa.rank_after_hosting_cutoffs) ? sa.rank_after_hosting_cutoffs : 999;
      var rb = (sb && sb.rank_after_hosting_cutoffs) ? sb.rank_after_hosting_cutoffs : 999;
      return ra - rb;
    });
    S.judge = S.picked.length ? S.picked[0] : null;
  }

  function disabledJudgeList() {
    return Object.keys(S.disabledJudges).filter(function (id) { return S.disabledJudges[id]; }).sort();
  }

  function isJudgeDisabled(identity) {
    return !!(identity && S.disabledJudges[identity]);
  }

  function stayingIdentities() {
    if (S.panelSeats.length) {
      return S.panelSeats
        .filter(function (r) { return r.rank_after_hosting_cutoffs !== null && r.rank_after_hosting_cutoffs !== undefined; })
        .map(function (r) { return r.identity; });
    }
    return S.judges.map(function (j) { return j.id; });
  }

  function applyActivePicked() {
    S.picked = stayingIdentities().filter(function (id) { return !isJudgeDisabled(id); });
    sortPickedByRank();
  }

  function panelCoverageState() {
    var staying = stayingIdentities();
    var active = staying.filter(function (id) { return !isJudgeDisabled(id); });
    var disabledHere = staying.filter(function (id) { return isJudgeDisabled(id); });
    return {
      staying: staying.length,
      active: active.length,
      disabled: disabledHere.length,
      disabledAll: disabledJudgeList().length
    };
  }

  function panelCoverageText() {
    var cov = panelCoverageState();
    if (!cov.staying) { return ""; }
    var level = S.level || "L10";
    var line = cov.active + " of " + cov.staying + " calibrated staying judges active for " + level;
    if (cov.disabled) {
      line += " · " + cov.disabled + " disabled and never called";
    } else {
      line += " · ranked by MCpk";
    }
    if (cov.active >= 2) {
      line += ". Failover can still move to another active judge.";
    } else if (cov.active === 1) {
      line += ". Failover has no replacement if that judge fails.";
    } else {
      line += ". A run cannot start until at least one judge is re-enabled.";
    }
    return line;
  }

  function panelDisableWarning() {
    var cov = panelCoverageState();
    if (!cov.staying) { return { text: "", blocking: false }; }
    if (cov.active === 0) {
      return {
        text: "No calibrated judges are active. Re-enable at least one judge before running. Disabled endpoints are never called.",
        blocking: true
      };
    }
    if (cov.active === 1) {
      return {
        text: "Only 1 calibrated judge is active. The SE/certainty stop can still look after the minimum reads, but failover cannot replace a failed judge, panel coverage is narrower, and a one-judge result is not a precision claim.",
        blocking: false
      };
    }
    if (cov.disabled) {
      return {
        text: cov.disabled + " judge" + (cov.disabled === 1 ? " is" : "s are") + " disabled. Adaptive selection and failover use the remaining " + cov.active + " active judges only.",
        blocking: false
      };
    }
    return { text: "", blocking: false };
  }

  function syncPanelCoverageUi() {
    var cov = panelCoverageState();
    var coverage = byId("panelCoverage");
    if (coverage) { coverage.textContent = panelCoverageText(); }
    var warn = byId("panelDisableWarn");
    var state = panelDisableWarning();
    if (warn) {
      warn.hidden = !state.text;
      warn.textContent = state.text;
      warn.className = "panel-disable-warn" + (state.blocking ? " is-blocking" : "");
    }
    var reset = byId("panelReenableAll");
    if (reset) { reset.hidden = cov.disabledAll === 0; }
    var noteEl = byId("autoPanelNote");
    if (noteEl && cov.staying) {
      noteEl.textContent = cov.disabled
        ? ("Active adaptive pool (" + cov.active + " of " + cov.staying + " staying judges, ranked by MCpk)")
        : ("Full adaptive pool (" + cov.staying + " staying judges, ranked by MCpk)");
    }
  }

  function setJudgeDisabled(identity, disabled) {
    if (!identity) { return; }
    if (disabled) { S.disabledJudges[identity] = true; }
    else { delete S.disabledJudges[identity]; }
    applyActivePicked();
    drawJudges();
    updatePackSummaryDisplays();
    refresh();
  }

  function drawJudges() {
    redrawKeepingFocus(byId("judgeGrid"), drawJudgeGrid);
  }

  function drawJudgeGrid() {
    var box = empty(byId("judgeGrid"));
    if (!box) { return; }
    var rows = S.panelSeats.length ? S.panelSeats : S.judges.map(function (j, idx) {
      return {
        identity: j.id,
        label: j.label,
        family_group: j.family_group || null,
        mcpk: j.mcpk !== undefined ? j.mcpk : null,
        seat_se: j.seat_se !== undefined ? j.seat_se : null,
        rank_after_hosting_cutoffs: idx + 1,
        not_pickable_after_utc: null
      };
    });

    var stayingCount = rows.filter(function (r) {
      return r.rank_after_hosting_cutoffs !== null && r.rank_after_hosting_cutoffs !== undefined;
    }).length;

    if (rows.length > 0 && S.level) {
      say("panelMeta", stayingCount + " staying judges in the calibrated pool for " + S.level + " · ranked by MCpk (higher is closer to the Rasch model)");
    }
    syncPanelCoverageUi();

    var visibleRows = S.showAllJudges ? rows : rows.slice(0, 6);
    visibleRows.forEach(function (row) {
      var rank = row.rank_after_hosting_cutoffs;
      var retiring = (rank === null || rank === undefined);
      var disabled = !retiring && isJudgeDisabled(row.identity);
      var isOptimal = rank === 1 && !disabled;
      var pInfo = providerInfo(row.family_group, row.identity);

      var card = make("article", null, "judge-card judge-card-readonly" + (isOptimal ? " is-optimal" : "") + (retiring ? " is-retiring" : "") + (disabled ? " is-disabled" : ""));
      card.setAttribute("role", "listitem");
      card.setAttribute("data-judge", row.identity);
      if (disabled) { card.setAttribute("data-disabled", "true"); }

      var top = make("div", null, "judge-card-top");
      var rankGroup = make("div", null, "judge-rank-group");
      rankGroup.appendChild(make("span", retiring ? "Retiring" : ("#" + rank), "rank-badge" + (isOptimal ? " is-first" : "")));
      if (isOptimal) {
        rankGroup.appendChild(make("span", "Highest-ranked by MCpk", "optimal-tag"));
      } else {
        rankGroup.appendChild(make("span", pInfo.label, "judge-family"));
      }
      top.appendChild(rankGroup);
      top.appendChild(makeProviderMark(row.family_group, row.identity, false));
      card.appendChild(top);

      card.appendChild(make("div", row.identity, "judge-card-name"));

      var metrics = make("div", null, "judge-card-metrics");
      var m1 = make("span", "MCpk ");
      m1.appendChild(make("strong", fmtNum(row.mcpk, 4)));
      metrics.appendChild(m1);
      var m2 = make("span", "SE ");
      m2.appendChild(make("strong", fmtNum(row.seat_se, 4)));
      metrics.appendChild(m2);
      card.appendChild(metrics);

      var foot = make("div", null, "judge-card-foot");
      foot.appendChild(make("span", isOptimal ? pInfo.label : (retiring ? "Excluded by hosting cutoff" : (disabled ? "Disabled for this session" : (getScaleDisplay().calVersion + " staying judge")))));
      if (!retiring) {
        foot.appendChild(make("span", disabled ? "Not called" : "In adaptive pool", "judge-pool-indicator"));
      }
      card.appendChild(foot);

      if (!retiring) {
        var enableRow = make("div", null, "judge-enable-row");
        enableRow.appendChild(make("span", disabled ? "Disabled" : "Enabled", "judge-state-badge " + (disabled ? "is-off" : "is-on")));
        var sw = make("button", null, "judge-enable-switch");
        sw.type = "button";
        sw.id = "judgeSwitch:" + row.identity;
        sw.setAttribute("role", "switch");
        sw.setAttribute("aria-checked", disabled ? "false" : "true");
        sw.setAttribute("aria-label", (disabled ? "Re-enable " : "Disable ") + row.identity);
        sw.appendChild(make("span", null, "judge-enable-knob"));
        sw.appendChild(make("span", disabled ? "Off" : "On"));
        sw.addEventListener("click", function () {
          setJudgeDisabled(row.identity, !isJudgeDisabled(row.identity));
        });
        enableRow.appendChild(sw);
        card.appendChild(enableRow);
      }

      box.appendChild(card);
    });

    if (rows.length > 6) {
      var toggleWrap = make("div", null, "panel-expand-row");
      var remaining = rows.length - 6;
      var toggleBtn = make("button", S.showAllJudges ? "Show top 6 judges" : ("Show all " + rows.length + " judges (" + remaining + " more)"), "btn-quiet");
      toggleBtn.type = "button";
      toggleBtn.id = "panelExpandBtn";
      toggleBtn.addEventListener("click", function () {
        S.showAllJudges = !S.showAllJudges;
        drawJudges();
      });
      toggleWrap.appendChild(toggleBtn);
      box.appendChild(toggleWrap);
    }
  }

  function fetchJudges() {
    byId("judgeMsg").textContent = "";
    var lvNum = levelNumber(S.level || "L10");
    var seatPath = "/api/seats?level=" + encodeURIComponent(lvNum);
    var judgePath = "/api/judges" + (S.live && S.level ? ("?level=" + encodeURIComponent(S.level)) : "");

    var judgePromise = S.keyOk ? call("GET", judgePath) : Promise.resolve({ status: 0, data: null });
    Promise.all([call("GET", seatPath), judgePromise]).then(function (pair) {
      var seatRes = pair[0];
      var judgeRes = pair[1];
      S.seatMap = {};
      if (seatRes.status === 200 && seatRes.data && Array.isArray(seatRes.data.seats) && seatRes.data.seats.length > 0) {
        var sorted = seatRes.data.seats.slice().sort(function (a, b) {
          var ra = (a.rank_after_hosting_cutoffs !== null && a.rank_after_hosting_cutoffs !== undefined) ? a.rank_after_hosting_cutoffs : 999;
          var rb = (b.rank_after_hosting_cutoffs !== null && b.rank_after_hosting_cutoffs !== undefined) ? b.rank_after_hosting_cutoffs : 999;
          return ra - rb;
        });
        S.panelSeats = sorted;
        sorted.forEach(function (row) { S.seatMap[row.identity] = row; });
        setTextKeepHelp(byId("judgeCaption"), S.level ? ("Calibrated judge pool for " + S.level) : "Calibrated judge pool");
        applyActivePicked();
        ensureMockSeverityDefault();
      } else {
        S.panelSeats = [];
      }

      if (judgeRes.status === 200 && judgeRes.data && Array.isArray(judgeRes.data.judges)) {
        S.judges = judgeRes.data.judges;
        if (!S.panelSeats.length) {
          setTextKeepHelp(byId("judgeCaption"), S.live ? S.cfg.labels.reachable_live : S.cfg.labels.reachable);
          applyActivePicked();
          ensureMockSeverityDefault();
        }
      } else if (!S.panelSeats.length) {
        S.judges = [];
        byId("judgeMsg").textContent = message(judgeRes);
      }

      drawJudges();
      updatePackSummaryDisplays();
      refresh();
    });
  }

  function severityNumber() {
    var v = byId("severity").value.trim();
    if (v === "" || !/^[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)$/.test(v)) { return null; }
    return Number(v);
  }
  byId("severity").addEventListener("input", function () { refresh(); });

  /* ------------------------------------------------------------------
     Mode A — Step 1: Sample Ingest (text, example, local file upload)
     ------------------------------------------------------------------ */
  function updateSampleCounter() {
    var len = byId("ratedText").value.trim().length;
    say("sampleCharCount", len + " character" + (len === 1 ? "" : "s"));
  }
  byId("ratedText").addEventListener("input", function () { updateSampleCounter(); refresh(); });
  byId("ratedText").addEventListener("paste", function () {
    var el = byId("ratedText");
    var scrollToTop = function () { el.scrollTop = 0; };
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(scrollToTop);
    } else {
      setTimeout(scrollToTop, 0);
    }
  });

  function syncSampleMode() {
    var portfolio = isPortfolioMode();
    if (byId("singleSampleBox")) { byId("singleSampleBox").hidden = portfolio; }
    if (byId("portfolioSampleBox")) { byId("portfolioSampleBox").hidden = !portfolio; }
    if (byId("portfolioNote")) { byId("portfolioNote").hidden = !portfolio; }
    if (byId("portfolioBoundarySeR5Note")) { byId("portfolioBoundarySeR5Note").hidden = !portfolio; }
    var count = collectPortfolioTexts().length;
    if (byId("portfolioSampleCount")) {
      byId("portfolioSampleCount").textContent = count + " sample" + (count === 1 ? "" : "s");
    }
    applyReadsCap();
    if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
    updateReadsNote();
    refresh();
  }

  function addPortfolioSampleCard(value) {
    var list = byId("portfolioSampleList");
    if (!list) { return; }
    var card = make("div", null, "portfolio-sample-card");
    var area = document.createElement("textarea");
    area.rows = 5;
    area.placeholder = "Paste one separate work sample";
    if (value) { area.value = value; }
    area.addEventListener("input", function () { syncSampleMode(); });
    card.appendChild(area);
    list.appendChild(card);
  }

  Array.prototype.forEach.call(document.querySelectorAll("input[name='sampleMode']"), function (input) {
    input.addEventListener("change", function () {
      S.sampleMode = input.value === "portfolio" ? "portfolio" : "single";
      syncSampleMode();
    });
  });
  if (byId("portfolioPaste")) {
    byId("portfolioPaste").addEventListener("input", function () { syncSampleMode(); });
  }
  if (byId("addPortfolioSampleBtn")) {
    byId("addPortfolioSampleBtn").addEventListener("click", function () {
      addPortfolioSampleCard("");
      syncSampleMode();
    });
  }
  if (byId("uploadPortfolioBtn") && byId("uploadPortfolioFile")) {
    byId("uploadPortfolioBtn").addEventListener("click", function () { byId("uploadPortfolioFile").click(); });
    byId("uploadPortfolioFile").addEventListener("change", function (ev) {
      var files = Array.prototype.slice.call(ev.target.files || []);
      files.forEach(function (file) {
        var reader = new FileReader();
        reader.onload = function () {
          var text = String(reader.result || "");
          if (file.name.toLowerCase().endsWith(".json")) {
            try {
              var parsed = JSON.parse(text);
              if (typeof parsed === "string") { text = parsed; }
              else if (parsed && typeof parsed.text === "string") { text = parsed.text; }
              else if (parsed && Array.isArray(parsed.texts)) {
                parsed.texts.forEach(function (row) { if (typeof row === "string" && row.trim()) { addPortfolioSampleCard(row); } });
                syncSampleMode();
                return;
              }
            } catch (e) { /* keep raw text */ }
          }
          addPortfolioSampleCard(text);
          syncSampleMode();
        };
        reader.readAsText(file);
      });
      ev.target.value = "";
    });
  }
  byId("standardName").addEventListener("input", function () { updateContextRail(); });
  byId("useSample").addEventListener("click", function () {
    byId("ratedText").value = SAMPLE;
    if (!byId("standardName").value.trim()) {
      byId("standardName").value = "Preview Task Standard";
    }
    updateSampleCounter();
    refresh();
  });
  byId("uploadSampleBtn").addEventListener("click", function () {
    byId("uploadSampleFile").click();
  });
  byId("uploadSampleFile").addEventListener("change", function (ev) {
    var file = ev.target.files && ev.target.files[0];
    if (!file) { return; }
    var reader = new FileReader();
    reader.onload = function () {
      var text = String(reader.result || "");
      if (file.name.toLowerCase().endsWith(".json")) {
        try {
          var parsed = JSON.parse(text);
          if (typeof parsed === "string") { text = parsed; }
          else if (parsed && typeof parsed.text === "string") { text = parsed.text; }
          else if (parsed && typeof parsed.sample === "string") { text = parsed.sample; }
        } catch (e) { /* keep raw text */ }
      }
      byId("ratedText").value = text;
      if (!byId("standardName").value.trim()) {
        byId("standardName").value = file.name.replace(/\.[^.]+$/, "");
      }
      updateSampleCounter();
      refresh();
    };
    reader.readAsText(file);
    ev.target.value = "";
  });

  /* ------------------------------------------------------------------
     Mode A — Step 2: Stopping Rules & Review
     ------------------------------------------------------------------ */
  byId("stopCertaintyCheck").addEventListener("change", function () { syncStoppingControls(); drawReview(); });
  byId("certainty").addEventListener("change", function () {
    var certCheck = byId("stopCertaintyCheck");
    if (certCheck) { certCheck.checked = byId("certainty").value !== ""; }
    syncStoppingControls();
    drawReview();
  });
  byId("stopCostCheck").addEventListener("change", function () { syncStoppingControls(); drawReview(); });
  byId("stopCostSelect").addEventListener("change", function () { syncStoppingControls(); drawReview(); });
  byId("maxDollars").addEventListener("input", function () { drawReview(); });
  byId("costTable").addEventListener("change", function () { S.costPriceKey = null; drawReview(); });
  byId("stopTimeCheck").addEventListener("change", function () { syncStoppingControls(); drawReview(); });
  byId("stopTimeSelect").addEventListener("change", function () { syncStoppingControls(); drawReview(); });
  byId("maxSeconds").addEventListener("input", function () { drawReview(); });

  function costEstimateText(prices, reads) {
    if (prices.missing) {
      return "Cost unknown: " + prices.missing + " of " + prices.judges + " judges are missing from this cost table.";
    }
    if (!prices.judges) { return ""; }
    var total = reads * (certaintyOff() ? prices.one_read_each : prices.highest_per_read);
    return (S.live ? "Estimated cost: up to $" : "Simulated cost: up to $") + total.toFixed(2) + " for " +
      (certaintyOff() ? fixedCallsText(reads) : ("up to " + reads + " reads at the highest price in the pool")) +
      ". Each call is counted with one retry, as the cost limit counts it. Failed calls can add to this.";
  }

  // This app reads the prices from the local table. Nothing leaves this computer.
  function updateCostEstimate(reads) {
    var path = byId("costTable").value.trim();
    if (!byId("stopCostCheck").checked || !path) { say("costEstimate", ""); return; }
    var body = {
      cost_table: path, level: S.level || "L10", certainty: byId("certainty").value,
      judges: S.picked.slice(), disabled_judges: disabledJudgeList()
    };
    if (S.packsApiAvailable && S.activePackId) { body.pack = S.activePackId; }
    var key = JSON.stringify([S.live, body]);
    S.costReads = reads;
    if (key === S.costPriceKey) {
      if (S.costPrices) { say("costEstimate", costEstimateText(S.costPrices, reads)); }
      return;
    }
    S.costPriceKey = key;
    S.costPrices = null;
    say("costEstimate", "");
    call("POST", "/api/cost-estimate", body).then(function (res) {
      if (S.costPriceKey !== key) { return; }
      if (res.status !== 200) { S.costPriceKey = null; say("costEstimate", message(res)); return; }
      S.costPrices = res.data;
      say("costEstimate", costEstimateText(res.data, S.costReads));
    });
  }

  // Before a live run the review step names the lines of a text that read like rating instructions. The app on this
  // computer counts them once per text. The text itself is never changed.
  var textChecks = new Map();

  function textCheckWords(found, texts) {
    return S.cfg.labels[texts > 1 ? "text_check_many" : "text_check_one"].replace("{count}", String(found));
  }

  // The number of flagged lines, or null when the check could not be made. It is then tried again at the next look.
  function countTextFlags(text) {
    if (!textChecks.has(text)) {
      textChecks.set(text, call("POST", "/api/text-check", { text: text }).then(function (res) {
        if (res.status === 200 && res.data) { return res.data.found; }
        textChecks.delete(text);
        return null;
      }));
    }
    return textChecks.get(text);
  }

  function showTextCheck() {
    var compare = S.measureMode === "compare";
    var box = byId(compare ? "cmpTextCheck" : "textCheck");
    var texts = [];
    if (S.live && compare && S.cmpStep === 1) {
      getValidCompareModels().forEach(function (m) { texts = texts.concat(m.samples); });
    } else if (S.live && !compare && S.screen === 3) {
      texts = isPortfolioMode() ? collectPortfolioTexts() : [byId("ratedText").value];
    }
    var look = S.textCheckLook = {};
    if (!texts.length) { box.hidden = true; return; }
    Promise.all(texts.map(countTextFlags)).then(function (counts) {
      if (S.textCheckLook !== look) { return; }
      var found = counts.reduce(function (sum, n) { return sum + (n || 0); }, 0);
      var failed = counts.indexOf(null) !== -1;
      box.hidden = !found && !failed;
      box.textContent = found ? textCheckWords(found, texts.length) : (failed ? S.cfg.labels.text_check_failed : "");
    });
  }

  function drawReview() {
    var dl = empty(byId("reviewSummary"));
    var stdName = byId("standardName") ? byId("standardName").value.trim() : "";
    var rows = [
      ["Scale", getScaleDisplay().fullName],
      ["Sample label", stdName || "Untitled work sample"],
      isPortfolioMode()
        ? ["Portfolio samples", String(collectPortfolioTexts().length)]
        : ["Sample length", String(byId("ratedText").value.trim().length) + " characters"],
      ["Adaptive pool", S.picked.length ? ((disabledJudgeList().length ? "Active calibrated pool (" : "Full calibrated pool (") + S.picked.length + " staying judges, ranked by MCpk)") : "No active calibrated judges"],
      ["Stopping rules", stoppingSummaryText()]
    ];
    rows.forEach(function (pair) {
      dl.appendChild(make("dt", pair[0]));
      dl.appendChild(make("dd", pair[1]));
    });
    if (typeof difAppendSummary === "function") { difAppendSummary(dl, "review"); }
    updateReadsNote();
    var costSuggest = byId("costSuggest");
    if (costSuggest) { costSuggest.hidden = !S.live || !!S.liveRunStarted || byId("stopCostCheck").checked; }
    var journalRow = byId("journalTextRow");
    if (journalRow) { journalRow.hidden = !S.live; }

    var entry = byId("reads").value.trim();
    if (entry !== "" && !/^[0-9]+$/.test(entry)) { byId("runMsg").textContent = ""; return; }
    var n = entry === "" ? readsMax() : parseInt(entry, 10);
    var capped = Math.max(1, Math.min(readsMax(), n));
    var callsLine = certaintyOff() ? fixedCallsText(capped) + "." : upToReadsText(capped);
    if (!S.live && certaintyOff()) {
      callsLine += " " + String(capped * fixedJudgeCount()) + " mock reads will be made. Nothing leaves this computer and nothing is billed.";
    } else if (!S.live) {
      callsLine += " These are mock reads. Nothing leaves this computer and nothing is billed.";
    }
    updateCostEstimate(capped);
    byId("runMsg").textContent = callsLine;
    var coverageWarn = panelDisableWarning();
    if (coverageWarn.blocking) { byId("runMsg").textContent = coverageWarn.text; }
    byId("runBtn").disabled = (S.live && !hasAnyLiveKey()) || !validateCostInput() || !validateTimeInput() || coverageWarn.blocking || S.picked.length === 0;
    updateContextRail();
  }
  byId("reads").addEventListener("input", function () {
    var input = byId("reads");
    if (String(input.value).trim() === "") {
      input.removeAttribute("data-reads-manual");
    } else {
      input.setAttribute("data-reads-manual", "1");
    }
    drawReview();
  });
  byId("reads").addEventListener("change", function () {
    if (String(byId("reads").value).trim() === "") {
      applyReadsCap();
      if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
      updateReadsNote();
    }
  });

  /* ------------------------------------------------------------------
     Shared Visualization Renderers:
       1. MHC Location Ruler (Mode A)
       2. Theta +/- SE Trajectory (Mode A & Mode B)
       3. Judge Progress table (unified live trace)
     ------------------------------------------------------------------ */
  function buildPanelLookup(panelList) {
    var map = {};
    Object.keys(S.seatMap).forEach(function (k) { map[k] = S.seatMap[k]; });
    (panelList || []).forEach(function (p) {
      if (!p || !p.identity) { return; }
      var existing = map[p.identity] || {};
      map[p.identity] = {
        identity: p.identity,
        label: p.label || existing.label || p.identity,
        provider: p.provider || existing.provider || null,
        family_group: p.family_group || existing.family_group || null,
        mcpk: p.mcpk !== null && p.mcpk !== undefined ? p.mcpk : existing.mcpk,
        rank_after_hosting_cutoffs: p.rank !== null && p.rank !== undefined ? p.rank : existing.rank_after_hosting_cutoffs,
        seat_se: p.seat_se !== null && p.seat_se !== undefined ? p.seat_se : existing.seat_se
      };
    });
    return map;
  }


  /* ------------------------------------------------------------------
     FMEA error-state pill classifier (provider vs judge-output attribution)
     ------------------------------------------------------------------ */
  var OUTCOME_KINDS = {
    OK:            { label: "Done",                icon: "✓", mod: "ok",         group: null,          attr: "",                      phrase: "done" },
    DONE:          { label: "Done",                icon: "✓", mod: "ok",         group: null,          attr: "",                      phrase: "done" },
    RUNNING:       { label: "Running",             icon: "●", mod: "running",    group: null,          attr: "",                      phrase: "running" },
    SKIPPED:       { label: "Skipped",             icon: "–", mod: "skipped",    group: "skipped",     attr: "Skipped",               phrase: "skipped" },
    NOT_NEEDED:    { label: "Skipped: not needed", icon: "–", mod: "not-needed", group: null,          attr: "",                      phrase: "skipped: not needed" },
    PENDING:       { label: "Pending",             icon: "○", mod: "pending",    group: null,          attr: "",                      phrase: "pending" },
    TIMEOUT:       { label: "Timed out",           icon: "✕", mod: "error",      group: "provider",    attr: "Provider issue",        phrase: "timed out" },
    NETWORK:       { label: "Unavailable",         icon: "✕", mod: "error",      group: "provider",    attr: "Provider issue",        phrase: "unavailable" },
    HTTP_429:      { label: "Rate limited",        icon: "!", mod: "skipped",    group: "provider",    attr: "Provider issue",        phrase: "rate limited" },
    AUTH:          { label: "Auth error",          icon: "✕", mod: "error",      group: "provider",    attr: "Provider issue",        phrase: "auth error" },
    NO_CREDITS:    { label: "No credits",          icon: "✕", mod: "error",      group: "provider",    attr: "Provider issue",        phrase: "no credits" },
    REJECTED:      { label: "Rejected",            icon: "✕", mod: "error",      group: "provider",    attr: "Provider issue",        phrase: "rejected" },
    WRONG_MODEL:   { label: "Wrong model",         icon: "✕", mod: "error",      group: "calibration", attr: "Calibration integrity", phrase: "wrong model" },
    TRUNCATED:     { label: "Truncated",           icon: "✕", mod: "error",      group: "judge",       attr: "Judge output issue",    phrase: "truncated" },
    REFUSED:       { label: "Refused",             icon: "✕", mod: "error",      group: "judge",       attr: "Judge output issue",    phrase: "refused" },
    EMPTY:         { label: "Empty",               icon: "✕", mod: "error",      group: "judge",       attr: "Judge output issue",    phrase: "empty" },
    OFF_SCALE:     { label: "Off scale",           icon: "✕", mod: "error",      group: "judge",       attr: "Judge output issue",    phrase: "labeled order outside 5 to 13" },
    UNPARSEABLE:   { label: "Unparseable",         icon: "✕", mod: "error",      group: "judge",       attr: "Judge output issue",    phrase: "no usable STAGE line" },
    ERROR:         { label: "Failed",              icon: "✕", mod: "error",      group: "other",       attr: "Measurement issue",     phrase: "failed" }
  };

  function classifyOutcome(state, outcomeOrError, errorCode, isTerminal) {
    var st = String(state || "").toUpperCase();
    var text = outcomeOrError === null || outcomeOrError === undefined ? "" : String(outcomeOrError);
    var code = String(errorCode || "").toUpperCase().trim();
    var both = code + " " + text;
    var failed = st === "ERROR" || st === "FAILED" || st === "TIMED_OUT" || (st !== "OK" && st !== "DONE" && st !== "RUNNING" && st !== "PENDING" && st !== "SKIPPED" && st !== "NOT_NEEDED" && text !== "" && text.toUpperCase() !== "OK");
    var key = null;

    if (st === "NOT_NEEDED") { key = "NOT_NEEDED"; }
    else if (st === "SKIPPED") { key = "SKIPPED"; }
    else if (st === "TIMED_OUT") { key = "TIMEOUT"; }
    else if ((st === "OK" || st === "DONE") && !code) { key = "DONE"; }
    else if (st === "RUNNING") { key = "RUNNING"; }
    else if (st === "PENDING" && !code && (text === "" || text.toUpperCase() === "PENDING")) { key = isTerminal ? "NOT_NEEDED" : "PENDING"; }
    else if (st === "" && !code && text === "") { key = isTerminal ? "NOT_NEEDED" : "PENDING"; }
    else {
      if (code === "TIMEOUT" || /timed out/i.test(both)) { key = "TIMEOUT"; }
      else if (code === "NETWORK" || code === "HOST_REFUSED" || /HTTP_5\d\d|status 5\d\d|could not be completed|unavailable|host is not allowed/i.test(both)) { key = "NETWORK"; }
      else if (code === "HTTP_429" || /status 429|rate.?limit/i.test(both)) { key = "HTTP_429"; }
      else if (/^HTTP_40[13]$/.test(code) || code === "NO_KEY" || /status 40[13]|no key was supplied|unauthorized|forbidden/i.test(both)) { key = "AUTH"; }
      else if (code === "HTTP_402" || /status 402|credit|billing|payment/i.test(both)) { key = "NO_CREDITS"; }
      else if (/^HTTP_40[04]$/.test(code) || /status 40[04]|bad request|not found/i.test(both)) { key = "REJECTED"; }
      else if (code === "MODEL_REMAP" || code === "WRONG_MODEL" || /different model|model_remap|wrong_model/i.test(both)) { key = "WRONG_MODEL"; }
      else if (code === "TRUNCATED" || /truncat|cut off at the token limit|finish_reason.*length|token cap/i.test(both)) { key = "TRUNCATED"; }
      else if (code === "REFUSED" || /refus/i.test(both)) { key = "REFUSED"; }
      else if (code === "EMPTY" || /empty reply|reply was empty|empty completion|^empty$/i.test(text.trim())) { key = "EMPTY"; }
      else if (code === "OFF_SCALE" || /off.?scale|outside 5 to 13|labeled order outside/i.test(both)) { key = "OFF_SCALE"; }
      else if (code === "UNPARSEABLE" || /could not be parsed|no usable category|no usable STAGE|unparseable/i.test(both)) { key = "UNPARSEABLE"; }
      else if (/skipped/i.test(text)) { key = "SKIPPED"; }
      else if (failed || code) { key = "ERROR"; }
      else if (st === "OK") { key = "OK"; }
      else { key = "PENDING"; }
    }
    var k = OUTCOME_KINDS[key];
    var detail = text && text.toUpperCase() !== "OK" ? text.trim() : "";
    if (key === "SKIPPED") { detail = detail.replace(/^skipped\s*[:\-–]?\s*/i, ""); }
    var tip = "";
    if (k.attr) {
      tip = k.attr + ": " + (detail || (k.label.charAt(0) + k.label.slice(1).toLowerCase() + "."));
      if (detail && !/[.!?]$/.test(tip)) { tip += "."; }
    }
    return { key: key, label: k.label, icon: k.icon, mod: k.mod, group: k.group, attribution: k.attr, phrase: k.phrase, tooltip: tip, isIssue: !!k.group };
  }

  function makeOutcomePill(state, outcomeOrError, errorCode, isTerminal) {
    var c = classifyOutcome(state, outcomeOrError, errorCode, isTerminal);
    var pill = make("span", null, "state-pill state-pill--" + c.mod);
    var glyph = make("span", c.icon);
    glyph.setAttribute("aria-hidden", "true");
    pill.appendChild(glyph);
    pill.appendChild(make("span", c.label));
    if (c.tooltip) {
      pill.title = c.tooltip;
      pill.setAttribute("aria-label", c.label + ". " + c.tooltip);
    }
    return pill;
  }

  function renderIssueSummary(container, judgeProgress, iterations) {
    var issues = [];
    var its = iterations || [];
    if (its.length) {
      its.forEach(function (it) {
        if (!it || it.ok) { return; }
        issues.push(classifyOutcome("ERROR", it.error, it.error_code));
      });
    }
    (judgeProgress || []).forEach(function (jp) {
      var st = String(jp.state || "").toUpperCase();
      var bad = (jp.failed || 0) > 0 || (st !== "OK" && st !== "DONE" && st !== "PENDING" && st !== "RUNNING" && st !== "NOT_NEEDED" && st !== "");
      if (!bad) { return; }
      if (its.length && (jp.failed || 0) > 0 && st !== "SKIPPED") { return; }
      if (its.length && st === "SKIPPED") {
        issues.push(classifyOutcome(jp.state, jp.last_outcome, jp.error_code));
        return;
      }
      if (!its.length) {
        var n = Math.max(1, jp.failed || 0);
        for (var i = 0; i < n; i++) { issues.push(classifyOutcome(st === "SKIPPED" ? "SKIPPED" : "ERROR", jp.last_outcome, jp.error_code)); }
      }
    });
    if (!issues.length) { return; }
    var groups = { provider: {}, judge: {}, calibration: {}, skipped: {}, other: {} };
    var counts = { provider: 0, judge: 0, calibration: 0, skipped: 0, other: 0 };
    issues.forEach(function (c) {
      var g = c.group || "other";
      counts[g] += 1;
      groups[g][c.phrase] = (groups[g][c.phrase] || 0) + 1;
    });
    function part(g, noun) {
      if (!counts[g]) { return null; }
      var bits = Object.keys(groups[g]).map(function (p) { return groups[g][p] + " " + p; });
      return counts[g] + " " + noun + " (" + bits.join(", ") + ")";
    }
    var parts = [part("provider", "provider"), part("judge", "judge output"), part("calibration", "calibration integrity"), part("skipped", "skipped"), part("other", "other")].filter(Boolean);
    var strip = make("p", null, "issue-summary");
    strip.appendChild(make("strong", "Issues during run: "));
    strip.appendChild(make("span", parts.join(" · ")));
    container.appendChild(strip);
  }

  function makeStatePill(state) {
    var st = String(state || "PENDING").toUpperCase();
    var mod = "pending";
    var icon = "○";
    if (st === "OK" || st === "NORTH OF STANDARD") { mod = "ok"; icon = "✓"; }
    else if (st === "RUNNING") { mod = "running"; icon = "●"; }
    else if (st === "ERROR" || st === "BELOW STANDARD") { mod = "error"; icon = "✕"; }
    else if (st === "SKIPPED" || st === "NOT DECIDED YET") { mod = "skipped"; icon = "–"; }
    var pill = make("span", null, "state-pill state-pill--" + mod);
    var glyph = make("span", icon);
    glyph.setAttribute("aria-hidden", "true");
    pill.appendChild(glyph);
    pill.appendChild(make("span", st));
    return pill;
  }


  /* ------------------------------------------------------------------
     Confidence interval + stopping-rule helpers
     ------------------------------------------------------------------ */
  function ciSpec(certainty) {
    if (certainty === "fast" || certainty === "80" || certainty === "80%") {
      return { level: "80%", z: 1.2816, certainty: "fast" };
    }
    if (certainty === "strict" || certainty === "99" || certainty === "99%") {
      return { level: "99%", z: 2.5758, certainty: "strict" };
    }
    return { level: "95%", z: 1.96, certainty: certainty || null };
  }
  function reportCi(rep) {
    var c = rep && rep.stopping_rules ? rep.stopping_rules.certainty : null;
    return ciSpec(c);
  }
  function seOf(p) { return (p && typeof p.se === "number" && isFinite(p.se)) ? p.se : 0; }
  function ciText(theta, se, ci) {
    if (typeof theta !== "number" || !isFinite(theta)) { return "—"; }
    if (typeof se !== "number" || !isFinite(se)) { return "—"; }
    return "[" + (theta - ci.z * se).toFixed(2) + ", " + (theta + ci.z * se).toFixed(2) + "]";
  }
  function latestJudgeEstimate(iterations, judge) {
    var found = null;
    (iterations || []).forEach(function (it) {
      if (it && it.judge === judge && it.ok && typeof it.theta === "number" && isFinite(it.theta)) { found = it; }
    });
    return found;
  }
  function fmtMoney(v) { return "$" + Number(v).toFixed(2); }
  function fmtSeconds(v) {
    var n = Number(v);
    return n >= 60 ? ((n / 60) % 1 === 0 ? (n / 60) + " min" : (n / 60).toFixed(1) + " min") : (n + " s");
  }
  function stopOutcome(rep, statusHint) {
    var sr = (rep && rep.stopping_rules) || {};
    var st = (rep && rep.adaptive_stop) || {};
    var reason = st.stop_reason || null;
    if (!reason && (statusHint === "canceled" || (rep && rep.status === "canceled"))) { reason = "CANCELED"; }
    var certOn = !!(sr.certainty);
    var certLevel = ciSpec(sr.certainty).level;
    var budgetOn = sr.max_dollars !== null && sr.max_dollars !== undefined;
    var timeOn = sr.max_seconds !== null && sr.max_seconds !== undefined;
    var readsCap = (rep && rep.reads ? rep.reads.requested : null) || sr.reads_requested;
    var calls = st.calls_made;
    if (calls === undefined || calls === null) { calls = rep && rep.reads ? rep.reads.calls_made : null; }
    var usableOk = rep && rep.reads && rep.reads.ok !== undefined ? rep.reads.ok : null;
    var failedCalls = rep && rep.reads ? (rep.reads.calls_failed !== undefined ? rep.reads.calls_failed : rep.reads.failed) : 0;
    var out = { headline: "Measurement finished", tone: "neutral", detail: "", pills: [] };
    var afterReads = calls !== null && calls !== undefined ? (" after " + calls + (calls === 1 ? " read" : " reads")) : "";
    var ruleCrossed = false, budgetHit = false, timeHit = false, capHit = false, userStop = false;
    if (reason === "JUDGES_UNAVAILABLE" || st.headline) {
      // Failed judge calls ended the run early. The note says how many, why, and what to do.
      capHit = reason === "READ_CAP_REACHED";
      userStop = reason === "CANCELED";
      out.headline = st.headline || "Partial result. Judge calls failed.";
      out.sentence = st.note || out.headline;
      out.detail = out.sentence.indexOf(out.headline) === 0 ? out.sentence.slice(out.headline.length).trim() : out.sentence;
      out.tone = "warn";
    } else if (reason === "STAGE_ISOLATED" || reason === "ONE_SIDED_BOUNDARY_CROSSED") {
      ruleCrossed = true;
      out.headline = "Stopped by: stopping rule crossed";
      out.detail = "Nominal " + certLevel + " boundary crossed" + afterReads + ". This is not a verified accuracy claim.";
      out.tone = "ok";
    } else if (reason === "SE_TEST_BACKSTOP") {
      out.headline = "Stopped by: precision stop";
      out.detail = "The precision limit was met" + afterReads + ", before the nominal " + certLevel + " boundary was crossed. This is not a verified accuracy claim.";
    } else if (reason === "DOLLAR_LIMIT_REACHED" || reason === "COST_STOP_REACHED") {
      budgetHit = true;
      out.headline = "Stopped by: Budget limit reached";
      out.detail = (budgetOn ? (fmtMoney(sr.max_dollars) + (sr.limits_shared ? " cap for the whole comparison" : " cap")) : "Budget cap") + (certOn ? (" reached before the nominal " + certLevel + " boundary was crossed.") : " reached.");
      out.tone = "warn";
    } else if (reason === "COST_UNKNOWN") {
      budgetHit = true;
      out.headline = "Stopped by: Budget limit (cost unknown)";
      out.detail = "Stopped because the next call's cost could not be checked against the budget.";
      out.tone = "warn";
    } else if (reason === "ELAPSED_TIME_LIMIT_REACHED") {
      timeHit = true;
      out.headline = "Stopped by: Time limit reached";
      out.detail = (timeOn ? (fmtSeconds(sr.max_seconds) + (sr.limits_shared ? " cap for the whole comparison" : " cap")) : "Time cap") + (certOn ? (" reached before the nominal " + certLevel + " boundary was crossed.") : " reached.");
      out.tone = "warn";
    } else if (reason === "POOL_EXHAUSTED") {
      out.headline = "Stopped by: Calibrated judges used";
      out.detail = "Every distinct calibrated judge was queried. Repeating a judge on this sample would not tighten the standard error.";
      out.tone = "warn";
    } else if (reason === "PROVIDER_CREDIT_EXHAUSTED") {
      out.headline = "Stopped by: Provider account out of credit";
      out.detail = st.note || "";
      out.tone = "warn";
    } else if (reason === "SINGLE_SAMPLE_FLOOR") {
      out.headline = "Stopped by: Single-sample precision floor";
      var floorDoc = rep && rep.score && rep.score.document ? rep.score.document : null;
      var floorSe = null;
      [st.se_total, floorDoc && floorDoc.se, floorDoc && floorDoc.se_target].forEach(function (value) {
        if (typeof value === "number" && isFinite(value) && value >= 0) {
          floorSe = floorSe === null ? value : Math.max(floorSe, value);
        }
      });
      var floorLevel = certOn ? certLevel : "95%";
      out.detail = "This single work sample reached the single-sample precision floor before " +
        floorLevel + " certainty could place it within one MHC stage.";
      if (floorSe !== null) {
        var shownSe = Math.ceil(floorSe * 1000 - 1e-9) / 1000;
        out.detail += " Total standard error: " + shownSe.toFixed(3) + " logits.";
      }
      out.detail += " Further reads of this sample would add very little precision. " +
        "For tighter certainty, average multiple independent work samples (2–4 samples) or use Active MHC evaluation. " +
        "For single-sample triage, select 80% certainty.";
      out.tone = "warn";
    } else if (reason === "READ_CAP_REACHED") {
      capHit = true;
      out.headline = "Stopped by: Read cap reached";
      out.detail = "Stopped at the read cap" + (calls !== null && calls !== undefined ? (" after " + calls + " calls") : "") + (certOn ? (" before the nominal " + certLevel + " boundary was crossed.") : ".");
      out.tone = certOn ? "warn" : "neutral";
    } else if (reason === "CANCELED") {
      userStop = true;
      out.headline = "Stopped by: Stopped by user";
      out.detail = "The run was canceled before a stopping rule was met.";
      out.tone = "neutral";
    } else if (reason) {
      out.headline = "Stopped by: " + String(reason).toLowerCase().replace(/_/g, " ");
      out.detail = st.decision_status ? ("Decision status: " + st.decision_status + ".") : "";
    } else {
      out.headline = "Stopped after: All requested reads completed";
      out.detail = "No adaptive stopping rule was reported for this run.";
    }
    out.pills.push({
      label: "Certainty" + (certOn ? (" (" + certLevel + ")") : ""),
      value: certOn ? (ruleCrossed ? "Crossed" : "Not crossed") : "Off",
      tone: ruleCrossed ? "ok" : (certOn ? "idle" : "off"),
      triggered: ruleCrossed
    });
    out.pills.push({
      label: "Budget",
      value: budgetOn ? (fmtMoney(sr.max_dollars) + (budgetHit ? " — Triggered" : "")) : "Off",
      tone: budgetHit ? "warn" : (budgetOn ? "idle" : "off"),
      triggered: budgetHit
    });
    out.pills.push({
      label: "Time",
      value: timeOn ? (fmtSeconds(sr.max_seconds) + (timeHit ? " — Triggered" : "")) : "Off",
      tone: timeHit ? "warn" : (timeOn ? "idle" : "off"),
      triggered: timeHit
    });
    var capValue;
    if (usableOk !== null && readsCap !== null && readsCap !== undefined) {
      capValue = usableOk + " / " + readsCap + " usable";
      if (failedCalls > 0) { capValue += " (" + failedCalls + " failed/timed out, excluded)"; }
    } else {
      capValue = calls !== null && calls !== undefined ? (calls + " calls") : "—";
    }
    out.pills.push({
      label: "Read cap",
      value: capValue + (capHit ? " — Triggered" : ""),
      tone: capHit ? "warn" : "idle",
      triggered: capHit
    });
    if (userStop) {
      out.pills.push({ label: "User", value: "Canceled", tone: "idle", triggered: true });
    }
    return out;
  }
  function renderStopStrip(container, rep, statusHint) {
    var o = stopOutcome(rep, statusHint);
    var strip = make("div", null, "stop-strip stop-strip--" + o.tone);
    var head = make("div", null, "stop-strip-head");
    head.appendChild(make("strong", o.headline, "stop-strip-title"));
    if (o.detail) { head.appendChild(make("span", o.detail, "stop-strip-detail")); }
    strip.appendChild(head);
    var pills = make("ul", null, "stop-rule-list");
    pills.setAttribute("aria-label", "Stopping rules and their status");
    o.pills.forEach(function (p) {
      var li = make("li", null, "stop-rule-pill stop-rule-pill--" + p.tone + (p.triggered ? " is-triggered" : ""));
      li.appendChild(make("span", p.label + ": ", "stop-rule-name"));
      li.appendChild(make("span", p.value, "stop-rule-value"));
      pills.appendChild(li);
    });
    strip.appendChild(pills);
    container.appendChild(strip);
    return strip;
  }

  function activeStageScale() {
    if (!S.cfg || !S.cfg.stage_scale) { return null; }
    var scale = S.cfg.stage_scale;
    if (!scale || !Array.isArray(scale.cuts) || !scale.cuts.length) { return null; }
    return scale;
  }

  function formatStagePrimary(stageObj) {
    if (!stageObj || stageObj.level === undefined || stageObj.level === null) { return null; }
    return "L" + stageObj.level + " " + (stageObj.label || "");
  }

  function formatStageCiPrimary(stageCiObj) {
    if (!stageCiObj || stageCiObj.low_level === undefined || stageCiObj.high_level === undefined) { return null; }
    var lo = "L" + stageCiObj.low_level + " " + (stageCiObj.low_label || "");
    var hi = "L" + stageCiObj.high_level + " " + (stageCiObj.high_label || "");
    if (stageCiObj.low_level === stageCiObj.high_level) { return lo; }
    return lo + " – " + hi;
  }

  /* Says where the displayed interval falls on the stage bands. It never places the sample in a level. */
  function stageIntervalSentence(stageCiObj, level) {
    var note = " (display only, not a level claim).";
    if (!stageCiObj || stageCiObj.low_level === undefined || stageCiObj.high_level === undefined) {
      return "No " + level + " interval is available to place on the stage bands" + note;
    }
    if (stageCiObj.low_level === stageCiObj.high_level) {
      return "The displayed " + level + " interval falls within the L" + stageCiObj.low_level + " band of the Oct 25 cuts" + note;
    }
    return "The displayed " + level + " interval spans L" + stageCiObj.low_level + " to L" + stageCiObj.high_level + note;
  }

  function renderNonVeniceNotice(container, noteText) {
    var box = make("div", null, "non-venice-notice");
    box.setAttribute("role", "note");
    var icon = makeSvg("svg", {
      "class": "icon notice-icon",
      width: "16",
      height: "16",
      viewBox: "0 0 16 16",
      fill: "none",
      stroke: "currentColor",
      "stroke-width": "1.5",
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      "aria-hidden": "true"
    });
    icon.appendChild(makeSvg("circle", { cx: "8", cy: "8", r: "6" }));
    icon.appendChild(makeSvg("path", { d: "M8 7v4" }));
    icon.appendChild(makeSvg("circle", { cx: "8", cy: "5", r: "0.5", fill: "currentColor" }));
    box.appendChild(icon);
    box.appendChild(make("span", noteText || "This judge was calibrated on Venice.ai and routed through another host."));
    container.appendChild(box);
  }

  var plumbClipSeq = 0;

  function stageForLogitClient(logit) {
    var scale = activeStageScale();
    if (!scale || typeof logit !== "number" || !isFinite(logit)) { return null; }
    var cuts = (scale.cuts || []).slice().sort(function (a, b) { return a.logit - b.logit; });
    var i = 0;
    while (i < cuts.length && cuts[i].logit <= logit) { i += 1; }
    var level = 7 + i;
    var label = "";
    (scale.levels || []).forEach(function (lv) {
      if (lv.level === level) { label = lv.label || ""; }
    });
    return { level: level, label: label };
  }

  function stageCiForRangeClient(low, high) {
    var lo = stageForLogitClient(low);
    var hi = stageForLogitClient(high);
    if (!lo || !hi) { return null; }
    return {
      low_level: lo.level,
      low_label: lo.label,
      high_level: hi.level,
      high_label: hi.label
    };
  }

  function plumbHalf(se, ci) {
    return ((typeof se === "number" && isFinite(se) && se > 0) ? se : 0) * (ci && ci.z ? ci.z : 1.96);
  }

  function fitPlumbRowName(name, rightText) {
    var full = String(name || "");
    var rightWidth = String(rightText || "").length * 6.5;
    var available = 512 - rightWidth - 18;
    var maxChars = Math.max(4, Math.floor(available / 7.8));
    if (full.length <= maxChars) { return full; }
    return full.slice(0, Math.max(1, maxChars - 1)) + "…";
  }

  function plumbTargetSegments(bandBottom, lastY, labelYs) {
    var segments = [[bandBottom, lastY]];
    (labelYs || []).forEach(function (labelY) {
      var skipTop = labelY - 14;
      var skipBot = labelY + 4;
      var next = [];
      segments.forEach(function (seg) {
        if (seg[1] <= skipTop || seg[0] >= skipBot) {
          next.push(seg);
          return;
        }
        if (seg[0] < skipTop) { next.push([seg[0], skipTop]); }
        if (seg[1] > skipBot) { next.push([skipBot, seg[1]]); }
      });
      segments = next;
    });
    return segments.filter(function (seg) { return seg[1] - seg[0] > 1; });
  }

  function renderMhcRuler(container, theta, se, isPlaceholder, labelText, ci, stageObj, stageCiObj, options) {
    empty(container);
    options = options || {};
    if (container && container.classList) {
      container.classList.add("ruler-wrap");
      container.classList.add("plumb-surface");
    }
    var head = make("div", null, "trace-heading-row ruler-heading-row");
    var sName = getScaleDisplay().shortName;
    var stageScale = !isPlaceholder ? activeStageScale() : null;
    var showStage = !!(stageScale && stageScale.cuts && stageScale.cuts.length);
    var rows = options.rows && options.rows.length ? options.rows : [{
      theta: theta, se: se, stageObj: stageObj, stageCiObj: stageCiObj, name: labelText || "Sample"
    }];
    var target = options.target || null;
    var multi = rows.length > 1;
    head.appendChild(make("h3", options.heading || (sName + " Location Continuum"), "trace-heading"));
    ci = ci || ciSpec(null);
    var first = rows[0] || {};
    theta = first.theta;
    se = first.se;
    stageObj = first.stageObj;
    stageCiObj = first.stageCiObj;
    var hasSe = typeof se === "number" && isFinite(se);
    var stagePrimary = showStage ? formatStagePrimary(stageObj) : null;
    var stageCiPrimary = showStage ? formatStageCiPrimary(stageCiObj) : null;

    if (options.captionStage) {
      head.appendChild(make("p", options.captionStage, "trace-caption trace-caption--stage"));
    } else if (typeof theta === "number" && isFinite(theta) && !multi) {
      if (stagePrimary) {
        var callout = stageCiPrimary && stageCiObj && stageCiObj.low_level === stageCiObj.high_level
          ? ("Inside " + stageCiPrimary + " (" + ci.level + " CI, display only)")
          : (stageCiPrimary ? ("Straddles " + stageCiPrimary + " (" + ci.level + " CI, display only)") : ("Likely stage: " + stagePrimary + " (display only)"));
        head.appendChild(make("p", callout, "trace-caption trace-caption--stage"));
      }
    }
    if (options.captionSecondary) {
      head.appendChild(make("p", options.captionSecondary, "trace-caption trace-caption--secondary"));
    } else if (typeof theta === "number" && isFinite(theta) && !multi) {
      if (stagePrimary) {
        var capSec = theta.toFixed(3) + " logits" + (hasSe ? (" · " + ci.level + " CI " + ciText(theta, se, ci) + " · SE " + se.toFixed(3)) : "");
        head.appendChild(make("p", capSec, "trace-caption trace-caption--secondary"));
      } else {
        var cap = "Location " + theta.toFixed(3) + (hasSe ? (" · " + ci.level + " CI " + ciText(theta, se, ci) + " · SE " + se.toFixed(3)) : "") + (isPlaceholder ? " (placeholder)" : " logits");
        head.appendChild(make("p", cap, "trace-caption"));
      }
    } else if (!(typeof theta === "number" && isFinite(theta)) && !multi) {
      head.appendChild(make("p", "No location estimate available", "trace-caption"));
    }
    container.appendChild(head);

    var drawable = rows.filter(function (row) { return typeof row.theta === "number" && isFinite(row.theta); });
    if (!drawable.length) { return; }

    var W = 560;
    var padL = 24, padR = 24;
    var plotW = W - padL - padR;
    var lo = Infinity, hi = -Infinity;
    drawable.forEach(function (row) {
      var half = plumbHalf(row.se, ci) || 0.5 * ci.z;
      lo = Math.min(lo, row.theta - half);
      hi = Math.max(hi, row.theta + half);
    });
    if (target && typeof target.theta === "number" && isFinite(target.theta)) {
      lo = Math.min(lo, target.theta);
      hi = Math.max(hi, target.theta);
    }
    var minX = isPlaceholder ? Math.min(0, Math.floor(lo - 0.5)) : Math.min(-4, Math.floor(lo - 1));
    var maxX = isPlaceholder ? Math.max(8, Math.ceil(hi + 0.5)) : Math.max(4, Math.ceil(hi + 1));
    function sxClamped(v) {
      var clamped = Math.max(minX, Math.min(maxX, v));
      return padL + ((clamped - minX) / (maxX - minX)) * plotW;
    }
    function sxFree(v) {
      return padL + ((v - minX) / (maxX - minX)) * plotW;
    }

    var bandTop = showStage ? (target ? 80 : 26) : 8;
    var bandH = 52;
    var bandBottom = showStage ? (bandTop + bandH) : 8;
    var hasTargetMark = !!(target && typeof target.theta === "number" && isFinite(target.theta));
    // Without stage bands, keep the target label and hexagon in their own space above the rows.
    var targetSpace = (!showStage && hasTargetMark) ? 46 : 0;
    var rowMeta = drawable.map(function (row) {
      var half = plumbHalf(row.se, ci);
      var rx = half > 0 ? (half * plotW / (maxX - minX)) : 0;
      var k = rx / 142;
      return { row: row, half: half, rx: rx, k: k, ry: 44 * k, tick: Math.max(9, 20 * k) };
    });
    var hasRowLabels = multi || !!options.rowLabels;
    var yPositions = [];
    var y = bandBottom + (hasRowLabels
      ? Math.max(36, 24 + rowMeta[0].ry + 4)
      : Math.max(22, rowMeta[0].ry + 4));
    if (!showStage) { y = Math.max(38, rowMeta[0].ry + 16) + targetSpace; }
    yPositions.push(y);
    for (var ri = 1; ri < rowMeta.length; ri++) {
      var pitch = hasRowLabels
        ? Math.max(76, rowMeta[ri - 1].ry + 28 + rowMeta[ri].ry + 8)
        : Math.max(76, rowMeta[ri - 1].ry + rowMeta[ri].ry + 8);
      y += pitch;
      yPositions.push(y);
    }
    var lastY = yPositions[yPositions.length - 1];
    var below = Math.max(36, rowMeta[rowMeta.length - 1].ry + 14);
    var H = lastY + below + (showStage ? 16 : 8);

    var notes = [];
    var ariaParts = [];
    drawable.forEach(function (row) {
      var rowHasSe = typeof row.se === "number" && isFinite(row.se);
      var bit = (row.name ? (row.name + ": ") : "") + row.theta.toFixed(3) + " logits";
      if (rowHasSe) { bit += ", " + ci.level + " confidence interval " + ciText(row.theta, row.se, ci); }
      if (row.comparison) { bit += ", " + row.comparison; }
      ariaParts.push(bit);
      if (row.theta < minX || row.theta > maxX) {
        notes.push("The location estimate is outside the axis.");
      } else if (rowHasSe && ((row.theta - row.se * ci.z) < minX || (row.theta + row.se * ci.z) > maxX)) {
        notes.push("The interval continues past the axis.");
      }
    });
    if (target && typeof target.theta === "number") {
      ariaParts.push("Target standard " + target.theta.toFixed(3) + " logits");
    }
    var ariaText = (stagePrimary && !multi
      ? ("Likely " + sName + " Stage " + stagePrimary + " (display only), " + theta.toFixed(3) + " logits with " + ci.level + " confidence interval " + (stageCiPrimary ? (stageCiPrimary + ", ") : "") + ciText(theta, se, ci) + " on the " + sName + " continuum. ")
      : (ariaParts.join(". ") + ". "))
      + (hasSe || drawable.some(function (row) { return typeof row.se === "number" && isFinite(row.se); })
        ? ("The shaded plumbline spans the " + ci.level + " confidence interval and its center mark is the location estimate.")
        : "The center mark is the location estimate.");
    if (target) { ariaText += " The dashed line marks the target standard."; }
    notes.forEach(function (note) { ariaText += " " + note; });

    var svg = makeSvg("svg", {
      "class": "ruler-svg",
      "viewBox": "0 0 " + W + " " + H,
      "role": "img",
      "aria-label": ariaText
    });

    if (showStage) {
      var cuts = stageScale.cuts.slice().sort(function (a, b) { return a.logit - b.logit; });
      var levelMap = {};
      (stageScale.levels || []).forEach(function (lv) { levelMap[lv.level] = lv.label; });
      var ciLo = drawable[0].theta;
      var ciHi = drawable[0].theta;
      drawable.forEach(function (row) {
        var half = plumbHalf(row.se, ci);
        ciLo = Math.min(ciLo, row.theta - half);
        ciHi = Math.max(ciHi, row.theta + half);
      });
      for (var bi = 0; bi <= cuts.length; bi++) {
        var bLo = bi === 0 ? minX : cuts[bi - 1].logit;
        var bHi = bi === cuts.length ? maxX : cuts[bi].logit;
        var bLevel = bi === 0 ? cuts[0].lower_level : cuts[bi - 1].upper_level;
        if (bHi <= minX || bLo >= maxX) { continue; }
        var xLo = sxClamped(Math.max(minX, bLo));
        var xHi = sxClamped(Math.min(maxX, bHi));
        var overlap = !(ciHi < bLo || ciLo > bHi);
        svg.appendChild(makeSvg("rect", {
          "class": "ruler-band" + (bi % 2 ? " ruler-band--alt" : "") + (overlap ? " ruler-band--ci" : ""),
          x: xLo.toFixed(1),
          y: String(bandTop),
          width: Math.max(0, xHi - xLo).toFixed(1),
          height: String(bandH)
        }));
        var spanPx = xHi - xLo;
        var name = levelMap[bLevel] || "";
        var bLbl = makeSvg("text", {
          "class": "ruler-stage-label",
          x: ((xLo + xHi) / 2).toFixed(1),
          y: String(bandTop + 16),
          "text-anchor": "middle"
        });
        bLbl.textContent = "L" + bLevel;
        var title = makeSvg("title");
        title.textContent = "L" + bLevel + (name ? (" " + name) : "");
        bLbl.appendChild(title);
        svg.appendChild(bLbl);
        if (spanPx >= 72 && name) {
          var nLbl = makeSvg("text", {
            "class": "ruler-stage-name",
            x: ((xLo + xHi) / 2).toFixed(1),
            y: String(bandTop + 30),
            "text-anchor": "middle"
          });
          nLbl.textContent = name;
          svg.appendChild(nLbl);
        }
      }
      cuts.forEach(function (c) {
        if (c.logit > minX && c.logit < maxX) {
          var cxCut = sxClamped(c.logit);
          svg.appendChild(makeSvg("line", {
            "class": "ruler-cut-line",
            x1: cxCut.toFixed(1),
            y1: String(bandTop),
            x2: cxCut.toFixed(1),
            y2: String(bandTop + bandH)
          }));
        }
      });
    }

    if (target && typeof target.theta === "number" && isFinite(target.theta)) {
      var tx = sxClamped(target.theta);
      var hexY = 34;
      var hex = makeSvg("polygon", {
        "class": "plumb-target-hex",
        points: [
          [tx, hexY - 9.25], [tx + 8, hexY - 4.625], [tx + 8, hexY + 4.625],
          [tx, hexY + 9.25], [tx - 8, hexY + 4.625], [tx - 8, hexY - 4.625]
        ].map(function (pt) { return pt[0].toFixed(1) + "," + pt[1].toFixed(1); }).join(" ")
      });
      svg.appendChild(hex);
      svg.appendChild(makeSvg("circle", { "class": "plumb-target-dot", cx: tx.toFixed(1), cy: String(hexY), r: "2.1" }));
      var tText = target.label || ("Target standard: " + target.theta.toFixed(2) + " logits");
      var tHalf = tText.length * 3.1;
      var tAnchor = "middle";
      var tX = tx;
      if (tx - tHalf < 2) { tAnchor = "start"; tX = 2; }
      else if (tx + tHalf > W - 2) { tAnchor = "end"; tX = W - 2; }
      var tLbl = makeSvg("text", {
        "class": "plumb-target-label",
        x: tX.toFixed(1),
        y: "12",
        "text-anchor": tAnchor
      });
      tLbl.textContent = tText;
      svg.appendChild(tLbl);
    }

    if (!target && !multi && typeof theta === "number") {
      var tagX = sxClamped(theta);
      var tag = makeSvg("text", { "class": "chart-axis-label ruler-marker-tag", x: tagX.toFixed(1), y: 14, "text-anchor": "middle" });
      tag.textContent = stagePrimary
        ? (stagePrimary + " (" + theta.toFixed(2) + " logits)")
        : ((labelText || "Sample") + ": " + theta.toFixed(2));
      svg.appendChild(tag);
    }

    var clipNeeded = rowMeta.some(function (meta) {
      return meta.row.theta < minX || meta.row.theta > maxX ||
        (meta.half > 0 && ((meta.row.theta - meta.half) < minX || (meta.row.theta + meta.half) > maxX));
    });
    var clipId = null;
    if (clipNeeded) {
      plumbClipSeq += 1;
      clipId = "plumbClip" + plumbClipSeq;
      var defs = makeSvg("defs");
      var clip = makeSvg("clipPath", { id: clipId });
      clip.appendChild(makeSvg("rect", { x: String(padL), y: "0", width: String(plotW), height: String(H) }));
      defs.appendChild(clip);
      svg.appendChild(defs);
    }

    var dots = [];
    rowMeta.forEach(function (meta, idx) {
      var row = meta.row;
      var yAxis = yPositions[idx];
      if (hasRowLabels) {
        var fullName = row.name || ("Candidate " + (idx + 1));
        var rightText = row.sub || "";
        if (row.comparisonShort) { rightText += (rightText ? " · " : "") + row.comparisonShort; }
        var visibleName = fitPlumbRowName(fullName, rightText);
        var nameEl = makeSvg("text", { "class": "plumb-row-name", x: String(padL), y: String(yAxis - 24) });
        nameEl.textContent = visibleName;
        if (visibleName !== fullName) {
          var nameTitle = makeSvg("title");
          nameTitle.textContent = fullName;
          nameEl.appendChild(nameTitle);
        }
        svg.appendChild(nameEl);
        if (row.sub || row.comparisonShort) {
          var subEl = makeSvg("text", { "class": "plumb-row-sub", x: String(W - padR), y: String(yAxis - 24), "text-anchor": "end" });
          subEl.textContent = row.sub || "";
          if (row.comparisonShort) {
            if (row.sub) { subEl.textContent += " · "; }
            var cmpSpan = makeSvg("tspan", { "class": "plumb-row-comparison" });
            cmpSpan.textContent = row.comparisonShort;
            if (row.comparison) {
              var cmpTitle = makeSvg("title");
              cmpTitle.textContent = row.comparison;
              cmpSpan.appendChild(cmpTitle);
            }
            subEl.appendChild(cmpSpan);
          }
          svg.appendChild(subEl);
          if (nameEl.getComputedTextLength && subEl.getComputedTextLength) {
            var guard = 0;
            var shown = visibleName;
            while (guard < 48 && shown.length > 2 &&
                   nameEl.getComputedTextLength() + subEl.getComputedTextLength() + 16 > plotW) {
              shown = shown.replace(/…$/, "");
              shown = shown.slice(0, Math.max(1, shown.length - 1)) + "…";
              nameEl.textContent = shown;
              guard += 1;
            }
            if (shown !== fullName && !nameEl.querySelector("title")) {
              var fitTitle = makeSvg("title");
              fitTitle.textContent = fullName;
              nameEl.appendChild(fitTitle);
            }
          }
        }
      }
      var estimateOutside = row.theta < minX || row.theta > maxX;
      var cx = estimateOutside ? sxClamped(row.theta) : sxFree(row.theta);
      var group = makeSvg("g", clipId ? { "clip-path": "url(#" + clipId + ")" } : {});
      if (meta.half > 0) {
        var radii = [
          [142, 44, "plumb-halo-a"],
          [106, 43, "plumb-halo-b"],
          [71, 42, "plumb-halo-c"],
          [42, 42, "plumb-halo-d"]
        ];
        radii.forEach(function (spec) {
          group.appendChild(makeSvg("ellipse", {
            "class": "plumb-halo " + spec[2],
            cx: cx.toFixed(1),
            cy: String(yAxis),
            rx: (spec[0] * meta.k).toFixed(1),
            ry: (spec[1] * meta.k).toFixed(1)
          }));
        });
      }
      svg.appendChild(group);
      svg.appendChild(makeSvg("line", { "class": "plumb-axis", x1: String(padL), y1: String(yAxis), x2: String(W - padR), y2: String(yAxis) }));
      var tickCount = 5;
      for (var i = 0; i < tickCount; i++) {
        var val = minX + (i / (tickCount - 1)) * (maxX - minX);
        var x = sxClamped(val);
        svg.appendChild(makeSvg("line", { "class": "plumb-axis-tick", x1: x.toFixed(1), y1: String(yAxis - 7), x2: x.toFixed(1), y2: String(yAxis + 7) }));
      }
      if (meta.half > 0) {
        [row.theta - meta.half, row.theta + meta.half].forEach(function (end) {
          if (end >= minX && end <= maxX) {
            var ex = sxFree(end);
            svg.appendChild(makeSvg("line", {
              "class": "plumb-ci-end",
              x1: ex.toFixed(1), y1: (yAxis - meta.tick).toFixed(1),
              x2: ex.toFixed(1), y2: (yAxis + meta.tick).toFixed(1)
            }));
          }
        });
      }
      var radius = Math.max(4, 13.2 * (meta.k || 0));
      if (!(meta.half > 0)) { radius = 4; }
      var dot = makeSvg("circle", { "class": "plumb-estimate", cx: cx.toFixed(1), cy: String(yAxis), r: radius.toFixed(1) });
      svg.appendChild(dot);
      dots.push({ cx: cx, cy: yAxis, r: radius });
    });

    if (target && typeof target.theta === "number") {
      var dashX = sxClamped(target.theta);
      var labelYs = hasRowLabels ? yPositions.map(function (yAxis) { return yAxis - 24; }) : [];
      plumbTargetSegments(targetSpace ? (34 + 9.25 + 4) : bandBottom, lastY, labelYs).forEach(function (seg) {
        svg.appendChild(makeSvg("line", {
          "class": "plumb-target",
          x1: dashX.toFixed(1), y1: Number(seg[0]).toFixed(1),
          x2: dashX.toFixed(1), y2: Number(seg[1]).toFixed(1)
        }));
      });
      dots.forEach(function (dot) {
        svg.appendChild(makeSvg("circle", { "class": "plumb-estimate", cx: dot.cx.toFixed(1), cy: String(dot.cy), r: dot.r.toFixed(1) }));
      });
    }

    var labelY = lastY + Math.max(22, rowMeta[rowMeta.length - 1].ry + 12);
    var tickCountLabels = 5;
    for (var li = 0; li < tickCountLabels; li++) {
      var lval = minX + (li / (tickCountLabels - 1)) * (maxX - minX);
      var lx = sxClamped(lval);
      var lanchor = li === 0 ? "start" : (li === tickCountLabels - 1 ? "end" : "middle");
      var llbl = makeSvg("text", { "class": showStage ? "chart-axis-label chart-axis-label--secondary" : "chart-axis-label", x: lx.toFixed(1), y: String(labelY), "text-anchor": lanchor });
      llbl.textContent = lval.toFixed(1);
      svg.appendChild(llbl);
    }
    if (showStage) {
      var unitLbl = makeSvg("text", { "class": "chart-axis-label chart-axis-label--secondary", x: String(W - padR), y: String(labelY + 14), "text-anchor": "end" });
      unitLbl.textContent = "logits (secondary)";
      svg.appendChild(unitLbl);
    }

    container.appendChild(svg);
    var key = make("p", null, "plumb-key");
    key.appendChild(make("span", null, "plumb-key-swatch")).setAttribute("aria-hidden", "true");
    var keyText = drawable.some(function (row) { return typeof row.se === "number" && isFinite(row.se); })
      ? ("Shaded plumbline: " + ci.level + " confidence interval. Center mark: location estimate.")
      : "Center mark: location estimate.";
    if (target) { keyText += " Hexagon: target standard."; }
    if (multi) { keyText = keyText.replace("confidence interval.", "confidence interval of each candidate."); }
    notes.forEach(function (note) { keyText += " " + note; });
    key.appendChild(document.createTextNode(keyText));
    container.appendChild(key);
  }

  function renderTrajectory(container, iterations, isPlaceholder, ci) {
    empty(container);
    var pts = (iterations || []).filter(function (it) {
      return it && typeof it.theta === "number" && isFinite(it.theta);
    });
    ci = ci || ciSpec(null);
    var head = make("div", null, "trace-heading-row");
    head.appendChild(make("h3", "Theta & " + ci.level + " CI Trajectory", "trace-heading"));
    if (pts.length >= 2) {
      var firstSe = pts[0].se;
      var last = pts[pts.length - 1];
      var summary = "Latest θ " + fmtFixed(last.theta) + " · " + ci.level + " CI " + ciText(last.theta, last.se, ci) + (isPlaceholder ? " (placeholder)" : "");
      if (typeof firstSe === "number" && typeof last.se === "number") {
        summary += "  (SE " + fmtNum(firstSe, 3) + " → " + fmtNum(last.se, 3) + ")";
      }
      head.appendChild(make("p", summary, "trace-caption"));
    } else {
      head.appendChild(make("p", "Waiting for at least two scored reads…", "trace-caption"));
    }
    container.appendChild(head);
    if (pts.length < 2) { return; }

    var W = 560, H = 168;
    var padL = 46, padR = 24, padT = 14, padB = 26;
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;

    var minStep = pts[0].step;
    var maxStep = pts[pts.length - 1].step;
    if (maxStep === minStep) { maxStep = minStep + 1; }

    var minY = Infinity, maxY = -Infinity;
    pts.forEach(function (p) {
      var se = seOf(p) * ci.z;
      if (p.theta - se < minY) { minY = p.theta - se; }
      if (p.theta + se > maxY) { maxY = p.theta + se; }
    });
    var spanY = maxY - minY;
    if (spanY < 0.2) { minY -= 0.2; maxY += 0.2; spanY = maxY - minY; }
    minY -= spanY * 0.08;
    maxY += spanY * 0.08;

    function sx(step) { return padL + ((step - minStep) / (maxStep - minStep)) * plotW; }
    function sy(val) { return padT + (1 - (val - minY) / (maxY - minY)) * plotH; }

    var svg = makeSvg("svg", {
      "class": "trajectory-svg",
      "viewBox": "0 0 " + W + " " + H,
      "role": "img",
      "aria-label": "Theta and " + ci.level + " confidence interval trajectory across " + pts.length + " scored steps"
    });

    [0, 0.5, 1].forEach(function (frac) {
      var v = minY + frac * (maxY - minY);
      var y = sy(v);
      svg.appendChild(makeSvg("line", { "class": "chart-grid", x1: padL, y1: y.toFixed(1), x2: W - padR, y2: y.toFixed(1) }));
      var lbl = makeSvg("text", { "class": "chart-axis-label", x: padL - 6, y: (y + 3).toFixed(1), "text-anchor": "end" });
      lbl.textContent = v.toFixed(2);
      svg.appendChild(lbl);
    });

    var stageScale = activeStageScale();
    if (stageScale) {
      var cuts = stageScale.cuts.slice().sort(function (a, b) { return a.logit - b.logit; });
      cuts.forEach(function (cut) {
        if (!cut || typeof cut.logit !== "number" || !isFinite(cut.logit)) { return; }
        if (cut.logit < minY || cut.logit > maxY) { return; }
        var y = sy(cut.logit);
        svg.appendChild(makeSvg("line", {
          "class": "chart-threshold",
          x1: padL, y1: y.toFixed(1), x2: W - padR, y2: y.toFixed(1),
          "stroke-dasharray": "3 4"
        }));
        var stageLabel = cut.upper_level !== undefined && cut.upper_level !== null ? ("L" + cut.upper_level) : "";
        if (stageLabel) {
          var cutLbl = makeSvg("text", {
            "class": "chart-threshold-label",
            x: (W - padR - 2).toFixed(1),
            y: (y - 3).toFixed(1),
            "text-anchor": "end"
          });
          cutLbl.textContent = stageLabel;
          svg.appendChild(cutLbl);
        }
      });
    }

    svg.appendChild(makeSvg("line", { "class": "chart-axis", x1: padL, y1: padT + plotH, x2: W - padR, y2: padT + plotH }));
    var xTicks = pts.length <= 8 ? pts.map(function (p) { return p.step; }) : [minStep, Math.round((minStep + maxStep) / 2), maxStep];
    xTicks.forEach(function (st, idx) {
      var anchor = idx === 0 ? "start" : (idx === xTicks.length - 1 ? "end" : "middle");
      var lbl = makeSvg("text", { "class": "chart-axis-label", x: sx(st).toFixed(1), y: H - 6, "text-anchor": anchor });
      lbl.textContent = "Step " + st;
      svg.appendChild(lbl);
    });

    var upper = pts.map(function (p) { return sx(p.step).toFixed(1) + "," + sy(p.theta + seOf(p) * ci.z).toFixed(1); });
    var lower = pts.slice().reverse().map(function (p) { return sx(p.step).toFixed(1) + "," + sy(p.theta - seOf(p) * ci.z).toFixed(1); });
    svg.appendChild(makeSvg("polygon", { "class": "chart-band", points: upper.concat(lower).join(" ") }));
    svg.appendChild(makeSvg("polyline", { "class": "chart-ci-edge", points: pts.map(function (p) { return sx(p.step).toFixed(1) + "," + sy(p.theta + seOf(p) * ci.z).toFixed(1); }).join(" ") }));
    svg.appendChild(makeSvg("polyline", { "class": "chart-ci-edge", points: pts.map(function (p) { return sx(p.step).toFixed(1) + "," + sy(p.theta - seOf(p) * ci.z).toFixed(1); }).join(" ") }));
    var innerUpper = pts.map(function (p) { return sx(p.step).toFixed(1) + "," + sy(p.theta + seOf(p)).toFixed(1); });
    var innerLower = pts.slice().reverse().map(function (p) { return sx(p.step).toFixed(1) + "," + sy(p.theta - seOf(p)).toFixed(1); });
    svg.appendChild(makeSvg("polygon", { "class": "chart-band-inner", points: innerUpper.concat(innerLower).join(" ") }));

    var linePts = pts.map(function (p) { return sx(p.step).toFixed(1) + "," + sy(p.theta).toFixed(1); }).join(" ");
    svg.appendChild(makeSvg("polyline", { "class": "chart-line", points: linePts }));

    pts.forEach(function (p, i) {
      var isLast = i === pts.length - 1;
      if (pts.length > 16 && !isLast && i !== 0 && i % 2 !== 0) { return; }
      svg.appendChild(makeSvg("circle", {
        "class": isLast ? "chart-dot-final" : "chart-dot",
        cx: sx(p.step).toFixed(1),
        cy: sy(p.theta).toFixed(1),
        r: isLast ? 4 : 2.75
      }));
    });

    container.appendChild(svg);

    var legend = make("div", null, "chart-legend");
    var l1 = make("span", null, "chart-legend-item");
    l1.appendChild(make("span", "", "legend-swatch-line"));
    l1.appendChild(make("span", isPlaceholder ? "Running mean (placeholder)" : "Running Rasch θ (logits)"));
    legend.appendChild(l1);
    var l2 = make("span", null, "chart-legend-item");
    l2.appendChild(make("span", "", "legend-swatch-band"));
    l2.appendChild(make("span", ci.level + " confidence interval" + (isPlaceholder ? " · placeholder" : "")));
    legend.appendChild(l2);
    var l3 = make("span", null, "chart-legend-item");
    l3.appendChild(make("span", "", "legend-swatch-inner"));
    l3.appendChild(make("span", "±1 standard error"));
    legend.appendChild(l3);
    container.appendChild(legend);
  }

  var STATE_KEY_GROUPS = [
    { title: "Provider", rows: [
      ["error", "✕", "Timed out", "Call exceeded provider timeout (excluded from usable-reads cap)."],
      ["error", "✕", "Unavailable", "Network error or 5xx provider outage (excluded from cap)."],
      ["skipped", "!", "Rate limited", "Provider throttled requests (HTTP 429)."],
      ["error", "✕", "Auth error", "Missing or rejected API key (401/403)."],
      ["error", "✕", "No credits", "Provider account out of credits (402)."],
      ["error", "✕", "Rejected", "Bad request or retired model slug (400/404)."]
    ] },
    { title: "Judge output & calibration", rows: [
      ["error", "✕", "Wrong model", "Provider served a different model than requested."],
      ["error", "✕", "Truncated", "Reply cut off at token limit (excluded from cap)."],
      ["error", "✕", "Refused", "Judge declined to rate the sample."],
      ["error", "✕", "Empty", "Blank completion returned."],
      ["error", "✕", "Off scale", "Rating outside 0\u20138 categories."],
      ["error", "✕", "Unparseable", "Reply had no usable category."]
    ] },
    { title: "Run status", rows: [
      ["ok", "✓", "Done", "Usable rating recorded."],
      ["running", "●", "Running", "Judge call in progress."],
      ["not-needed", "–", "Skipped: not needed", "Run stopped before this judge was needed."],
      ["skipped", "–", "Skipped", "Bypassed by failover or breaker policy."],
      ["pending", "○", "Pending", "Queued while the run is active."]
    ] }
  ];

  function makeStateKey() {
    var det = make("details", null, "state-key");
    var sum = make("summary", null, "state-key-toggle");
    sum.appendChild(make("span", "", "state-key-chevron"));
    sum.lastChild.setAttribute("aria-hidden", "true");
    sum.appendChild(make("span", "State key"));
    det.appendChild(sum);
    var panel = make("div", null, "state-key-panel");
    STATE_KEY_GROUPS.forEach(function (g) {
      var grp = make("div", null, "state-key-group");
      var h = make("h4", g.title, "state-key-group-title");
      grp.appendChild(h);
      var dl = make("dl", null, "state-key-list");
      g.rows.forEach(function (row) {
        var dt = make("dt");
        var pill = make("span", null, "state-pill state-pill--" + row[0]);
        var glyph = make("span", row[1]);
        glyph.setAttribute("aria-hidden", "true");
        pill.appendChild(glyph);
        pill.appendChild(make("span", row[2]));
        dt.appendChild(pill);
        dl.appendChild(dt);
        dl.appendChild(make("dd", row[3]));
      });
      grp.appendChild(dl);
      panel.appendChild(grp);
    });
    det.appendChild(panel);
    return det;
  }

  function currentCalibrationAudit() {
    if (S.report && S.report.calibration_audit) { return S.report.calibration_audit; }
    if (S.cfg && S.cfg.calibration_audit) { return S.cfg.calibration_audit; }
    return null;
  }

  function fmtMaybe(value, digits) {
    return (typeof value === "number" && isFinite(value)) ? fmtNum(value, digits) : "—";
  }

  function renderBoundarySeR5(container, payload, fallback) {
    if (!container) { return; }
    var src = payload && typeof payload === "object" ? payload : {};
    var r5 = src.boundary_se_r5 && typeof src.boundary_se_r5 === "object" ? src.boundary_se_r5 : src;
    var cfg = (S.cfg && S.cfg.boundary_se_r5) || fallback || {};
    var box = make("div", null, "boundary-se-matched");
    box.appendChild(make("h3", "Boundary SE: Oct 25 frozen ruler and Cal-2027.01 r5 matched-panel"));
    var oct = r5.se_combined_oct25;
    var adj = r5.se_combined_r5;
    if (typeof oct === "number" || typeof adj === "number") {
      box.appendChild(make("p", "Oct 25 frozen ruler combined SE: " + fmtMaybe(oct, 4)
        + " · Cal-2027.01 r5 matched-panel combined SE: " + fmtMaybe(adj, 4)));
      box.appendChild(make("p", "99% CI half-width · Oct 25: " + fmtMaybe(r5.ci99_half_width_oct25, 4)
        + " · Cal-2027.01 r5: " + fmtMaybe(r5.ci99_half_width_r5, 4)));
    } else if (cfg.se_cut) {
      var cut1213 = cfg.se_cut["12|13"] || {};
      box.appendChild(disclosureNode(make("p"), "Cal-2027.01 r5 se_cut summary is loaded from the sealed artifact. Frozen Oct 25 cut SEs stay on the Oct 25 ruler."));
      if (typeof cut1213.se_cut_r5 === "number") {
        box.appendChild(disclosureNode(make("p"), "12|13 Cal-2027.01 r5 se_cut = " + fmtMaybe(cut1213.se_cut_r5, 4)));
      }
    }
    if (r5.boundary) {
      box.appendChild(disclosureNode(make("p", null, "help-copy"), "Reported boundary: " + r5.boundary
        + (r5.se_cut_r5 != null ? (" · r5 se_cut " + fmtMaybe(r5.se_cut_r5, 4)) : "")
        + (r5.se_cut_oct25 != null ? (" · Oct 25 se_cut " + fmtMaybe(r5.se_cut_oct25, 4)) : "")));
    }
    var disclosure = src.upper_tail_disclosure_12_13 || r5.upper_tail_disclosure
      || cfg.upper_tail_disclosure_12_13;
    if (disclosure && disclosure.note) {
      box.appendChild(disclosureNode(make("p", null, "help-copy"), disclosure.note));
    } else if (cfg.disclosure) {
      box.appendChild(make("p", cfg.disclosure, "help-copy"));
    }
    box.appendChild(make("p", (cfg.unsigned_note || r5.unsigned_note
      || "COMMUNITY / UNSIGNED. These boundary SE values are exploratory reporting aids and they are not a credential."), "help-copy"));
    container.appendChild(box);
  }

  function renderPortfolioSummary(container, report) {
    if (!container || !report) { return; }
    var nTexts = typeof report.n_texts === "number" ? report.n_texts : 1;
    var portfolio = report.portfolio;
    if (nTexts <= 1 || !portfolio) { return; }
    var box = make("div", null, "portfolio-summary");
    box.appendChild(make("h3", "Multi-sample portfolio"));
    box.appendChild(make("p", "Pooled location: " + fmtMaybe(portfolio.theta_hat, 4)
      + " · 80% CI " + (portfolio.ci_80 ? (fmtMaybe(portfolio.ci_80[0], 3) + " to " + fmtMaybe(portfolio.ci_80[1], 3)) : "—")
      + " · 95% CI " + (portfolio.ci_95 ? (fmtMaybe(portfolio.ci_95[0], 3) + " to " + fmtMaybe(portfolio.ci_95[1], 3)) : "—")
      + " · 99% CI " + (portfolio.ci_99 ? (fmtMaybe(portfolio.ci_99[0], 3) + " to " + fmtMaybe(portfolio.ci_99[1], 3)) : "—")));
    if (typeof portfolio.between_text_sd === "number") {
      box.appendChild(make("p", "Between-text SD: " + fmtMaybe(portfolio.between_text_sd, 4), "help-copy"));
    }
    renderBoundarySeR5(box, portfolio);
    var wrap = make("div", null, "table-wrap");
    var tbl = make("table", null, "portfolio-sample-table");
    var thead = make("thead");
    var htr = make("tr");
    ["Sample", "Location", "SE engine", "Reads"].forEach(function (col) {
      var th = make("th", col);
      th.scope = "col";
      htr.appendChild(th);
    });
    thead.appendChild(htr);
    tbl.appendChild(thead);
    var tbody = make("tbody");
    (portfolio.per_text || []).forEach(function (row) {
      var tr = make("tr");
      tr.appendChild(make("td", String((row.text_idx || 0) + 1), "num-col"));
      tr.appendChild(make("td", fmtMaybe(row.theta_t, 4), "num-col"));
      tr.appendChild(make("td", fmtMaybe(row.se_engine_t, 4), "num-col"));
      tr.appendChild(make("td", row.n_reads === null || row.n_reads === undefined ? "—" : String(row.n_reads), "num-col"));
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    wrap.appendChild(tbl);
    box.appendChild(wrap);
    container.appendChild(box);

    var cap = report.capability || portfolio.capability;
    var capBox = make("div", null, "capability-summary");
    capBox.appendChild(make("h3", "Process Capability (Taguchi Cpk)"));
    if (cap && cap.available) {
      capBox.appendChild(make("p", "LSL (business goal lower limit on MHC): " + fmtMaybe(cap.lsl, 4)));
      capBox.appendChild(make("p", "theta_bar: " + fmtMaybe(cap.theta_bar, 4)
        + " · between-text SD s: " + fmtMaybe(cap.s_between, 4)
        + " · Taguchi tau: " + fmtMaybe(cap.tau, 4)));
      var ci = cap.cpl_ci_95;
      capBox.appendChild(make("p", "Cpl: " + fmtMaybe(cap.cpl, 4)
        + (ci ? (" · 95% CI " + fmtMaybe(ci[0], 3) + " to " + fmtMaybe(ci[1], 3)) : "")));
      capBox.appendChild(make("p", "Taguchi Cpm: " + fmtMaybe(cap.cpm, 4)
        + " · lower-tail Taguchi loss: " + fmtMaybe(cap.taguchi_shortfall_loss, 4)));
      if (cap.note) { capBox.appendChild(make("p", cap.note, "help-copy")); }
      if (cap.boundary_se_r5) {
        capBox.appendChild(make("p", "Taguchi Cpk reporting uses the same locations. Combined boundary SE · Oct 25 frozen ruler: "
          + fmtMaybe(cap.boundary_se_r5.se_combined_oct25, 4)
          + " · Cal-2027.01 r5 matched-panel: " + fmtMaybe(cap.boundary_se_r5.se_combined_r5, 4), "help-copy"));
      }
    } else {
      capBox.appendChild(make("p", (cap && cap.reason) || "Needs a business goal lower limit and at least 2 scored texts.", "help-copy"));
    }
    container.appendChild(capBox);
  }

  function bindScaleDetails(button, panel) {
    if (!button || !panel) { return; }
    button.setAttribute("aria-expanded", panel.hidden ? "false" : "true");
    button.addEventListener("click", function () {
      panel.hidden = !panel.hidden;
      button.setAttribute("aria-expanded", panel.hidden ? "false" : "true");
    });
  }
  ["passiveScales", "activeScales", "scaleFooter"].forEach(function (prefix) {
    bindScaleDetails(byId(prefix + "DetailsBtn"), byId(prefix + "Details"));
  });

  function renderScaleFooter(container, audit) {
    empty(container);
    var unsigned = !audit || audit.unsigned_stamp || audit.signature_status === "UNSIGNED";
    if (unsigned) {
      container.appendChild(make("p", "COMMUNITY / UNSIGNED · Not an XLNC credential.", "unsigned-stamp"));
    } else {
      container.appendChild(make("p", "Signed XLNC calibration pack.", "scale-signed-stamp"));
    }
    var line = make("div", null, "scale-footer-line");
    var dateText = "Calibration date not available.";
    if (audit && audit.calibration_date) {
      dateText = "Calibrated " + audit.calibration_date + ".";
    } else if (audit && audit.display) {
      dateText = audit.display;
    }
    var ageDetails = byId("scaleFooterAge");
    if (ageDetails) {
      if (audit && typeof audit.age_days === "number" && isFinite(audit.age_days)) {
        ageDetails.textContent = "Calibration age: " + audit.age_days + (audit.age_days === 1 ? " day." : " days.");
        ageDetails.hidden = false;
      } else {
        ageDetails.textContent = "";
        ageDetails.hidden = true;
      }
    }
    line.appendChild(make("span", dateText, "freshness-date"));
    var panel = byId("scaleFooterDetails");
    var button = make("button", "Details", "scale-details-btn");
    button.type = "button";
    button.id = "scaleFooterDetailsBtn";
    button.setAttribute("aria-controls", "scaleFooterDetails");
    button.setAttribute("aria-label", "Details: calibration and pack status");
    bindScaleDetails(button, panel);
    line.appendChild(button);
    var signed = make("a", "Signed packs", "scale-rail-link");
    signed.setAttribute("href", "https://xlnc.co/aim-deploy");
    signed.setAttribute("target", "_blank");
    signed.setAttribute("rel", "noopener noreferrer");
    line.appendChild(signed);
    container.appendChild(line);
    if (audit && audit.freshness_notice) {
      var cls = audit.freshness_tier === "stale" || audit.freshness_tier === "unknown" ? "freshness-stale" : "freshness-aging";
      var banner = make("p", audit.freshness_notice, cls + " calibration-age-notice");
      container.appendChild(banner);
    }
    if (audit && audit.calibration_age && audit.calibration_age.notice && audit.calibration_age.notice !== audit.freshness_notice) {
      var ageBanner = make("p", audit.calibration_age.notice, "freshness-stale calibration-age-notice");
      container.appendChild(ageBanner);
    }
  }

  function appendCalibrationUpdateHelp(container) {
    var details = make("details", null, "help-copy calibration-update-help");
    details.appendChild(make("summary", "Free annual snapshot and paid calibration updates"));
    var paragraphs = [
      "Open-source AIM Deploy receives a free baseline calibration snapshot once a year. XLNC makes an out-of-cycle swap only if a provider shuts down an included judge endpoint, so the repository still runs out of the box.",
      "Paid updates: The separate paid subscription, Annual Public LLM Judge Calibration Updates, costs US$3,600 per organization per year. It covers signed public judge calibration packs for the MHC scale. For this subscription, XLNC checks monthly for quiet provider drift and weekly for new models that are better, faster, or cheaper, and updates the calibration only when useful. The subscription renews automatically every year until canceled, and XLNC sends a renewal reminder email 30 days before renewal.",
      "The 100-day calibration-age notice applies to every pack, free or paid. A pack is stale when its manifest created date is more than 100 UTC calendar days old; exactly 100 days is not stale. Because the free baseline snapshot is released once a year, it is normal to see this notice from day 101 until you switch to the next annual free snapshot or install and select a newer signed paid update. The notice does not mean that another free snapshot is due. Scoring continues with the selected pack, and --strict still prints the full result and then exits 6.",
    ];
    paragraphs.forEach(function (text) {
      details.appendChild(make("p", text));
    });
    container.appendChild(details);
  }

  function renderPackFreshness(container, audit) {
    if (!container) { return; }
    if (container.id === "packFreshnessBox") {
      renderScaleFooter(container, audit);
      return;
    }
    empty(container);
    if (!audit) { return; }
    if (audit.unsigned_stamp || audit.signature_status === "UNSIGNED") {
      container.appendChild(make("p", audit.unsigned_stamp || UNSIGNED_STAMP, "unsigned-stamp"));
    }
    if (audit.display) {
      container.appendChild(make("p", audit.display, "freshness-date"));
    }
    if (audit.freshness_notice) {
      var cls = audit.freshness_tier === "stale" || audit.freshness_tier === "unknown" ? "freshness-stale" : "freshness-aging";
      var banner = make("p", audit.freshness_notice, cls + " calibration-age-notice");
      container.appendChild(banner);
    }
    if (audit.upgrade_line || audit.unsigned_stamp || audit.signature_status === "UNSIGNED") {
      container.appendChild(make("p", audit.upgrade_line || UPGRADE_LINE, "upgrade-line"));
    }
    if (audit.freshness_notice && audit.freshness_tier !== "unknown") {
      appendCalibrationUpdateHelp(container);
    }
  }

  function showSampleColumn(iterations) {
    var nTexts = 1;
    if (S.report && typeof S.report.n_texts === "number") { nTexts = S.report.n_texts; }
    else if (isPortfolioMode()) { nTexts = Math.max(portfolioSampleCount(), 1); }
    if (nTexts > 1) { return true; }
    var rows = iterations || [];
    for (var i = 0; i < rows.length; i++) {
      if (rows[i] && typeof rows[i].text_idx === "number" && rows[i].text_idx > 0) { return true; }
      if (rows[i] && typeof rows[i].sample === "number" && rows[i].sample > 1) { return true; }
    }
    return false;
  }

  function sampleLabel(row) {
    if (!row) { return "—"; }
    if (typeof row.sample === "number") { return String(row.sample); }
    if (typeof row.text_idx === "number") { return String(row.text_idx + 1); }
    return "—";
  }

  function showItemColumn(iterations) {
    var count = 1;
    if (S.cfg && typeof S.cfg.item_count === "number" && isFinite(S.cfg.item_count)) {
      count = S.cfg.item_count;
    } else if (S.cfg && S.cfg.pack_summary && typeof S.cfg.pack_summary.item_count === "number") {
      count = S.cfg.pack_summary.item_count;
    }
    if (count > 1 || (S.cfg && S.cfg.item_count > 1) || (S.cfg && S.cfg.pack_summary && S.cfg.pack_summary.item_count > 1)) { return true; }
    var rows = iterations || [];
    for (var i = 0; i < rows.length; i++) {
      var it = rows[i];
      if (!it) { continue; }
      if (it.item_id || it.item || (typeof it.item_index === "number")) { return true; }
    }
    return false;
  }

  function itemLabel(row) {
    if (!row) { return "—"; }
    if (row.item_id) { return String(row.item_id); }
    if (row.item) { return String(row.item); }
    if (typeof row.item_index === "number") { return String(row.item_index); }
    return "—";
  }

  function progressByJudge(judgeProgress) {
    var map = {};
    (judgeProgress || []).forEach(function (jp) {
      if (jp && jp.judge) { map[jp.judge] = jp; }
    });
    return map;
  }

  function fmtFixed(v) {
    if (typeof v !== "number" || !isFinite(v)) { return "—"; }
    var text = v.toFixed(2);
    return text === "-0.00" ? "0.00" : text;
  }

  function middleJudgeName(judge, judges) {
    var name = judge === null || judge === undefined ? "" : String(judge);
    var limit = 32;
    if (name.length <= limit) { return name; }
    var common = 0;
    (judges || []).forEach(function (other) {
      other = String(other || "");
      if (other === name) { return; }
      var i = 0;
      while (i < name.length && i < other.length && name.charAt(i) === other.charAt(i)) { i += 1; }
      if (i > common) { common = i; }
    });
    var headLen = 7;
    var start = Math.min(common, name.length - 1);
    if (start < headLen) { start = headLen; }
    var tail = name.slice(start);
    var tailLimit = limit - headLen - 1;
    if (tail.length > tailLimit) {
      // Keep the beginning of the distinguishing part and the end of the model ID.
      var endLen = 6;
      tail = tail.slice(0, tailLimit - endLen - 1) + "…" + tail.slice(-endLen);
    }
    return name.slice(0, headLen) + "…" + tail;
  }

  function buildJudgeProgress(container, judgeProgress, panelMap, iterations, ci, isTerminal, poolTotal) {
    empty(container);
    if (!judgeProgress) { judgeProgress = []; }
    if (!iterations) { iterations = []; }
    ci = ci || ciSpec(null);
    var stageScale = activeStageScale();
    var withItem = showItemColumn(iterations);
    var withSample = showSampleColumn(iterations);
    var jpMap = progressByJudge(judgeProgress);

    var head = make("div", null, "trace-heading-row");
    head.appendChild(make("h3", "Judge Progress", "trace-heading"));
    var used = judgeProgress.length;
    poolTotal = poolTotal || (S.report && S.report.pool_total) || (S.cfg && S.cfg.pack_summary && S.cfg.pack_summary.calibrated_identities_total) || used;
    var caption = used + " of " + poolTotal + " calibrated judges used · selected adaptively by MCpk";
    if (iterations.length) {
      caption += " · " + iterations.length + " read" + (iterations.length === 1 ? "" : "s") + " recorded";
    }
    head.appendChild(make("p", caption, "trace-caption"));
    head.appendChild(makeStateKey());
    container.appendChild(head);

    var wrap = make("div", null, "table-wrap");
    var tbl = make("table", null, "judge-progress-table");
    var colgroup = make("colgroup");
    tbl.appendChild(colgroup);
    var thead = make("thead");
    var htr = make("tr");
    renderIssueSummary(container, judgeProgress, iterations);
    var cols = ["Step"];
    if (withSample) { cols.push("Sample"); }
    cols.push("Judge");
    if (withItem) { cols.push("Item"); }
    cols = cols.concat(["Rating", getScaleDisplay().shortName + " range (" + ci.level + " CI)", "θ", "SE / ΔSE", "Latency"]);
    cols.forEach(function (col, idx) {
      var cls = (col === "Judge") ? "col-judge" : "num-col";
      if (col.indexOf(" range (") !== -1 && stageScale && S.live) { cls = "ci-range--stage"; }
      var th = make("th", col, cls);
      th.scope = "col";
      var kind = col.indexOf(" range (") !== -1 ? "range" :
        ({ "Step": "step", "Sample": "sample", "Judge": "judge", "Item": "item", "Rating": "rating",
           "θ": "theta", "SE / ΔSE": "se", "Latency": "latency" }[col]);
      th.className += " progress-col-" + kind;
      if (kind === "range") { th.title = "MHC stages and confidence interval in logits"; }
      if (kind === "theta") { th.title = "Theta (logits)"; }
      htr.appendChild(th);
      var cg = make("col", null, "progress-col-" + kind);
      colgroup.appendChild(cg);
    });
    thead.appendChild(htr);
    tbl.appendChild(thead);

    var tbody = make("tbody");
    var colCount = cols.length;
    if (!iterations.length && !judgeProgress.length) {
      var emptyRow = make("tr");
      var emptyCell = make("td", "Waiting for the adaptive panel to select the first judge…", "judge-progress-empty");
      emptyCell.colSpan = colCount;
      emptyRow.appendChild(emptyCell);
      tbody.appendChild(emptyRow);
    }

    var allJudges = [];
    iterations.concat(judgeProgress).forEach(function (row) {
      if (row && row.judge && allJudges.indexOf(row.judge) === -1) { allJudges.push(row.judge); }
    });
    Object.keys(panelMap || {}).forEach(function (judge) {
      if (allJudges.indexOf(judge) === -1) { allJudges.push(judge); }
    });

    function appendJudgeCell(tr, judge) {
      var meta = panelMap[judge] || {};
      var tdJudge = make("td", null, "col-judge");
      var jcell = make("span", null, "judge-cell");
      jcell.appendChild(makeProviderMark(meta.family_group, judge, true));
      var full = judge === null || judge === undefined ? "" : String(judge);
      var short = middleJudgeName(full, allJudges);
      var idSpan = make("span", short, "judge-cell-id");
      idSpan.title = full;
      if (short !== full) {
        idSpan.setAttribute("aria-hidden", "true");
      }
      jcell.appendChild(idSpan);
      if (short !== full) { jcell.appendChild(make("span", full, "sr-only")); }
      tdJudge.title = full;
      tdJudge.appendChild(jcell);
      tr.appendChild(tdJudge);
    }

    function appendJudgeOutcome(tr, state, detail, code) {
      var tdJudge = tr.querySelector(".col-judge");
      if (!tdJudge) { return; }
      var status = make("span", null, "judge-cell-status");
      status.appendChild(makeOutcomePill(state, detail, code, !!isTerminal));
      if (detail && state === "ERROR") {
        var det = make("span", detail, "help-copy outcome-detail");
        det.title = detail;
        status.appendChild(det);
      }
      tdJudge.appendChild(status);
    }

    function appendRangeCell(tr, est, jp) {
      var stCi = (jp && jp.stage_ci) || (est && est.stage_ci) || null;
      var stCiPrimary = (stageScale && S.live && stCi) ? formatStageCiPrimary(stCi) : null;
      if (stCiPrimary) {
        var tdRange = make("td", null, "num-col ci-range ci-range--stage");
        var compact = "L" + stCi.low_level;
        if (stCi.low_level !== stCi.high_level) { compact += "–L" + stCi.high_level; }
        var fullRange = "L" + stCi.low_level + " " + (stCi.low_label || "");
        if (stCi.low_level !== stCi.high_level) {
          fullRange += " to L" + stCi.high_level + " " + (stCi.high_label || "");
        }
        tdRange.title = fullRange.trim();
        if (est && typeof est.theta === "number") {
          tdRange.title += " · " + ciText(est.theta, est.se, ci) + " logits";
        }
        tdRange.appendChild(make("span", compact, "ci-stage-primary"));
        tr.appendChild(tdRange);
      } else {
        var plainRange = make("td", est && typeof est.theta === "number" ? ciText(est.theta, est.se, ci) : "—", "num-col ci-range");
        if (est && typeof est.theta === "number") { plainRange.title = ciText(est.theta, est.se, ci) + " logits"; }
        tr.appendChild(plainRange);
      }
    }

    function appendSeCell(tr, se, delta) {
      var td = make("td", null, "num-col");
      var box = make("span", null, "se-delta-cell");
      box.appendChild(make("span", fmtFixed(se)));
      var deltaStr = "—";
      var deltaCls = "";
      if (typeof delta === "number" && isFinite(delta)) {
        deltaStr = "Δ " + (delta > 0 && fmtFixed(delta) !== "0.00" ? "+" : "") + fmtFixed(delta);
        box.title = "SE " + fmtNum(se, 4) + " · ΔSE " + fmtNum(delta, 4);
        if (delta < 0) { deltaCls = "delta-down"; }
        else if (delta > 0) { deltaCls = "delta-up"; }
      } else {
        deltaStr = "Δ —";
      }
      var sep = make("span", "/", "se-delta-separator");
      sep.setAttribute("aria-hidden", "true");
      box.appendChild(sep);
      box.appendChild(make("span", deltaStr, deltaCls));
      td.appendChild(box);
      tr.appendChild(td);
    }

    iterations.forEach(function (it, index) {
      var jp = jpMap[it.judge] || {};
      var tr = make("tr");
      tr.setAttribute("data-row-key", "step:" + (it.step === null || it.step === undefined ? index : it.step));
      tr.appendChild(make("td", it.step === null || it.step === undefined ? "—" : String(it.step), "num-col"));
      if (withSample) { tr.appendChild(make("td", sampleLabel(it), "num-col")); }
      appendJudgeCell(tr, it.judge);
      if (withItem) { tr.appendChild(make("td", itemLabel(it), "num-col col-item")); }
      tr.appendChild(make("td", it.rating === null || it.rating === undefined ? "—" : String(it.rating), "num-col"));
      appendRangeCell(tr, it, jp);
      tr.appendChild(make("td", fmtFixed(it.theta), "num-col"));
      appendSeCell(tr, it.se, it.se_delta);
      var lat = (typeof it.latency_ms === "number" && isFinite(it.latency_ms)) ? ((it.latency_ms / 1000).toFixed(1) + "s") : "—";
      tr.appendChild(make("td", lat, "num-col"));
      if (!it.ok) { appendJudgeOutcome(tr, "ERROR", it.error, it.error_code); }
      tbody.appendChild(tr);
    });

    var seen = {};
    iterations.forEach(function (it) { if (it && it.judge) { seen[it.judge] = true; } });
    judgeProgress.forEach(function (jp) {
      if (!jp || !jp.judge) { return; }
      if (seen[jp.judge] && jp.state !== "RUNNING" && jp.state !== "PENDING") { return; }
      if (seen[jp.judge] && jp.state !== "RUNNING") { return; }
      var tr = make("tr");
      tr.setAttribute("data-row-key", "judge:" + jp.judge);
      tr.appendChild(make("td", "—", "num-col"));
      if (withSample) { tr.appendChild(make("td", sampleLabel(jp), "num-col")); }
      appendJudgeCell(tr, jp.judge);
      if (withItem) { tr.appendChild(make("td", itemLabel(jp), "num-col col-item")); }
      tr.appendChild(make("td", "—", "num-col"));
      appendRangeCell(tr, latestJudgeEstimate(iterations, jp.judge), jp);
      var est = latestJudgeEstimate(iterations, jp.judge);
      tr.appendChild(make("td", est ? fmtFixed(est.theta) : "—", "num-col"));
      appendSeCell(tr, est ? est.se : null, null);
      tr.appendChild(make("td", "—", "num-col"));
      appendJudgeOutcome(tr, jp.state, jp.last_outcome, jp.error_code);
      tbody.appendChild(tr);
    });

    tbl.appendChild(tbody);
    wrap.appendChild(tbl);
    container.appendChild(wrap);
  }

  function renderJudgeProgress(container, judgeProgress, panelMap, iterations, ci, isTerminal, poolTotal) {
    if (!container) { return; }
    var oldWrap = container.querySelector(".table-wrap");
    const prevX = oldWrap ? oldWrap.scrollLeft : 0;
    var next = make("div");
    buildJudgeProgress(next, judgeProgress, panelMap, iterations, ci, isTerminal, poolTotal);
    var newWrap = next.querySelector(".table-wrap");
    var oldTable = oldWrap && oldWrap.querySelector("table");
    var newTable = newWrap && newWrap.querySelector("table");

    if (oldTable && newTable && oldTable.tHead && newTable.tHead &&
        oldTable.tHead.isEqualNode(newTable.tHead)) {
      var oldBefore = Array.prototype.filter.call(container.children, function (el) { return el !== oldWrap; });
      var newBefore = Array.prototype.filter.call(next.children, function (el) { return el !== newWrap; });
      var sameBefore = oldBefore.length === newBefore.length && oldBefore.every(function (el, i) {
        return el.isEqualNode(newBefore[i]);
      });
      if (!sameBefore) {
        oldBefore.forEach(function (el) { container.removeChild(el); });
        newBefore.forEach(function (el) { container.insertBefore(el, oldWrap); });
      }

      var body = oldTable.tBodies[0];
      var desired = Array.prototype.slice.call(newTable.tBodies[0].children);
      var existing = Object.create(null);
      Array.prototype.forEach.call(body.children, function (row) {
        existing[row.getAttribute("data-row-key") || "empty"] = row;
      });
      var wanted = Object.create(null);
      desired.forEach(function (row) { wanted[row.getAttribute("data-row-key") || "empty"] = true; });
      Array.prototype.slice.call(body.children).forEach(function (row) {
        var key = row.getAttribute("data-row-key") || "empty";
        if (!wanted[key]) { body.removeChild(row); }
      });

      // Pending judge rows follow recorded steps. Detach them while appending new steps.
      var hasNewSteps = desired.some(function (row) {
        var key = row.getAttribute("data-row-key") || "empty";
        return key.indexOf("step:") === 0 && !existing[key];
      });
      if (hasNewSteps) {
        Array.prototype.slice.call(body.children).forEach(function (row) {
          var key = row.getAttribute("data-row-key") || "";
          if (key.indexOf("judge:") === 0) { body.removeChild(row); }
        });
      }
      desired.forEach(function (row, index) {
        var key = row.getAttribute("data-row-key") || "empty";
        var old = existing[key];
        var node = old && old.isEqualNode(row) ? old : row;
        var current = body.children[index] || null;
        if (current === node) { return; }
        if (old && old.parentNode === body && old !== node) {
          body.replaceChild(node, old);
          current = body.children[index] || null;
          if (current === node) { return; }
        }
        if (!current) { body.appendChild(node); }
        else { body.insertBefore(node, current); }
      });
      oldWrap.scrollLeft = prevX;
      return;
    }

    empty(container);
    while (next.firstChild) { container.appendChild(next.firstChild); }
    if (newWrap) { newWrap.scrollLeft = prevX; }
  }

  function setRunStopState(running) {
    syncPackSwitch();
    var bar = byId("runStopBar");
    var btn = byId("stopRunBtn");
    if (!bar || !btn) { return; }
    var opening = running && bar.hidden;
    bar.hidden = !running;
    if (opening) { moveFocus(["runBtn"], "stopRunBtn"); }
    if (!running) {
      holdButton(btn, false);
      byId("stopRunLabel").textContent = "Stop run";
    }
  }

  function renderLiveTraceInto(snap, refs, ci, poolTotal) {
    var box = refs && refs.box;
    if (!box) { return; }
    var hasData = (snap.iterations && snap.iterations.length > 0) || (snap.judge_progress && snap.judge_progress.length > 0);
    box.hidden = !hasData;
    if (!hasData) { return; }
    var existingNotice = box.querySelector(".non-venice-notice");
    if (existingNotice) { existingNotice.remove(); }
    if (snap.routed_via_non_venice) {
      var nHolder = make("div");
      renderNonVeniceNotice(nHolder, snap.non_venice_host_note);
      if (nHolder.firstChild) { box.insertBefore(nHolder.firstChild, box.firstChild); }
    }
    var panelMap = buildPanelLookup(snap.panel);
    var isPlaceholder = !S.live || (snap.iterations && snap.iterations.length > 0 && !!snap.iterations[0].is_placeholder);
    var liveCi = ci || ciSpec(S.activeCertainty);
    var isTerminal = snap.status && snap.status !== "running" && snap.status !== "queued";
    renderTrajectory(refs.trajectory, snap.iterations, isPlaceholder, liveCi);
    renderJudgeProgress(refs.judgeProgress, snap.judge_progress, panelMap, snap.iterations, liveCi, isTerminal, poolTotal);
  }

  function renderLiveTrace(snap) {
    renderLiveTraceInto(snap, {
      box: byId("liveTraceBox"),
      trajectory: byId("liveTrajectory"),
      judgeProgress: byId("liveJudgeProgress")
    }, ciSpec(S.activeCertainty));
  }

  function resetCompareProgress() {
    var box = byId("cmpProgressBox");
    if (box) { box.hidden = true; }
    var btn = byId("cmpStopRunBtn");
    if (btn) { holdButton(btn, false); }
    if (byId("cmpStopRunLabel")) { byId("cmpStopRunLabel").textContent = "Stop run"; }
    clearCompareLiveTrace();
  }

  function clearCompareLiveTrace() {
    var box = byId("cmpLiveTraceBox");
    if (box) { box.hidden = true; }
    if (byId("cmpLiveTrajectory")) { empty(byId("cmpLiveTrajectory")); }
    if (byId("cmpLiveJudgeProgress")) { empty(byId("cmpLiveJudgeProgress")); }
    if (byId("cmpJudgeChips")) { empty(byId("cmpJudgeChips")); }
  }

  function fmtElapsed(ms) {
    var total = Math.max(0, Math.floor(ms / 1000));
    var mins = Math.floor(total / 60);
    var secs = total % 60;
    return mins + ":" + (secs < 10 ? "0" : "") + secs;
  }

  function updateCompareElapsed() {
    if (!S.cmpStartedAt || !byId("cmpElapsed")) { return; }
    byId("cmpElapsed").textContent = fmtElapsed(Date.now() - S.cmpStartedAt);
  }

  function renderCompareJudgeChips(snap) {
    var list = byId("cmpJudgeChips");
    if (!list) { return; }
    empty(list);
    (snap.judge_progress || []).forEach(function (row) {
      if (!row) { return; }
      var calls = row.calls || 0;
      var running = row.state === "RUNNING";
      if (!calls && !running) { return; }
      var item = make("li", null, "judge-chip" + (running ? " judge-chip--current" : ""));
      item.appendChild(make("span", row.judge || row.identity || "Judge"));
      item.appendChild(make("span", running ? "Reading now" : (calls + (calls === 1 ? " read" : " reads")), "judge-chip-state"));
      list.appendChild(item);
    });
  }

  function updateCompareProgress(snap, doneCount, totalSamples, modelName, sampleIndex, sampleCount) {
    updateCompareElapsed();
    var usable = snap && typeof snap.reads_ok === "number" ? snap.reads_ok : 0;
    if (byId("cmpUsableReads")) { byId("cmpUsableReads").textContent = String(usable); }
    var used = 0;
    ((snap && snap.judge_progress) || []).forEach(function (row) {
      if (row && (row.calls > 0 || row.state === "RUNNING")) { used += 1; }
    });
    var pool = snap && typeof snap.pool_total === "number" ? snap.pool_total : used;
    if (byId("cmpJudgesInUse")) { byId("cmpJudgesInUse").textContent = used + " of " + pool; }
    if (byId("cmpProgress")) {
      byId("cmpProgress").max = Math.max(1, totalSamples);
      byId("cmpProgress").value = doneCount;
    }
    if (modelName) {
      sayChanged("cmpProgressText", "Measuring " + modelName + ", sample " + sampleIndex + " of " + sampleCount);
    }
    if (snap) {
      progressNews(doneCount + Math.min(1, usable / Math.min(40, snap.reads_planned || snap.reads_requested || 40)),
        Math.max(1, totalSamples), snap.calls_failed || 0,
        "Measuring sample " + (doneCount + 1) + " of " + totalSamples + ". Usable reads of this sample: " + usable + ".");
      renderCompareJudgeChips(snap);
      try {
        renderLiveTraceInto(snap, {
          box: byId("cmpLiveTraceBox"),
          trajectory: byId("cmpLiveTrajectory"),
          judgeProgress: byId("cmpLiveJudgeProgress")
        }, ciSpec(S.activeCertainty), snap.pool_total);
      } catch (err) {
        sayChanged("cmpRunMsg", "The progress table could not be refreshed. The run status is still being checked.");
      }
    }
  }

  /* ------------------------------------------------------------------
     Spoken status: #runStatus is the live region for a run and for a comparison
     ------------------------------------------------------------------ */
  function startNews(words) {
    S.spoken = { quarter: 0, failed: false };
    sayChanged("runStatus", words);
  }

  // Speaks about each quarter of the run, and the first failed call. An adaptive run mostly ends long before a high
  // maximum, so a quarter is never more than 10 reads.
  function progressNews(done, total, failed, words) {
    var news = [];
    var quarter = done < total ? Math.floor(4 * done / Math.min(total, 40)) : 0;
    if (failed > 0 && !S.spoken.failed) {
      S.spoken.failed = true;
      news.push("A judge call failed and is not counted. The run continues.");
    }
    if (quarter > S.spoken.quarter) {
      S.spoken.quarter = quarter;
      news.push(words);
    }
    if (news.length) { sayChanged("runStatus", news.join(" ")); }
  }

  // A location in words. A missing location is never spoken as a number.
  function locationWords(theta, se, isPlaceholder) {
    if (typeof theta !== "number" || !isFinite(theta)) { return "No location was produced."; }
    return "Location " + fmtNum(theta, 2) + (isPlaceholder ? " (placeholder)" : " logits") + ", standard error " +
      (typeof se === "number" && isFinite(se) && se > 0 ? fmtNum(se, 2) : "not available") + ".";
  }

  // The age notice is spoken here because the result that shows it is built after the run.
  function endNews(lead, source, words, audit) {
    var news = [lead].concat(source === "mock" ? [S.cfg.labels.mock_banner] : [], words);
    if (audit && audit.freshness_notice) { news.push(audit.freshness_notice); }
    sayChanged("runStatus", news.join(" "));
  }

  function measurementNews(rep) {
    var loc = extractReportLocation(rep);
    var stop = stopOutcome(rep, null).headline;
    var partial = !!(rep.adaptive_stop && rep.adaptive_stop.headline);
    var ended = rep.ratings_source === "mock" ? "Demo run" : "Measurement";
    var words = [locationWords(loc.theta, loc.se, loc.isPlaceholder)];
    if (!partial) { words.push(stop + (/\.$/.test(stop) ? "" : ".")); }
    endNews(partial ? stop : (ended + (loc.theta === null || !isFinite(loc.theta) ? " ended." : " complete.")),
      rep.ratings_source, words, rep.calibration_audit || currentCalibrationAudit());
  }

  function comparisonNews(res) {
    endNews(res.partial ? res.partial.statement : "Comparison complete.", res.ratings_source,
      res.models.map(function (m) { return m.name + ": " + locationWords(m.meanTheta, m.pooledSe, res.isPlaceholder); }),
      currentCalibrationAudit());
  }

  /* ------------------------------------------------------------------
     Mode A — Run, Poll & Final Measurement Report
     ------------------------------------------------------------------ */
  function stopPolling() {
    if (S.timer) { clearTimeout(S.timer); S.timer = null; }
  }

  function poll() {
    if (!S.job) { return; }
    var job = S.job;
    askAgain("/api/status?job=" + encodeURIComponent(job), function (text) {
      if (S.job === job) { byId("runMsg").textContent = text; }
    }).then(function (res) {
      if (S.job !== job) { return; }
      if (res.status !== 200) {
        byId("runBtn").disabled = S.live && !hasAnyLiveKey();
        byId("cancelBtn").hidden = true;
        setRunStopState(false);
        moveFocus(["stopRunBtn", "cancelBtn"], "runBtn");
        byId("runMsg").textContent = message(res);
        if (res.status === 404) { loadRuns(); }  // the app was started again: the journal of the run is still there
        return;
      }
      var d = res.data;
      var reqCap = Math.max(1, d.reads_planned || d.reads_requested || 4);
      var okCount = d.reads_ok || 0;
      var failCount = d.calls_failed !== undefined ? d.calls_failed : (d.reads_failed || 0);
      byId("progress").max = reqCap;
      byId("progress").value = Math.min(reqCap, okCount);
      var progMsg = okCount + " / " + reqCap + " usable reads";
      if (failCount > 0) {
        progMsg += " · " + failCount + " failed/timed out (excluded from cap)";
      }
      if (d.attempts_cap) {
        progMsg += " · " + (d.calls_made || 0) + " / " + d.attempts_cap + " attempts";
      }
      sayChanged("progressText", progMsg);
      sayChanged("journalStatus", (d.journal && d.journal.problem) || "");
      setRunStopState(d.status === "running");
      try {
        renderLiveTrace(d);
      } catch (err) {
        sayChanged("runMsg", "The progress table could not be refreshed. The run status is still being checked.");
      }

      if (d.status === "running" || d.status === "queued") {
        byId("runBtn").disabled = true;
        progressNews(okCount, reqCap, failCount, okCount + " of at most " + reqCap + " usable reads.");
        S.timer = setTimeout(poll, 150);
        return;
      }
      byId("runBtn").disabled = S.live && !hasAnyLiveKey();
      byId("cancelBtn").hidden = true;
      setRunStopState(false);
      if (d.report && (d.status === "done" || d.report.partial)) {
        S.report = d.report;
        go(4);
        measurementNews(d.report);
        if (d.status === "done") { return; }
      }
      moveFocus(["stopRunBtn", "cancelBtn"], "runBtn");
      S.endedRunId = d.run_id;
      byId("saveEndedRunRecord").hidden = !d.run_id;
      if (!d.report || !d.report.partial) {  // a partial result has been announced above
        sayChanged("runStatus", d.status === "canceled"
          ? "Measurement stopped. No location is reported."
          : "Measurement failed. No location is reported.");
      }
      if (d.status === "canceled") {
        byId("runMsg").textContent = "Run canceled after " + d.calls_made + (S.live ? " live reads." : " mock reads. Nothing left this computer.");
      } else {
        byId("runMsg").textContent = d.error || S.cfg.refusals.RUN_FAILED;
      }
    });
  }

  // The judges that the unsigned pack in use sends to another model than the shipped routes do.
  function reroutedJudges() {
    var rows = S.live && S.cfg && S.cfg.rerouted_judges ? S.cfg.rerouted_judges : [];
    return rows.filter(function (row) { return !isJudgeDisabled(row.judge); });
  }

  // True when the pack in use can start a run. A live run on an unsigned pack that changes the model of a judge
  // first lists those judges and asks. One answer covers one start and only the list that was shown.
  function packReady(name, buttonId, msgId) {
    var box = empty(byId(name + "Routes"));
    box.hidden = true;
    if (getScaleDisplay().trust === "UNVERIFIED") {
      say(msgId, "The pack in use failed verification, so nothing was run. Remove it and install the pack file again, or use another pack.");
      return false;
    }
    var rows = reroutedJudges();
    var shown = JSON.stringify(rows);
    var ready = !rows.length || S.routesConfirmed === shown;
    S.routesConfirmed = null;
    if (ready) { return true; }
    var text = make("p", "This pack is COMMUNITY / UNSIGNED. It sends " + (rows.length === 1 ? "this judge" : "these " + rows.length + " judges") +
      " to a different model than the shipped routes do. Ratings would come from the model named here, and the price can differ.");
    text.id = name + "RoutesText";
    box.appendChild(text);
    var list = make("ul");
    rows.forEach(function (row) {
      list.appendChild(make("li", row.judge + ": sent to " + row.model + " (shipped route: " + row.shipped_model + ")"));
    });
    box.appendChild(list);
    var group = make("div", null, "button-group");
    var yes = make("button", "Use these models", "btn-primary");
    var no = make("button", "Do not run");
    yes.type = no.type = "button";
    yes.id = name + "RoutesConfirmBtn";
    no.id = name + "RoutesCancelBtn";
    yes.addEventListener("click", function () {
      S.routesConfirmed = shown;
      byId(buttonId).focus();
      byId(buttonId).click();
    });
    no.addEventListener("click", function () {
      empty(box).hidden = true;
      byId(buttonId).focus();
      say(msgId, "No judge call was made.");
    });
    group.appendChild(yes);
    group.appendChild(no);
    box.appendChild(group);
    box.hidden = false;
    say(msgId, "");
    focusView(text);
    return false;
  }

  byId("runBtn").addEventListener("click", function () {
    if (!S.keyOk) {
      toggleKeyDrawer(true);
      byId("runMsg").textContent = S.live ? "Add an API key for Venice.ai or another supported provider in Step 1 before running." : "Set a key (or click Use a made-up key) in the key panel above to run.";
      return;
    }
    if (S.picked.length === 0 || panelDisableWarning().blocking) {
      byId("runMsg").textContent = panelDisableWarning().text || "No calibrated judges are active. Re-enable at least one judge before running.";
      return;
    }
    if (!validateCostInput() || !validateTimeInput()) { return; }
    if (!packReady("run", "runBtn", "runMsg")) { return; }
    ensureMockSeverityDefault();
    var reads = byId("reads").value.trim();
    var portfolioTexts = isPortfolioMode() ? collectPortfolioTexts() : [];
    var body = {
      level: S.level || "L10",
      text: isPortfolioMode() ? (portfolioTexts[0] || "") : byId("ratedText").value,
      reads: reads === "" ? readsMax() : reads
    };
    if (isPortfolioMode()) {
      body.texts = portfolioTexts;
      var lsl = businessGoalLsl();
      if (typeof lsl === "number" && isFinite(lsl)) { body.lsl = lsl; }
      if (S.savedStandards && S.savedStandards.length && typeof S.savedStandards[0].theta === "number") {
        body.capability_target = S.savedStandards[0].theta;
      }
    }
    if (S.packsApiAvailable && S.activePackId) { body.pack = S.activePackId; body.pack_from_page = true; }
    if (!S.live) {
      body.judges = S.picked.slice();
      body.judge = S.judge;
      body.severity = severityNumber();
    }
    if (disabledJudgeList().length) { body.disabled_judges = disabledJudgeList(); }
    if (byId("saveRawReplies").checked) { body.save_raw_replies = true; }
    var difRun = difCurrent();
    if (difRun) {
      body.domain_mode = difRun.domain_mode;
      body.domain = difRun.domain_active;
    }
    body.has_target = false;
    var certVal = byId("certainty").value;
    S.activeCertainty = certVal || null;
    if (certVal) { body.certainty = certVal; }
    var maxD = byId("maxDollars").value.trim();
    if (byId("stopCostCheck").checked && maxD) {
      body.max_dollars = Number(maxD);
      var ct = byId("costTable").value.trim();
      if (ct) { body.cost_table = ct; }
    }
    var maxS = byId("maxSeconds").value.trim();
    if (byId("stopTimeCheck").checked && maxS) {
      body.max_seconds = Number(maxS);
    }
    if (S.live) { body.confirmed_routes = reroutedJudges(); }
    if (S.live && byId("journalText").checked) { body.journal_text = true; }

    byId("runBtn").disabled = true;
    byId("cancelBtn").hidden = false;
    setRunStopState(false);
    byId("progressBox").hidden = false;
    byId("liveTraceBox").hidden = true;
    byId("runMsg").textContent = "";
    byId("saveEndedRunRecord").hidden = true;
    say("endedRunRecordMsg", "");
    say("runRecordMsg", "");

    call("POST", "/api/run", body).then(function (res) {
      if (res.status !== 200) {
        byId("runBtn").disabled = S.live && !hasAnyLiveKey();
        byId("cancelBtn").hidden = true;
        setRunStopState(false);
        byId("progressBox").hidden = true;
        moveFocus(["cancelBtn"], "runBtn");
        byId("runMsg").textContent = message(res);
        if (res.status === 0) { loadRuns(); }  // the answer was lost, and the run may have started
        return;
      }
      S.job = res.data.job;
      S.liveRunStarted = S.liveRunStarted || S.live;
      setRunStopState(res.data.status ? res.data.status === "running" : true);
      byId("progress").max = res.data.reads_planned || res.data.reads_requested || 4;
      byId("progress").value = 0;
      sayChanged("progressText", "Starting adaptive calibrated panel measurement…");
      startNews("Measurement started. At most " + byId("progress").max + " usable reads.");
      stopPolling();
      poll();
    });
  });

  function cancelCurrentRun() {
    var btn = byId("stopRunBtn");
    if (!S.job || (btn && isHeld(btn))) { return; }
    var job = S.job;
    if (btn && !byId("runStopBar").hidden) {
      holdButton(btn, true);
      byId("stopRunLabel").textContent = "Stopping...";
    }
    return call("POST", "/api/cancel", { job: job }).then(function (res) {
      if (S.job === job && res && (res.status === 0 || res.status >= 400) && btn) {
        holdButton(btn, false);
        byId("stopRunLabel").textContent = "Stop run";
      }
      if (!res || res.status !== 0) { poll(); }  // with no answer, the status poll of the run is asking again already
    });
  }

  // Finds the runs that this page did not start or lost sight of: it follows one that is still going, and offers the
  // result of an earlier live run that never finished.
  function loadRuns() {
    return askAgain("/api/jobs", null).then(function (res) {
      if (res.status !== 200) { return; }
      drawUnfinishedRuns(res.data.unfinished || []);
      var going = (res.data.jobs || []).filter(function (row) { return row.status === "queued" || row.status === "running"; });
      if (going.length) { followRun(going[going.length - 1]); }
    });
  }

  function followRun(row) {
    if (row.live !== S.live) { setView(row.live ? "measure" : "simulation", true); }
    setMeasureMode("standard");
    if (row.kind === "active") {
      go(2);
      setScaleMode("active");
      S.activeJob = row.job;
      activeBusy(true);
      pollActiveScore(row.job);
      return;
    }
    stopPolling();
    S.job = row.job;
    S.activeCertainty = row.certainty || null;
    S.liveRunStarted = S.liveRunStarted || row.live;
    go(3);
    byId("runBtn").disabled = true;
    byId("cancelBtn").hidden = false;
    byId("progressBox").hidden = false;
    setRunStopState(true);
    poll();
  }

  function drawUnfinishedRuns(rows) {
    var list = empty(byId("unfinishedRunList"));
    byId("unfinishedRuns").hidden = rows.length === 0;
    rows.forEach(function (row) {
      var item = make("li", String(row.started_utc).replace("T", " ").slice(0, 16) + " UTC · L" + row.level + " · "
        + row.reads_ok + " usable, " + row.reads_failed + " failed ");
      var btn = make("button", "Show partial result", "btn-quiet");
      btn.type = "button";
      btn.addEventListener("click", function () { showUnfinishedRun(row); });
      item.appendChild(btn);
      list.appendChild(item);
    });
  }

  function showUnfinishedRun(row) {
    byId("unfinishedRunMsg").textContent = "";
    return call("POST", "/api/journal/report", { journal: row.journal }).then(function (res) {
      if (res.status !== 200 || !res.data) { byId("unfinishedRunMsg").textContent = message(res); return; }
      if (S.view !== "measure" && S.view !== "simulation") { setView("measure", true); }
      setMeasureMode("standard");
      if (res.data.kind === "active") {
        go(2);
        setScaleMode("active");
        S.activeScore = res.data.report;
        renderActiveScore(S.activeScore);
        say("activeScoreStatus", S.activeScore.live_run.note || "");
        offerActiveRecord(S.activeScore.run_id);
        focusView(byId("activeScoreResult"));
        return;
      }
      S.report = res.data.report;
      go(4);
    });
  }
  byId("cancelBtn").addEventListener("click", cancelCurrentRun);
  byId("stopRunBtn").addEventListener("click", cancelCurrentRun);

  function line(box, text, cls) {
    if (text) { box.appendChild(make("p", text, cls)); }
  }

  // Made-up ratings are named at the top of every result view, whatever mode the page is in now.
  function renderMockBanner(box, source) {
    if (source !== "mock") { return; }
    var banner = make("p", S.cfg.labels.mock_banner, "mock-banner");
    banner.setAttribute("role", "note");
    box.appendChild(banner);
  }

  // The first fields of a downloaded report.
  function ratingsSourceFields(source) {
    return source === "mock"
      ? { banner: S.cfg.labels.mock_banner, ratings_source: source }
      : { ratings_source: source };
  }

  // A comparison is live only when every rating behind it is, the target standard included.
  function comparisonRatingsSource(models, targetSource) {
    var sources = [];
    models.forEach(function (m) {
      m.samples.forEach(function (s) {
        if (s.not_measured && !s.report) { return; }
        sources.push(s.report ? s.report.ratings_source : null);
      });
    });
    var allLive = sources.length > 0 && sources.every(function (s) { return s === "live"; });
    return allLive && targetSource !== "mock" ? "live" : "mock";
  }

  // The sentences come from the report, so the page and the exports say the same. The block opens by itself when a
  // read was left out, a judge was off or failed, or a seat was borrowed from another level.
  function renderEvidence(box, report) {
    var ev = report && report.evidence;
    if (!ev || !ev.block_lines) { return; }
    var det = make("details", null, "audit-details evidence-details");
    det.open = ev.excluded.length > 0 || ev.disabled_judges.length > 0 || ev.failover.length > 0
      || ev.seats_used.some(function (row) { return row.substituted; });
    det.appendChild(make("summary", "Evidence used in this score"));
    ev.block_lines.forEach(function (t) { line(det, t); });
    box.appendChild(det);
  }

  function drawReport() {
    var root = empty(byId("report"));
    say("savedStandardMsg", "");
    byId("jumpToCompareBtn").hidden = true;
    var r = S.report;
    if (!r) { return; }

    var warn = make("div");
    renderMockBanner(warn, r.ratings_source);
    if (!S.live) {
      line(warn, r.labels.scoring_placeholder, "warnline");
      line(warn, r.labels.example_severity, "warnline");
    }
    var sdRep = getScaleDisplay();
    if (sdRep.trust === "XLNC_SIGNED") {
      var isUpd = String(sdRep.statusLabel || "").toUpperCase().indexOf("UPDATE") !== -1;
      line(
        warn,
        (isUpd ? "● " : "✓ ") + "XLNC Signed pack (" + sdRep.statusLabel + " · " + sdRep.calVersion + (sdRep.keyId ? (" · key " + sdRep.keyId) : "") + "). Verified offline on this computer.",
        isUpd ? "trustline-update" : "trustline-signed"
      );
    } else {
      line(warn, r.labels.trial, "warnline");
    }
    renderPackFreshness(warn, r.calibration_audit || currentCalibrationAudit());
    if (r.uncalibrated_item_caveat) {
      line(warn, "Item locations are declared uncalibrated. Scores use provisional item difficulties until a calibrated bank is installed.", "warnline");
    }
    root.appendChild(warn);

    if (r.routed_via_non_venice) {
      renderNonVeniceNotice(root, r.non_venice_host_note);
    }

    // MHC Location Continuum Ruler
    var loc = extractReportLocation(r);
    var stageScale = activeStageScale();
    var repStage = r.stage || (r.score && r.score.stage) || null;
    var repStageCi = r.stage_ci || (r.score && r.score.stage_ci) || null;
    var stdName = byId("standardName") ? byId("standardName").value.trim() : "";
    var rulerWrap = make("div", null, "ruler-wrap plumb-surface");
    var repCi = reportCi(r);
    renderMhcRuler(rulerWrap, loc.theta, loc.se, loc.isPlaceholder, stdName || "Sample", repCi, repStage, repStageCi);
    root.appendChild(rulerWrap);
    renderPortfolioSummary(root, r);

    // Stopping rule outcome strip
    renderStopStrip(root, r, null);

    // Score & Stopping summary
    var box = make("div");
    var sc = r.score;
    var value;
    if (S.live) {
      var doc = sc.document || {};
      var stagePrimary = (stageScale && repStage) ? formatStagePrimary(repStage) : null;
      var stageCiPrimary = (stageScale && repStageCi) ? formatStageCiPrimary(repStageCi) : null;
      if (stagePrimary) {
        var readout = make("div", null, "stage-readout");
        var kickerRow = make("div", null, "stage-readout-kicker-row");
        kickerRow.appendChild(make("span", "Likely " + getScaleDisplay().shortName + " Stage", "stage-readout-kicker"));
        kickerRow.appendChild(make("span", "Display only", "stage-display-pill"));
        readout.appendChild(kickerRow);
        readout.appendChild(make("p", stagePrimary, "stage-readout-primary"));
        if (stageCiPrimary) {
          readout.appendChild(make("p", repCi.level + " CI: " + stageCiPrimary, "stage-readout-ci"));
        }
        if (typeof r.p_theta_gt_cut === "number" && isFinite(r.p_theta_gt_cut)) {
          var cutLabel = (r.boundary && r.boundary.boundary) ? r.boundary.boundary : "the nearest boundary";
          readout.appendChild(make("p", "P(theta > " + cutLabel + " | data) = " + r.p_theta_gt_cut.toFixed(3) + " (secondary readout beside the 95% CI).", "boundary-probability"));
        }
        if (loc.theta !== null) {
          var secLine = loc.theta.toFixed(3) + " logits"
            + (loc.se !== null ? (" · " + repCi.level + " CI " + ciText(loc.theta, loc.se, repCi) + " · SE " + loc.se.toFixed(3)) : "");
          readout.appendChild(make("p", secLine, "stage-readout-secondary"));
        }
        if (stageScale.display_only_note) {
          readout.appendChild(make("p", stageScale.display_only_note, "stage-display-note"));
        }
        var takeaway = make("div", null, "plain-takeaway");
        var sentence1 = stageIntervalSentence(repStageCi, repCi.level);
        var stop = stopOutcome(r, null);
        var sentence2 = stop.sentence || stop.detail || stop.headline || "The measurement stopped after the selected reads.";
        var sentence3 = "Display-only stage labels come from Oct 25 linked cuts on an unsigned open pack and are not an XLNC credential.";
        takeaway.appendChild(make("p", sentence1));
        takeaway.appendChild(make("p", sentence2));
        takeaway.appendChild(make("p", sentence3));
        box.appendChild(readout);
        box.appendChild(takeaway);
      } else {
        value = doc.scored ? String((doc.location !== undefined ? doc.location : (doc.theta !== undefined ? doc.theta : ""))) : "No calibrated score";
        line(box, "Calibrated seat score: " + value, "scorevalue");
        if (sc.error && sc.error.message) { line(box, sc.error.message); }
      }
    } else {
      if (sc.location === null) {
        value = sc.state === "EXTREME" ? "No location (all reads gave the same category)" : "No location (no usable reads)";
      } else {
        value = String(sc.location);
      }
      line(box, "Placeholder score (not a result): " + value, "scorevalue");
      line(box, "Standard error: " + (sc.standard_error === null ? "not available" : String(sc.standard_error)) + " (placeholder)");
    }
    var audit = make("details", null, "audit-details");
    var auditSum = make("summary", "Technical & audit details");
    auditSum.className = "audit-details-summary";
    audit.appendChild(auditSum);
    line(audit, r.labels.se_note);
    line(audit, r.labels.stop_status);
    line(audit, r.level_claim.label);
    line(audit, r.level_claim.message);
    if (r.certainty_note) { line(audit, r.certainty_note); }
    if (S.live && sc && sc.document && sc.document.block_lines) {
      sc.document.block_lines.forEach(function (t) { line(audit, t); });
    }
    difRenderAudit(audit, r);
    box.appendChild(audit);
    root.appendChild(box);

    var panelMap = buildPanelLookup(r.panel);
    if (r.iterations && r.iterations.length > 0) {
      var chartWrap = make("div", null, "trace-chart-wrap");
      renderTrajectory(chartWrap, r.iterations, !S.live || !!r.iterations[0].is_placeholder, repCi);
      root.appendChild(chartWrap);
    }

    var jpSec = make("div", null, "trace-section");
    renderJudgeProgress(jpSec, r.judge_progress || [], panelMap, r.iterations, repCi, true);
    root.appendChild(jpSec);

    var rd = make("div");
    var rFailed = r.reads.calls_failed !== undefined ? r.reads.calls_failed : (r.reads.failed || 0);
    var usableLine = r.reads.ok + " / " + r.reads.requested + " usable reads"
      + (r.reads.per_judge ? (" (" + r.reads.judges_planned + (r.reads.judges_planned === 1 ? " judge x " : " judges x ")
        + r.reads.per_judge + (r.reads.per_judge === 1 ? " read)" : " reads)")) : "")
      + (r.reads.clamped ? (" (capped at " + r.reads.cap + (r.reads.per_judge ? " per judge)" : ")")) : "")
      + (rFailed > 0 ? (" · " + rFailed + " failed/timed out (excluded from cap)") : "")
      + " · " + r.reads.calls_made + (r.reads.attempts_cap ? (" / " + r.reads.attempts_cap) : "") + " total attempts.";
    line(rd, usableLine, "reads-summary-line");
    line(rd, r.reads.note);
    if (r.stopping_rules) {
      var sr = r.stopping_rules;
      var srParts = [];
      srParts.push("Certainty: " + (sr.certainty ? (ciSpec(sr.certainty).level) : "off (fixed reads)"));
      if (sr.max_dollars !== null && sr.max_dollars !== undefined) { srParts.push("Cost limit: $" + sr.max_dollars); }
      if (sr.max_seconds !== null && sr.max_seconds !== undefined) { srParts.push("Time limit: " + sr.max_seconds + " s"); }
      line(rd, "Stopping rules: " + srParts.join(" · ") + ".");
    }
    if (r.adaptive_stop) {
      line(rd, "Stop reason: " + r.adaptive_stop.stop_reason + ". Decision status: " + r.adaptive_stop.decision_status + ".");
    }
    if (r.cost_note) { line(rd, r.cost_note); }
    if (!S.live && r.dollars_simulated) { line(rd, "Simulated dollar cost: " + String(r.dollars_counted) + "."); }
    line(rd, r.labels.one_judge);
    root.appendChild(rd);
    renderEvidence(root, r);

    var auditBox = root.querySelector("details.audit-details");
    if (auditBox) {
      [r.labels.trial, r.labels.l12_state, r.labels.plug_in, r.labels.picker].forEach(function (t) { line(auditBox, t); });
    }
  }

  byId("saveAsStandardBtn").addEventListener("click", function () {
    if (!S.report) { return; }
    var loc = extractReportLocation(S.report);
    if (loc.theta === null) {
      say("savedStandardMsg", "Cannot save as a target standard because this run has no numeric location.");
      return;
    }
    var name = (byId("standardName").value.trim()) || ("Task Standard #" + (S.savedStandards.length + 1));
    var entry = {
      id: "std-" + Date.now(),
      name: name,
      theta: loc.theta,
      se: loc.se,
      level: S.level || "L10",
      isPlaceholder: loc.isPlaceholder,
      timestamp: new Date().toISOString(),
      report: S.report
    };
    S.savedStandards.unshift(entry);
    say("savedStandardMsg", "Saved \"" + name + "\" (" + loc.theta.toFixed(3) + (loc.se !== null ? (" ± " + loc.se.toFixed(3)) : "") + ") as a target standard for this session.");
    byId("jumpToCompareBtn").hidden = false;
    renderSavedStandardsDropdown();
  });

  byId("jumpToCompareBtn").addEventListener("click", function () {
    S.cmpStep = 0;
    setMeasureMode("compare");
    if (S.savedStandards.length > 0) {
      applySavedStandard(S.savedStandards[0]);
    }
    focusView(stepHeading());
  });

  byId("saveReport").addEventListener("click", function () {
    if (!S.report) { return; }
    var exportObj = Object.assign(ratingsSourceFields(S.report.ratings_source), { standard_name: byId("standardName").value.trim() || null }, S.report);
    if (S.report.calibration_audit) { exportObj.calibration_audit = S.report.calibration_audit; }
    if (S.report.exports) { exportObj.exports = S.report.exports; }
    var blob = new Blob([JSON.stringify(exportObj, null, 2)], { type: "application/json" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "aim-deploy-report.json";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  });

  // The file holds the text as the app sent it: a number written again by the page could change the record's digest.
  function saveRunRecordFile(runId, msgId) {
    return call("GET", "/api/record?run=" + encodeURIComponent(runId)).then(function (res) {
      say(msgId, res.status === 200 ? "" : "The run record was not saved. " + message(res));
      if (res.status !== 200) { return; }
      var a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([res.text], { type: "application/json" }));
      a.download = "aim-deploy-run-record-" + runId.slice(0, 8) + ".json";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    });
  }

  byId("saveRunRecord").addEventListener("click", function () {
    if (S.report) { saveRunRecordFile(S.report.run_id, "runRecordMsg"); }
  });

  byId("saveEndedRunRecord").addEventListener("click", function () {
    saveRunRecordFile(S.endedRunId, "endedRunRecordMsg");
  });

  // One button for each run of the comparison, also for a run that failed or was stopped.
  function drawCompareRunRecords(boxId) {
    var box = empty(byId(boxId));
    var msg = make("p", "");
    msg.id = boxId + "Msg";
    var group = make("div", null, "button-group");
    S.cmpRuns.forEach(function (row) {
      var btn = make("button", "Save run record: " + row.label);
      btn.type = "button";
      btn.addEventListener("click", function () {
        saveRunRecordFile(row.run, msg.id).then(function () { sayChanged("runStatus", msg.textContent); });
      });
      group.appendChild(btn);
    });
    box.appendChild(group);
    box.appendChild(msg);
    box.hidden = !S.cmpRuns.length;
  }

  /* ------------------------------------------------------------------
     Mode B: Evaluate Performer (LLM, Robot, Human) Against a Target Standard (Sequential Runs)
     ------------------------------------------------------------------ */
  function applySavedStandard(std) {
    if (!std) { return; }
    byId("cmpTargetName").value = std.name;
    byId("cmpTargetTheta").value = std.theta.toFixed(4);
    S.cmpAppliedStandard = {
      name: std.name,
      theta: std.theta,
      se: typeof std.se === "number" && isFinite(std.se) ? std.se : null,
      ratings_source: std.report ? std.report.ratings_source : null
    };
    updateContextRail();
  }

  function standardSeUsed() {
    var raw = byId("cmpTargetTheta") ? byId("cmpTargetTheta").value.trim() : "";
    var typed = Number(raw);
    var applied = S.cmpAppliedStandard;
    if (applied && typeof applied.theta === "number" && isFinite(typed) &&
        Math.abs(typed - Number(applied.theta.toFixed(4))) < 1e-9 &&
        typeof applied.se === "number" && isFinite(applied.se) && applied.se >= 0) {
      return applied.se;
    }
    return 0;
  }

  // The source of the target location while it is still the applied saved standard. A typed number has none.
  function targetRatingsSource() {
    var applied = S.cmpAppliedStandard;
    if (!applied || typeof applied.theta !== "number") { return null; }
    var typed = Number(byId("cmpTargetTheta").value.trim());
    return Math.abs(typed - Number(applied.theta.toFixed(4))) < 1e-9 ? (applied.ratings_source || null) : null;
  }

  function renderSavedStandardsDropdown() {
    var wrap = byId("savedStandardSelectWrap");
    var sel = empty(byId("cmpSavedSelect"));
    if (!wrap || !sel) { return; }
    if (!S.savedStandards.length) {
      wrap.hidden = true;
      return;
    }
    wrap.hidden = false;
    S.savedStandards.forEach(function (std, idx) {
      var opt = make("option", std.name + " (" + std.theta.toFixed(3) + ")", "");
      opt.value = String(idx);
      sel.appendChild(opt);
    });
    if (!byId("cmpTargetName").value.trim() && !byId("cmpTargetTheta").value.trim()) {
      applySavedStandard(S.savedStandards[0]);
    }
  }

  byId("cmpSavedSelect").addEventListener("change", function () {
    var idx = parseInt(byId("cmpSavedSelect").value, 10);
    if (S.savedStandards[idx]) { applySavedStandard(S.savedStandards[idx]); }
  });
  byId("cmpTargetName").addEventListener("input", function () { refresh(); });
  byId("cmpTargetTheta").addEventListener("input", function () { refresh(); });

  function getValidCompareModels() {
    return S.cmpModels.map(function (m, i) {
      return {
        name: (m.name || "").trim() || ("Candidate " + (i + 1)),
        samples: (m.samples || []).map(function (t) { return (t || "").trim(); }).filter(function (t) { return t.length > 0; })
      };
    }).filter(function (m) { return m.samples.length > 0; });
  }

  function renderCompareModels() {
    redrawKeepingFocus(byId("cmpModelsList"), drawCompareModels);
  }

  function drawCompareModels() {
    var list = empty(byId("cmpModelsList"));
    if (!list) { return; }
    S.cmpModels.forEach(function (model, mIdx) {
      var block = make("div", null, "cmp-model-block");
      var head = make("div", null, "cmp-model-head");

      var nameWrap = make("div", null, "cmp-model-name-wrap");
      var nameId = "cmpModelName" + mIdx;
      var lbl = make("label", "Candidate LLM name");
      lbl.setAttribute("for", nameId);
      var inp = make("input");
      inp.id = nameId;
      inp.type = "text";
      inp.value = model.name;
      inp.placeholder = "e.g. Candidate LLM " + (mIdx + 1);
      inp.addEventListener("input", function () {
        S.cmpModels[mIdx].name = inp.value;
        refresh();
      });
      nameWrap.appendChild(lbl);
      nameWrap.appendChild(inp);
      head.appendChild(nameWrap);

      var actions = make("div", null, "button-group");
      var addSampleBtn = make("button", "+ Add output", "btn-quiet");
      addSampleBtn.type = "button";
      addSampleBtn.id = "cmpAddSample:" + mIdx;
      addSampleBtn.addEventListener("click", function () {
        S.cmpModels[mIdx].samples.push("");
        renderCompareModels();
        refresh();
      });
      actions.appendChild(addSampleBtn);

      if (S.cmpModels.length > 1) {
        var rmModelBtn = make("button", "Remove model", "btn-quiet");
        rmModelBtn.type = "button";
        rmModelBtn.addEventListener("click", function () {
          S.cmpModels.splice(mIdx, 1);
          renderCompareModels();
          byId("cmpAddModel").focus();
          refresh();
        });
        actions.appendChild(rmModelBtn);
      }
      head.appendChild(actions);
      block.appendChild(head);

      var samplesWrap = make("div", null, "cmp-samples-list");
      model.samples.forEach(function (sampleText, sIdx) {
        var item = make("div", null, "cmp-sample-item");
        var sHead = make("div", null, "cmp-sample-head");
        var sId = "cmpSample" + mIdx + "s" + sIdx;
        var sLbl = make("label", "Output sample " + (sIdx + 1));
        sLbl.setAttribute("for", sId);
        sHead.appendChild(sLbl);
        if (model.samples.length > 1) {
          var rmS = make("button", "Remove", "link-btn");
          rmS.type = "button";
          rmS.addEventListener("click", function () {
            S.cmpModels[mIdx].samples.splice(sIdx, 1);
            renderCompareModels();
            byId("cmpAddSample:" + mIdx).focus();
            refresh();
          });
          sHead.appendChild(rmS);
        }
        item.appendChild(sHead);

        var ta = make("textarea");
        ta.id = sId;
        ta.rows = 3;
        ta.value = sampleText;
        ta.placeholder = "Paste an output from " + (model.name || "this LLM") + "…";
        ta.addEventListener("input", function () {
          S.cmpModels[mIdx].samples[sIdx] = ta.value;
          refresh();
        });
        item.appendChild(ta);
        samplesWrap.appendChild(item);
      });
      block.appendChild(samplesWrap);
      list.appendChild(block);
    });
    if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
  }

  byId("cmpAddModel").addEventListener("click", function () {
    S.cmpModels.push({ name: "Candidate " + String.fromCharCode(65 + S.cmpModels.length), samples: [""] });
    renderCompareModels();
    refresh();
  });

  function syncCompareTargetToggle() {
    var on = !byId("cmpUseTarget") || byId("cmpUseTarget").checked;
    var fields = byId("cmpTargetFields");
    if (fields) { fields.hidden = !on; }
    refresh();
  }
  if (byId("cmpUseTarget")) {
    byId("cmpUseTarget").addEventListener("change", syncCompareTargetToggle);
  }

  byId("cmpLoadExample").addEventListener("click", function () {
    if (byId("cmpUseTarget")) {
      byId("cmpUseTarget").checked = true;
      var tf = byId("cmpTargetFields");
      if (tf) { tf.hidden = false; }
    }
    if (!byId("cmpTargetName").value.trim()) {
      byId("cmpTargetName").value = "Q3 Regulatory Memo Standard";
    }
    if (!byId("cmpTargetTheta").value.trim()) {
      byId("cmpTargetTheta").value = "4.65";
    }
    S.cmpModels = [
      {
        name: "Candidate A (Frontier Reasoning)",
        samples: [
          "Systematic regulatory synthesis: cross-references statutory capital thresholds with liquidity stress pathways, quantifies second-order counterparty contagion, and proposes verifiable remediation milestones.",
          "Integrates macro-prudential reserve rules with operational audit controls, explicitly reconciling trade-offs across quarterly disclosure windows and stress-test variance bounds."
        ]
      },
      {
        name: "Candidate B (Balanced Generalist)",
        samples: [
          "Summarizes the key quarterly regulatory requirements, lists main compliance risks, and recommends a staged review calendar with owner assignments.",
          "Outlines statutory filing obligations and notes potential liquidity constraints while suggesting follow-up legal verification."
        ]
      },
      {
        name: "Candidate C (Fast Lightweight)",
        samples: [
          "Lists the primary compliance checklist items and reminds the team to submit quarterly filings on time.",
          "Provides a brief bullet summary of the policy memo without analyzing cross-rule interactions."
        ]
      }
    ];
    renderCompareModels();
    say("cmpInputMsg", "Loaded 3 example candidate performers (2 outputs each) against a target standard.");
    refresh();
  });

  byId("cmpUploadBtn").addEventListener("click", function () {
    byId("cmpUploadFile").click();
  });

  byId("cmpUploadFile").addEventListener("change", function (ev) {
    var file = ev.target.files && ev.target.files[0];
    if (!file) { return; }
    var reader = new FileReader();
    reader.onload = function () {
      var raw = String(reader.result || "").trim();
      var grouped = {};
      try {
        var records = raw.startsWith("[") ? JSON.parse(raw) : raw.split(/\r?\n/).filter(Boolean).map(function (ln) { return JSON.parse(ln); });
        records.forEach(function (rec) {
          var mName = String(rec.model || rec.candidate || rec.name || "Uploaded LLM");
          var txt = String(rec.output || rec.text || rec.response || "").trim();
          if (!txt) { return; }
          if (!grouped[mName]) { grouped[mName] = []; }
          grouped[mName].push(txt);
        });
        var keys = Object.keys(grouped);
        if (keys.length > 0) {
          S.cmpModels = keys.map(function (k) { return { name: k, samples: grouped[k] }; });
          renderCompareModels();
          say("cmpInputMsg", "Loaded " + keys.length + " candidate LLM(s) from " + file.name + ".");
          refresh();
        } else {
          say("cmpInputMsg", "No records with model and text/output fields were found in " + file.name + ".");
        }
      } catch (err) {
        say("cmpInputMsg", "Could not parse " + file.name + " as JSON or JSONL.");
      }
    };
    reader.readAsText(file);
    ev.target.value = "";
  });

  byId("cmpCertCheck").addEventListener("change", function () {
    var sel = byId("cmpCertainty");
    if (!byId("cmpCertCheck").checked) { sel.value = ""; sel.disabled = true; }
    else { sel.disabled = false; if (!sel.value) { sel.value = "95%"; } }
    applyCmpReadsCap();
    drawCompareReview();
    updateContextRail();
  });
  byId("cmpCertainty").addEventListener("change", function () {
    byId("cmpCertCheck").checked = byId("cmpCertainty").value !== "";
    applyCmpReadsCap();
    drawCompareReview();
    updateContextRail();
  });
  byId("cmpReads").addEventListener("input", function () {
    var input = byId("cmpReads");
    if (String(input.value).trim() === "") {
      input.removeAttribute("data-reads-manual");
    } else {
      input.setAttribute("data-reads-manual", "1");
    }
    drawCompareReview();
  });
  byId("cmpReads").addEventListener("change", function () {
    if (String(byId("cmpReads").value).trim() === "") {
      applyCmpReadsCap();
    }
  });

  function cmpCallsText(totalSamples) {
    var entry = byId("cmpReads").value.trim();
    var reads = /^[0-9]+$/.test(entry) ? Math.max(1, Math.min(cmpPoolCap(), parseInt(entry, 10))) : cmpReadsDefault();
    if (!cmpCertaintyOff()) { return "For each sample: " + upToReadsText(reads); }
    return fixedCallsText(reads) + " for each sample" +
      (totalSamples > 1 ? ", " + (fixedJudgeCount() * reads * totalSamples) + " calls in all." : ".");
  }

  function drawCompareReview() {
    var dl = empty(byId("cmpReviewSummary"));
    if (!dl) { return; }
    var valid = getValidCompareModels();
    var totalSamples = valid.reduce(function (acc, m) { return acc + m.samples.length; }, 0);
    var useTarget = !byId("cmpUseTarget") || byId("cmpUseTarget").checked;
    var tName = byId("cmpTargetName").value.trim() || "Target standard";
    var tVal = byId("cmpTargetTheta").value.trim();
    var certVal = byId("cmpCertainty").value;
    var rows = [
      ["Scale", getScaleDisplay().fullName],
      ["Target standard", useTarget ? (tName + " (" + tVal + ")") : ("None (compare raw " + getScaleDisplay().shortName + " locations)")],
      ["Candidate performers", valid.map(function (m) { return m.name + " (" + m.samples.length + ")"; }).join(", ")],
      ["Total samples", String(totalSamples) + " sequential measurements"],
      ["Adaptive pool", S.picked.length ? ((disabledJudgeList().length ? "Active calibrated pool (" : "Full calibrated pool (") + S.picked.length + " staying judges, ranked by MCpk)") : "No active calibrated judges"],
      ["Stopping rule", (certVal ? (ciSpec(certVal).level + " " + getScaleDisplay().shortName + " certainty") : "Fixed reads") + " · " + cmpCallsText(totalSamples)],
      ["Limits for the whole comparison", limitsText("cmp")]
    ];
    say("cmpReadsTitle", certVal ? "Maximum reads per sample" : "Reads per judge for each sample");
    say("cmpReadsSrLabel", certVal ? "Maximum reads per sample" : "Reads per judge for each sample");
    say("cmpCallsLine", cmpCallsText(totalSamples));
    rows.forEach(function (pair) {
      dl.appendChild(make("dt", pair[0]));
      dl.appendChild(make("dd", pair[1]));
    });
  }

  function runSingleSamplePromise(text, certaintyVal, readsVal, limits) {
    return new Promise(function (resolve, reject) {
      function fail(words, stopsComparison) {
        var err = new Error(words);
        err.stopsComparison = !!stopsComparison;
        reject(err);
      }
      function broken(err) { fail(err && err.message ? err.message : "The sample could not be measured."); }
      var NO_ANSWER = "This page cannot reach the app. It may have stopped.";
      ensureMockSeverityDefault();
      var body = {
        level: S.level || "L10",
        text: text,
        reads: readsVal
      };
      if (S.packsApiAvailable && S.activePackId) { body.pack = S.activePackId; body.pack_from_page = true; }
      if (!S.live) {
        body.judges = S.picked.slice();
        body.judge = S.judge;
        body.severity = severityNumber();
      }
      if (disabledJudgeList().length) { body.disabled_judges = disabledJudgeList(); }
      if (byId("cmpSaveRawReplies").checked) { body.save_raw_replies = true; }

      if (certaintyVal) { body.certainty = certaintyVal; }
      body.has_target = false;
      var domain = cmpDomainForText(text);
      if (domain) {
        body.domain_mode = domain.domain_mode;
        body.domain = domain.domain;
      }
      Object.assign(body, limits);
      if (S.live) { body.confirmed_routes = reroutedJudges(); }

      call("POST", "/api/run", body).then(function (res) {
        if (res.status === 0) { fail(NO_ANSWER, true); return; }
        if (res.status !== 200) {
          fail(message(res), accountWideFailure(res.status, null));
          return;
        }
        var jobId = res.data.job;
        S.cmpActiveJob = jobId;
        var now = S.cmpProgressCtx || {};
        var label = now.modelName + ", sample " + now.sampleIndex;
        var before = S.cmpRuns.filter(function (row) { return row.sample === label; }).length;
        S.cmpRuns.push({ run: res.data.run_id, sample: label, label: label + (before ? ", run " + (before + 1) : "") });
        var stopTries = 0;
        // A short loss of the app is waited out, about 13 seconds. After that the comparison ends with what it has.
        function askStatus() {
          return askAgain("/api/status?job=" + encodeURIComponent(jobId), function (text) { say("cmpRunMsg", text); }, 0,
            function (n) { return n >= (S.cmpCanceled ? 1 : 6); });
        }
        function check() {
          if (S.cmpCanceled) {
            call("POST", "/api/cancel", { job: jobId }).then(function (stopped) {
              if (stopped.status === 0 && stopTries < 10) {  // the run goes on until the app hears this
                stopTries += 1;
                setTimeout(check, 1000);
                return;
              }
              // A sample that finished just before the stop is kept.
              return askStatus().then(function (last) {
                if (last.data && last.data.status === "done" && last.data.report) { resolve(last.data.report); return; }
                reject(new Error("Evaluation canceled."));
              });
            }).catch(broken);
            return;
          }
          askStatus().then(function (stRes) {
            if (stRes.status === 0) { fail(NO_ANSWER, true); return; }
            if (stRes.status !== 200 || !stRes.data) {
              // Nobody reads this run any more, so it must not go on calling judges.
              call("POST", "/api/cancel", { job: jobId });
              fail(message(stRes), accountWideFailure(stRes.status, null));
              return;
            }
            var d = stRes.data;
            var ctx = S.cmpProgressCtx || {};
            if (d.status === "running" || d.status === "queued") {
              updateCompareProgress(d, ctx.doneCount || 0, ctx.totalSamples || 1, ctx.modelName, ctx.sampleIndex, ctx.sampleCount);
              setTimeout(check, 120);
            } else if (d.report && (d.status === "done" || (d.status === "failed" && d.report.partial))) {
              resolve(d.report);
            } else {
              fail(d.error || "Sample run did not complete.", accountWideFailure(200, d));
            }
          }).catch(function (err) {
            call("POST", "/api/cancel", { job: jobId });
            broken(err);
          });
        }
        check();
      }).catch(broken);
    });
  }

  // The packs of the runs behind a comparison, each named once.
  function comparisonPacks(models) {
    var packs = {};
    models.forEach(function (m) {
      m.samples.forEach(function (s) { if (s.report) { packs[JSON.stringify(s.report.pack)] = s.report.pack; } });
    });
    return Object.keys(packs).map(function (key) { return packs[key]; });
  }

  // A refused key, a refused account or an empty account would fail every other sample too.
  function accountWideFailure(httpStatus, snap) {
    var calls = (snap && snap.iterations) || [];
    var last = calls.length ? calls[calls.length - 1] : null;
    return [401, 402, 403].indexOf(httpStatus) !== -1 ||
      !!(last && !last.ok && ["HTTP_401", "HTTP_402", "HTTP_403"].indexOf(last.error_code) !== -1);
  }

  // Why a finished run means that no further sample of the comparison can be measured, or null.
  function comparisonLimitStop(rep) {
    var stop = (rep && rep.adaptive_stop) || {};
    if (stop.stop_reason === "RUN_FAILED") {  // its usable reads gave a location; only an account-wide cause ends the rest
      return accountWideFailure(200, rep) ? stop.error || "The run failed before it finished." : null;
    }
    return {
      DOLLAR_LIMIT_REACHED: "The cost limit was reached.",
      ELAPSED_TIME_LIMIT_REACHED: "The time limit was reached.",
      COST_UNKNOWN: "The price of the next call is not in the local cost table.",
      PROVIDER_CREDIT_EXHAUSTED: "The provider account is out of credit."
    }[stop.stop_reason] || null;
  }

  function comparisonPartialNote(partial) {
    var early = partial.samples_stopped_early;
    return "Partial comparison. " + (partial.reason ? partial.reason + " " : "") + partial.samples_scored + " scored of " +
      partial.samples_requested + " requested." +
      (early ? " " + early + " of the scored samples stopped early, so the range is wider." : "") +
      (partial.not_measured.length
        ? " Not measured: " + partial.not_measured.map(function (n) { return n.model + ", sample " + n.sample; }).join("; ") + "."
        : "");
  }

  // Candidates with a location, best first. A candidate without one has no rank and is not in the list.
  function rankComparisonModels(models, useTarget) {
    return models.filter(function (m) { return m.scoredCount > 0; }).sort(function (a, b) {
      var share = useTarget ? b.northCount / b.scoredCount - a.northCount / a.scoredCount : 0;
      return share || b.meanTheta - a.meanTheta;
    });
  }

  // What every sample of one comparison must share: the mode, the pack, the judges and the topic setting.
  function comparisonSetup() {
    return JSON.stringify([S.live, S.activePackId || null, S.level, disabledJudgeList(),
      S.live ? null : [S.picked, S.judge, severityNumber()], difConfigCompare() ? difState.selection : null]);
  }

  function comparisonCi(certaintyVal) {
    return certaintyVal ? ciSpec(certaintyVal) : ciSpec("95%");
  }

  function comparisonWords(result, certaintyLabel) {
    if (result === "above") {
      return "Measured location is above the target standard at " + certaintyLabel + ".";
    }
    if (result === "below") {
      return "Measured location is below the target standard at " + certaintyLabel + ".";
    }
    return "Measured location is not separated from the target standard at " + certaintyLabel + ".";
  }

  function comparisonShortWords(sentence, certaintyLabel) {
    if (sentence.indexOf("not separated") !== -1) { return "Not separated at " + certaintyLabel; }
    if (sentence.indexOf("below the target standard") !== -1) { return "Below target at " + certaintyLabel; }
    if (sentence.indexOf("above the target standard") !== -1) { return "Above target at " + certaintyLabel; }
    return sentence;
  }

  function compareAgainstTarget(meanTheta, pooledSe, targetTheta, certaintyVal, standardSe) {
    var ci = comparisonCi(certaintyVal);
    var seCand = typeof pooledSe === "number" && isFinite(pooledSe) ? pooledSe : 0;
    var seStd = typeof standardSe === "number" && isFinite(standardSe) ? standardSe : 0;
    var diff = meanTheta - targetTheta;
    var seD = Math.sqrt(seCand * seCand + seStd * seStd);
    var half = ci.z * seD;
    var low = diff - half;
    var high = diff + half;
    var result = "not_separated";
    if (low > 0) { result = "above"; }
    else if (high < 0) { result = "below"; }
    return {
      comparison_difference: diff,
      comparison_se: seD,
      comparison_interval: [low, high],
      comparison_result: comparisonWords(result, ci.level),
      comparison_code: result,
      standard_se_used: seStd,
      certainty: ci.level
    };
  }

  function legacyVerdict(useTarget, meanTheta, pooledSe, targetTheta, northCount, scoredCount) {
    var verdict = useTarget ? "NOT DECIDED YET" : "MEASURED";
    if (useTarget && meanTheta !== null && pooledSe !== null) {
      if (meanTheta - pooledSe >= targetTheta && northCount === scoredCount) {
        verdict = "NORTH OF STANDARD";
      } else if (meanTheta + pooledSe < targetTheta) {
        verdict = "BELOW STANDARD";
      } else if (meanTheta >= targetTheta && northCount === scoredCount) {
        verdict = "NORTH OF STANDARD";
      }
    }
    return verdict;
  }

  byId("cmpRunBtn").addEventListener("click", function () {
    if (!S.keyOk) {
      toggleKeyDrawer(true);
      say("cmpRunMsg", S.live ? "Set a Venice API key above before running." : "Set a key (or click Use a made-up key) in the key panel above to run.");
      return;
    }
    if (S.picked.length === 0 || panelDisableWarning().blocking) {
      say("cmpRunMsg", panelDisableWarning().text || "No calibrated judges are active. Re-enable at least one judge before running.");
      return;
    }
    var valid = getValidCompareModels();
    var useTarget = !byId("cmpUseTarget") || byId("cmpUseTarget").checked;
    var rawT = byId("cmpTargetTheta").value.trim();
    var targetTheta = useTarget ? Number(rawT) : null;
    if (!valid.length || (useTarget && (rawT === "" || !isFinite(targetTheta)))) {
      say("cmpRunMsg", useTarget ? ("Add a numeric target " + getScaleDisplay().shortName + " location and at least one candidate sample.") : "Add at least one candidate LLM output sample.");
      return;
    }
    var targetName = useTarget ? (byId("cmpTargetName").value.trim() || "Target standard") : "";
    var certVal = byId("cmpCertainty").value;
    applyCmpReadsCap();
    var readsVal = byId("cmpReads").value.trim() || String(cmpReadsDefault());
    var limits = readLimits("cmp");
    if (!limits) { say("cmpRunMsg", "Correct the limits for the whole comparison first."); return; }
    if (!packReady("cmp", "cmpRunBtn", "cmpRunMsg")) { return; }
    ensureMockSeverityDefault();
    runComparison({
      valid: valid, useTarget: useTarget, targetTheta: targetTheta, targetName: targetName, certVal: certVal, readsVal: readsVal,
      stdSe: useTarget ? standardSeUsed() : 0,
      stdSource: useTarget ? targetRatingsSource() : null,
      setup: comparisonSetup(),
      runs: valid.map(function () { return []; })
    }, limits);
  });

  // Measures every sample of the plan that has no location yet. plan.runs keeps one record for each sample, so a
  // sample that was scored is never lost or paid for twice.
  function runComparison(plan, limits) {
    var valid = plan.valid, useTarget = plan.useTarget, targetTheta = plan.targetTheta, certVal = plan.certVal;
    var stdSe = plan.stdSe;
    // One budget for every sample: the app counts all of their calls against the same limits.
    S.cmpBudgetNo = (S.cmpBudgetNo || 0) + 1;
    limits = Object.assign({}, limits, { budget: "cmp-" + Date.now().toString(36) + "-" + S.cmpBudgetNo });
    var stopWords = null;
    S.activeCertainty = certVal || null;

    var requested = valid.reduce(function (acc, m) { return acc + m.samples.length; }, 0);
    var totalSamples = requested - plan.runs.reduce(function (acc, runs) {
      return acc + runs.filter(function (sr) { return !sr.not_measured; }).length;
    }, 0);
    S.cmpRunning = true;
    syncPackSwitch();
    S.cmpCanceled = false;
    S.cmpExpandedModel = null;
    S.cmpExpandedSample = 0;
    S.cmpStartedAt = Date.now();
    if (S.cmpElapsedTimer) { clearInterval(S.cmpElapsedTimer); }
    S.cmpElapsedTimer = setInterval(updateCompareElapsed, 1000);

    byId("cmpRunBtn").disabled = true;
    byId("cmpProgressBox").hidden = false;
    byId("cmpProgress").max = Math.max(1, totalSamples);
    byId("cmpProgress").value = 0;
    if (byId("cmpStopRunBtn")) {
      holdButton(byId("cmpStopRunBtn"), false);
      byId("cmpStopRunLabel").textContent = "Stop run";
      moveFocus(["cmpRunBtn"], "cmpStopRunBtn");
    }
    say("cmpRunMsg", "");
    S.cmpRuns = plan.records = plan.records || [];  // a second run of missing samples adds to the records of the first
    byId("cmpEndedRunRecords").hidden = true;
    startNews("Comparison started. " + totalSamples + (totalSamples === 1 ? " sample" : " samples") + " to measure.");
    updateCompareProgress(null, 0, totalSamples);

    var doneCount = 0;
    var modelSummaries = [];
    var chain = Promise.resolve();

    valid.forEach(function (model, mIdx) {
      var sampleRuns = plan.runs[mIdx];
      model.samples.forEach(function (sampleText, sIdx) {
        // A sample that was not measured has a reason and no location.
        function record(more) {
          sampleRuns[sIdx] = Object.assign({
            sampleIndex: sIdx + 1,
            textPreview: sampleText.slice(0, 120),
            theta: null,
            se: null,
            isPlaceholder: !S.live
          }, more);
        }
        chain = chain.then(function () {
          if (sampleRuns[sIdx] && !sampleRuns[sIdx].not_measured) { return; }
          if (S.cmpCanceled && !stopWords) { stopWords = "You stopped the comparison."; }
          if (stopWords) { record({ not_measured: "Not started. " + stopWords }); return; }
          clearCompareLiveTrace();
          S.cmpProgressCtx = {
            doneCount: doneCount,
            totalSamples: totalSamples,
            modelName: model.name,
            sampleIndex: sIdx + 1,
            sampleCount: model.samples.length
          };
          sayChanged("cmpProgressText", "Measuring " + model.name + ", sample " + (sIdx + 1) + " of " + model.samples.length);
          return runSingleSamplePromise(sampleText, certVal, plan.readsVal, limits).then(function (rep) {
            var loc = extractReportLocation(rep);
            var limitStop = comparisonLimitStop(rep);
            if (limitStop) { stopWords = limitStop; }
            if (typeof loc.theta === "number" && isFinite(loc.theta)) {
              record({ theta: loc.theta, se: loc.se, isPlaceholder: loc.isPlaceholder, report: rep });
              if (limitStop || (rep.adaptive_stop || {}).stop_reason === "RUN_FAILED") { sampleRuns[sIdx].stopped_early = true; }
            } else {
              record({ report: rep, not_measured: (limitStop ? limitStop + " " : "") + "No location was produced." });
            }
          }, function (err) {
            if (S.cmpCanceled) { record({ not_measured: "Stopped before it finished." }); return; }
            record({ not_measured: err.message });
            if (err.stopsComparison) { stopWords = err.message; }
          }).then(function () {
            doneCount += 1;
            byId("cmpProgress").value = doneCount;
          });
        });
      });
      chain = chain.then(function () {
        var scored = sampleRuns.filter(function (sr) { return typeof sr.theta === "number" && isFinite(sr.theta); });
        var meanTheta = scored.length
          ? scored.reduce(function (a, b) { return a + b.theta; }, 0) / scored.length
          : null;
        var pooledSe = scored.length
          ? Math.sqrt(scored.reduce(function (a, b) { var se = b.se || 0; return a + se * se; }, 0)) / scored.length
          : null;
        var minTheta = scored.length ? Math.min.apply(null, scored.map(function (s) { return s.theta; })) : null;
        var maxTheta = scored.length ? Math.max.apply(null, scored.map(function (s) { return s.theta; })) : null;
        var spread = (minTheta !== null && maxTheta !== null) ? (maxTheta - minTheta) : null;
        var northCount = useTarget ? scored.filter(function (s) { return s.theta >= targetTheta; }).length : 0;
        var verdict = legacyVerdict(useTarget, meanTheta, pooledSe, targetTheta, northCount, scored.length);
        var comparison = null;
        if (useTarget && meanTheta !== null) {
          comparison = compareAgainstTarget(meanTheta, pooledSe, targetTheta, certVal, stdSe);
        }
        var summary = {
          name: model.name,
          samples: sampleRuns.slice(),
          scoredCount: scored.length,
          northCount: northCount,
          meanTheta: meanTheta,
          pooledSe: pooledSe,
          minTheta: minTheta,
          maxTheta: maxTheta,
          spread: spread,
          verdict: verdict
        };
        if (comparison) {
          summary.comparison_difference = comparison.comparison_difference;
          summary.comparison_se = comparison.comparison_se;
          summary.comparison_interval = comparison.comparison_interval;
          summary.comparison_result = comparison.comparison_result;
          summary.standard_se_used = comparison.standard_se_used;
        }
        modelSummaries.push(summary);
      });
    });

    function stopCompareClock() {
      if (S.cmpElapsedTimer) { clearInterval(S.cmpElapsedTimer); S.cmpElapsedTimer = null; }
    }

    chain.then(function () {
      var missing = [];
      var early = 0;
      plan.runs.forEach(function (runs, mIdx) {
        runs.forEach(function (sr) {
          if (sr.not_measured) { missing.push({ model: valid[mIdx].name, sample: sr.sampleIndex, reason: sr.not_measured }); }
          if (sr.stopped_early) { early += 1; }
        });
      });
      if (missing.length === requested) {
        throw new Error(stopWords ? stopWords + " No sample was measured." : "No sample was measured. " +
          missing.map(function (n) { return n.model + ", sample " + n.sample + ": " + n.reason; }).join(" "));
      }
      modelSummaries = rankComparisonModels(modelSummaries, useTarget);
      S.cmpPlan = plan;
      S.cmpResults = {
        ratings_source: comparisonRatingsSource(modelSummaries, plan.stdSource),
        packs: comparisonPacks(modelSummaries),
        useTarget: useTarget,
        scale: getScaleDisplay().shortName,
        targetName: plan.targetName,
        targetTheta: targetTheta,
        isPlaceholder: !S.live,
        timestamp: new Date().toISOString(),
        certainty: certVal || null,
        standard_se_used: useTarget ? stdSe : null,
        models: modelSummaries
      };
      if (missing.length || early) {
        var partial = {
          reason: stopWords, samples_scored: requested - missing.length, samples_requested: requested,
          samples_stopped_early: early, not_measured: missing
        };
        S.cmpResults.partial = Object.assign({ statement: comparisonPartialNote(partial) }, partial);
      }
      S.cmpRunning = false;
      stopCompareClock();
      syncPackSwitch();
      resetCompareProgress();
      byId("cmpRunBtn").disabled = false;
      S.cmpStep = 2;
      drawCompareResults();
      drawCompareRunRecords("cmpRunRecords");
      refresh();
      if (S.measureMode === "compare") { focusView(stepHeading()); }
      comparisonNews(S.cmpResults);
    }).catch(function (err) {
      S.cmpRunning = false;
      stopCompareClock();
      syncPackSwitch();
      byId("cmpRunBtn").disabled = false;
      resetCompareProgress();
      moveFocus(["cmpStopRunBtn"], "cmpRunBtn");
      sayChanged("runStatus", "Comparison stopped. No result is reported.");
      say("cmpRunMsg", err && err.message ? err.message : "Evaluation stopped.");
      drawCompareRunRecords("cmpEndedRunRecords");
    });
  }

  function rerunMissingSamples() {
    var plan = S.cmpPlan;
    if (S.cmpRunning || !plan) { return; }
    var why = "";
    var limits = null;
    if (!S.keyOk) {
      toggleKeyDrawer(true);
      why = "Set a key in the key panel above first.";
    } else if (plan.setup !== comparisonSetup()) {
      why = "The mode, the pack, the judges or the topic setting changed after this comparison. Start a new comparison, so that every sample is measured in the same way.";
    } else {
      limits = readLimits("cmp");
      if (!limits) { why = "Correct the limits for the whole comparison under Stopping rules first."; }
    }
    if (why) { say("cmpRerunMsg", why); sayChanged("runStatus", why); return; }
    if (!packReady("cmpRerun", "cmpRerunBtn", "cmpRerunMsg")) { return; }
    go(1);
    runComparison(plan, limits);
    byId("cmpStopRunBtn").focus();
  }

  byId("cmpStopRunBtn").addEventListener("click", function () {
    var btn = byId("cmpStopRunBtn");
    if (btn && isHeld(btn)) { return; }
    S.cmpCanceled = true;
    if (btn) {
      holdButton(btn, true);
      byId("cmpStopRunLabel").textContent = "Stopping...";
    }
    if (S.cmpActiveJob) {
      call("POST", "/api/cancel", { job: S.cmpActiveJob });
    }
  });

  function renderComparisonPlot(container, results) {
    empty(container);
    var hasTarget = !!results.useTarget && typeof results.targetTheta === "number" && isFinite(results.targetTheta);
    var head = make("div", null, "trace-heading-row");
    var sCmp = results.scale || getScaleDisplay().shortName;
    head.appendChild(make("h3", hasTarget ? (sCmp + " Comparison Against Target Standard") : (sCmp + " Location Comparison"), "trace-heading"));
    head.appendChild(make("p", hasTarget
      ? (results.targetName + " = " + results.targetTheta.toFixed(3) + (results.isPlaceholder ? " (placeholder)" : " logits"))
      : ("No target standard · pure scale locations" + (results.isPlaceholder ? " (placeholder)" : "")), "trace-caption"));
    container.appendChild(head);

    var models = results.models || [];
    if (!models.length) { return; }

    var vals = hasTarget ? [results.targetTheta] : [];
    models.forEach(function (m) {
      if (m.meanTheta !== null) {
        var se = m.pooledSe || 0;
        vals.push(m.meanTheta - se, m.meanTheta + se);
      }
      m.samples.forEach(function (s) { if (s.theta !== null) { vals.push(s.theta); } });
    });
    var minX = Math.min.apply(null, vals) - 0.5;
    var maxX = Math.max.apply(null, vals) + 0.5;
    if (maxX - minX < 1.0) { minX -= 0.5; maxX += 0.5; }

    var W = 580;
    var rowH = 44;
    var padL = 170, padR = 24, padT = 28, padB = 28;
    var H = padT + models.length * rowH + padB;
    var plotW = W - padL - padR;

    function sx(v) { return padL + ((v - minX) / (maxX - minX)) * plotW; }

    var svg = makeSvg("svg", {
      "class": "compare-svg",
      "viewBox": "0 0 " + W + " " + H,
      "role": "img",
      "aria-label": hasTarget ? ("Comparison of " + models.length + " candidate performers against target standard " + results.targetTheta.toFixed(2)) : (sCmp + " location comparison of " + models.length + " candidate performers")
    });

    // Vertical grid ticks
    for (var t = 0; t <= 4; t++) {
      var v = minX + (t / 4) * (maxX - minX);
      var x = sx(v);
      svg.appendChild(makeSvg("line", { "class": "chart-grid", x1: x.toFixed(1), y1: padT, x2: x.toFixed(1), y2: H - padB }));
      var anchor = t === 0 ? "start" : (t === 4 ? "end" : "middle");
      var xl = makeSvg("text", { "class": "chart-axis-label", x: x.toFixed(1), y: H - 8, "text-anchor": anchor });
      xl.textContent = v.toFixed(2);
      svg.appendChild(xl);
    }

    // Horizontal axis
    svg.appendChild(makeSvg("line", { "class": "chart-axis", x1: padL, y1: H - padB, x2: W - padR, y2: H - padB }));

    // Vertical dashed Target Standard line (only when comparing against a target)
    if (hasTarget) {
      var tx = sx(results.targetTheta);
      svg.appendChild(makeSvg("line", { "class": "compare-target-line", x1: tx.toFixed(1), y1: padT - 6, x2: tx.toFixed(1), y2: H - padB }));
      var tLbl = makeSvg("text", { "class": "compare-target-label", x: tx.toFixed(1), y: 15, "text-anchor": "middle" });
      tLbl.textContent = "Target " + results.targetTheta.toFixed(2);
      svg.appendChild(tLbl);
    }

    // Candidate LLM rows
    models.forEach(function (m, idx) {
      var cy = padT + idx * rowH + rowH / 2;
      var shortName = m.name.length > 22 ? (m.name.slice(0, 21) + "…") : m.name;
      var rLbl = makeSvg("text", { "class": "compare-row-label", x: padL - 10, y: (cy + 4).toFixed(1), "text-anchor": "end" });
      rLbl.textContent = shortName;
      svg.appendChild(rLbl);

      if (m.meanTheta === null) { return; }
      var barCls = "compare-bar-mid";
      var dotCls = "compare-dot-mid";

      var lo = m.minTheta !== null ? Math.min(m.minTheta, m.meanTheta - (m.pooledSe || 0)) : (m.meanTheta - (m.pooledSe || 0));
      var hi = m.maxTheta !== null ? Math.max(m.maxTheta, m.meanTheta + (m.pooledSe || 0)) : (m.meanTheta + (m.pooledSe || 0));
      var x1 = sx(lo), x2 = sx(hi);
      svg.appendChild(makeSvg("rect", {
        "class": barCls,
        x: x1.toFixed(1),
        y: (cy - 7).toFixed(1),
        width: Math.max(6, x2 - x1).toFixed(1),
        height: 14,
        rx: 4
      }));

      m.samples.forEach(function (s) {
        if (s.theta === null) { return; }
        svg.appendChild(makeSvg("circle", { "class": "compare-sample-tick", cx: sx(s.theta).toFixed(1), cy: cy.toFixed(1), r: 2.5 }));
      });

      svg.appendChild(makeSvg("circle", { "class": dotCls, cx: sx(m.meanTheta).toFixed(1), cy: cy.toFixed(1), r: 5.5 }));
    });

    container.appendChild(svg);
  }

  function displayStage(stageObj) {
    return formatStagePrimary(stageObj);
  }

  function candidateStageInfo(model, res, ci) {
    var placeholder = !!(res.isPlaceholder || (model.samples[0] && model.samples[0].isPlaceholder));
    var liveStage = !placeholder && S.live && activeStageScale();
    var stageObj = null;
    var stageCiObj = null;
    if (liveStage && model.samples.length === 1 && model.samples[0].report) {
      var rep = model.samples[0].report;
      stageObj = rep.stage || (rep.score && rep.score.stage) || stageForLogitClient(model.meanTheta);
      stageCiObj = rep.stage_ci || (rep.score && rep.score.stage_ci) || null;
    } else if (liveStage && typeof model.meanTheta === "number") {
      stageObj = stageForLogitClient(model.meanTheta);
      if (typeof model.pooledSe === "number") {
        stageCiObj = stageCiForRangeClient(model.meanTheta - ci.z * model.pooledSe, model.meanTheta + ci.z * model.pooledSe);
      }
    }
    if (!stageCiObj && liveStage && typeof model.meanTheta === "number" && typeof model.pooledSe === "number") {
      stageCiObj = stageCiForRangeClient(model.meanTheta - ci.z * model.pooledSe, model.meanTheta + ci.z * model.pooledSe);
    }
    return { stageObj: stageObj, stageCiObj: stageCiObj, placeholder: placeholder, liveStage: !!liveStage };
  }

  function descriptiveStatement(measuredStage, targetStage, measuredTheta, targetTheta) {
    var parts = [];
    if (measuredStage && targetStage) {
      var delta = measuredStage.level - targetStage.level;
      if (delta === 0) {
        parts.push("Measured level is at the same stage as the target standard.");
      } else {
        var n = Math.abs(delta);
        parts.push("Measured level is " + n + " stage" + (n === 1 ? "" : "s") + " " + (delta < 0 ? "below" : "above") + " the target standard.");
      }
    }
    if (typeof measuredTheta === "number" && typeof targetTheta === "number") {
      var gap = Math.abs(measuredTheta - targetTheta);
      if (gap < 0.0005) {
        parts.push("Measured location matches the target standard.");
      } else {
        parts.push("Measured location is " + gap.toFixed(3) + " logits " + (measuredTheta < targetTheta ? "below" : "above") + " the target standard.");
      }
    }
    parts.push("Stage names are display only.");
    return parts.join(" ");
  }

  function appendLevelCell(parent, kicker, role, primary, logits, ciStage, measured) {
    var cell = make("div", null, "level-cell" + (measured ? " level-cell--measured" : ""));
    var kick = make("p", null, "level-kicker");
    kick.appendChild(document.createTextNode(kicker + " "));
    kick.appendChild(make("span", "Display only", "stage-display-pill"));
    cell.appendChild(kick);
    cell.appendChild(make("p", role, "level-role"));
    cell.appendChild(make("p", primary, "level-primary"));
    cell.appendChild(make("p", logits, "level-logits"));
    if (ciStage) { cell.appendChild(make("p", ciStage, "level-ci-stage")); }
    parent.appendChild(cell);
  }

  function sampleTabWords(smp) {
    return "Sample " + smp.sampleIndex + (smp.not_measured ? " (not measured)" : " (θ " + fmtNum(smp.theta, 2) + ")");
  }

  function scoredCell(m, hasTarget) {
    var missing = m.samples.filter(function (s) { return s.not_measured; }).length;
    return (hasTarget ? (m.northCount + " / " + m.scoredCount) : String(m.scoredCount)) +
      (missing ? " (" + missing + " not measured)" : "");
  }

  // Says what is missing and why, and offers to measure only that.
  function renderPartialComparison(root, partial) {
    var box = make("div", null, "notice-inline");
    box.appendChild(make("p", partial.statement));
    root.appendChild(box);
    var n = partial.not_measured.length;
    if (!n) { return; }
    var list = make("ul");
    partial.not_measured.forEach(function (row) {
      list.appendChild(make("li", row.model + ", sample " + row.sample + ": Not measured. " + row.reason));
    });
    box.appendChild(list);
    box.appendChild(make("p", "Means, ranges and ranks use the scored samples only. Measuring the missing samples keeps the scored ones and makes new judge calls. The limits for the whole comparison start again."));
    var again = make("button", n === 1 ? "Measure the missing sample" : "Measure the " + n + " missing samples");
    again.type = "button";
    again.id = "cmpRerunBtn";
    again.addEventListener("click", rerunMissingSamples);
    box.appendChild(again);
    var msg = make("p");
    msg.id = "cmpRerunMsg";
    box.appendChild(msg);
    var routes = make("div");  // packReady asks here about judges that the pack sends to another model
    routes.id = "cmpRerunRoutes";
    routes.setAttribute("role", "group");
    routes.setAttribute("aria-labelledby", "cmpRerunRoutesText");
    routes.hidden = true;
    box.appendChild(routes);
  }

  function drawCompareResults() {
    var root = empty(byId("cmpResultsRoot"));
    var res = S.cmpResults;
    if (!root || !res) { return; }

    var hasTarget = !!res.useTarget && typeof res.targetTheta === "number" && isFinite(res.targetTheta);
    var sName = res.scale || getScaleDisplay().shortName;
    var heading = byId("cmpH2");
    if (heading) {
      heading.textContent = hasTarget ? "Performer evaluation against target standard" : (sName + " Location Comparison");
    }
    var ci = comparisonCi(res.certainty);
    var models = res.models || [];
    var single = models.length === 1;
    var oneSample = single && models[0].samples && models[0].samples.length === 1;

    renderMockBanner(root, res.ratings_source);
    if (res.partial) { renderPartialComparison(root, res.partial); }
    if (res.isPlaceholder) {
      var warn = make("div", null, "notice-inline");
      warn.textContent = "PLACEHOLDER COMPARISON: Mock mode uses canned replies and plain means. Connect a live key to run calibrated Rasch LLM evaluations.";
      root.appendChild(warn);
    }
    var fresh = make("div", null, "pack-freshness");
    renderPackFreshness(fresh, currentCalibrationAudit());
    root.appendChild(fresh);

    var head = make("div", null, "performer-head");
    if (single) {
      head.appendChild(make("p", "Candidate performer", "performer-kicker"));
      head.appendChild(make("h2", models[0].name, "performer-name"));
    } else {
      head.appendChild(make("p", "Candidate performers", "performer-kicker"));
      head.appendChild(make("h2", models.length + " candidates", "performer-name"));
    }
    root.appendChild(head);

    var targetStage = hasTarget && !res.isPlaceholder && S.live ? stageForLogitClient(res.targetTheta) : null;
    if (hasTarget) {
      var levels = make("div", null, "level-compare" + (single ? "" : " level-compare--target-only"));
      var targetPrimary = targetStage ? displayStage(targetStage) : (res.targetTheta.toFixed(3) + (res.isPlaceholder ? " (placeholder)" : " logits"));
      var targetLogits = res.targetTheta.toFixed(3) + (res.isPlaceholder ? " (placeholder)" : " logits");
      appendLevelCell(levels, "Level the performer should be at", "Target standard", targetPrimary, targetLogits, null, false);
      if (single) {
        var info = candidateStageInfo(models[0], res, ci);
        var measuredPrimary = info.stageObj ? displayStage(info.stageObj) : (fmtNum(models[0].meanTheta, 3) + (info.placeholder ? " (placeholder)" : " logits"));
        var measuredLogits = fmtNum(models[0].meanTheta, 3) + (info.placeholder ? " (placeholder)" : " logits");
        if (typeof models[0].pooledSe === "number") {
          measuredLogits += " · " + ci.level + " CI " + ciText(models[0].meanTheta, models[0].pooledSe, ci) + " · SE " + models[0].pooledSe.toFixed(3);
        }
        if (models[0].samples.length > 1 && models[0].spread !== null) {
          measuredLogits += " · spread " + models[0].spread.toFixed(3);
        }
        var ciStage = info.stageCiObj ? (ci.level + " CI spans " + formatStageCiPrimary(info.stageCiObj)) : null;
        appendLevelCell(levels, "Level the performer is at", "Measured level", measuredPrimary, measuredLogits, ciStage, true);
      }
      root.appendChild(levels);
    }

    if (hasTarget && single && !res.isPlaceholder && S.live && targetStage) {
      var measuredInfo = candidateStageInfo(models[0], res, ci);
      root.appendChild(make("p", descriptiveStatement(measuredInfo.stageObj, targetStage, models[0].meanTheta, res.targetTheta), "level-statement"));
      if (models[0].comparison_result) {
        root.appendChild(make("p", models[0].comparison_result, "level-statement"));
      }
      if (models[0].standard_se_used === 0) {
        root.appendChild(make("p", "The standard is treated as a fixed point.", "help-copy"));
      }
    } else if (hasTarget && !single) {
      root.appendChild(make("p", "Each row below shows one candidate's measured level and logits against the shared target standard. Stage names are display only.", "level-statement"));
    }

    var rows = models.map(function (model) {
      var info = candidateStageInfo(model, res, ci);
      var sub = (info.stageObj ? (displayStage(info.stageObj) + ", ") : "") + fmtNum(model.meanTheta, 3) + (info.placeholder ? " (placeholder)" : " logits");
      return {
        theta: model.meanTheta,
        se: model.pooledSe,
        stageObj: info.stageObj,
        stageCiObj: info.stageCiObj,
        name: model.name,
        sub: sub,
        comparison: models.length > 1 && hasTarget ? (model.comparison_result || null) : null,
        comparisonShort: models.length > 1 && hasTarget && model.comparison_result
          ? comparisonShortWords(model.comparison_result, ci.level)
          : null
      };
    });
    var rulerWrap = make("div", null, "ruler-wrap plumb-surface");
    var firstInfo = models[0] ? candidateStageInfo(models[0], res, ci) : { stageObj: null, stageCiObj: null };
    var targetOpt = hasTarget ? {
      theta: res.targetTheta,
      label: "Target standard: " + (targetStage ? (displayStage(targetStage) + ", ") : "") + res.targetTheta.toFixed(2) + " logits"
    } : null;
    renderMhcRuler(
      rulerWrap,
      models[0] ? models[0].meanTheta : null,
      models[0] ? models[0].pooledSe : null,
      !!res.isPlaceholder,
      models[0] ? models[0].name : "Sample",
      ci,
      firstInfo.stageObj,
      firstInfo.stageCiObj,
      {
        rows: rows,
        target: targetOpt,
        heading: models.length > 1 ? (sName + " Location Continuum, all candidates") : (sName + " Location Continuum"),
        captionStage: hasTarget && single && firstInfo.stageObj
          ? ("Measured: " + displayStage(firstInfo.stageObj) + ". Target standard: " + (targetStage ? displayStage(targetStage) : res.targetTheta.toFixed(3)) + " (display only)")
          : (models.length > 1 ? "One row per candidate, each against the shared target standard (display only)" : null),
        captionSecondary: models.length > 1
          ? (hasTarget ? ("Shared target standard " + res.targetTheta.toFixed(3) + " logits") : "One row per candidate")
          : (models[0] && typeof models[0].meanTheta === "number"
            ? ("Measured " + models[0].meanTheta.toFixed(3) + (typeof models[0].pooledSe === "number" ? (" · " + ci.level + " CI " + ciText(models[0].meanTheta, models[0].pooledSe, ci) + " · SE " + models[0].pooledSe.toFixed(3)) : "") + (hasTarget ? (" · Target standard " + res.targetTheta.toFixed(3) + " logits") : ""))
            : null),
        rowLabels: models.length > 1
      }
    );
    root.appendChild(rulerWrap);

    if (oneSample && models[0].samples[0] && models[0].samples[0].report) {
      renderStopStrip(root, models[0].samples[0].report, null);
    }

    var details = make("details", null, "audit-details cmp-legacy-details");
    if (S.cmpExpandedModel !== null) { details.open = true; }
    details.appendChild(make("summary", "Comparison plot and ranked table", "audit-details-summary"));
    var plotWrap = make("div", null, "trace-chart-wrap");
    renderComparisonPlot(plotWrap, res);
    details.appendChild(plotWrap);

    var tableSec = make("div", null, "trace-section");
    var tHeadRow = make("div", null, "trace-heading-row");
    tHeadRow.appendChild(make("h3", hasTarget ? "Ranked candidates" : "Ranked Candidate Locations", "trace-heading"));
    tHeadRow.appendChild(make("p", hasTarget
      ? ("Sorted by samples at or above " + res.targetName + " (" + res.targetTheta.toFixed(2) + ")")
      : ("Sorted by mean " + sName + " location (no target standard)"), "trace-caption"));
    tableSec.appendChild(tHeadRow);

    var wrap = make("div", null, "table-wrap");
    var tbl = make("table");
    var thead = make("thead");
    var htr = make("tr");
    var cols = hasTarget
      ? ["Rank", "Candidate LLM", "Samples at or above target", "Mean ± SE", "Spread", "Comparison", "Trace"]
      : ["Rank", "Candidate LLM", "Samples", "Mean ± SE", "Spread", "Trace"];
    cols.forEach(function (col, idx) {
      var th = make("th", col, (idx === 0 || idx === 2 || idx === 3 || idx === 4) ? "num-col" : "");
      th.scope = "col";
      htr.appendChild(th);
    });
    thead.appendChild(htr);
    tbl.appendChild(thead);

    var tbody = make("tbody");
    models.forEach(function (m, idx) {
      var tr = make("tr");
      tr.appendChild(make("td", "#" + (idx + 1), "num-col"));
      tr.appendChild(make("td", m.name));
      tr.appendChild(make("td", scoredCell(m, hasTarget), "num-col"));
      tr.appendChild(make("td", fmtNum(m.meanTheta, 3) + " ± " + fmtNum(m.pooledSe, 3), "num-col"));
      tr.appendChild(make("td", m.spread !== null ? m.spread.toFixed(3) : "—", "num-col"));
      if (hasTarget) {
        tr.appendChild(make("td", m.comparison_result || "—"));
      }
      var tdT = make("td");
      var isOpen = S.cmpExpandedModel === idx;
      var tBtn = make("button", isOpen ? "Hide trace" : "View trace", "btn-quiet");
      tBtn.type = "button";
      tBtn.addEventListener("click", function () {
        S.cmpExpandedModel = isOpen ? null : idx;
        S.cmpExpandedSample = 0;
        drawCompareResults();
      });
      tdT.appendChild(tBtn);
      tr.appendChild(tdT);
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    wrap.appendChild(tbl);
    tableSec.appendChild(wrap);
    details.appendChild(tableSec);

    if (S.cmpExpandedModel !== null && models[S.cmpExpandedModel]) {
      var expModel = models[S.cmpExpandedModel];
      var drawer = make("div", null, "cmp-trace-drawer");
      var dHead = make("div", null, "trace-heading-row");
      dHead.appendChild(make("h3", "Adaptive Trace — " + expModel.name, "trace-heading"));
      drawer.appendChild(dHead);

      if (expModel.samples.length > 1) {
        var sTabs = make("div", null, "cmp-sample-tabs");
        expModel.samples.forEach(function (smp, sIdx) {
          var sb = make("button", sampleTabWords(smp), "cmp-sample-tab");
          sb.type = "button";
          sb.setAttribute("aria-pressed", String(S.cmpExpandedSample === sIdx));
          sb.addEventListener("click", function () {
            S.cmpExpandedSample = sIdx;
            drawCompareResults();
          });
          sTabs.appendChild(sb);
        });
        drawer.appendChild(sTabs);
      }

      var curSample = expModel.samples[S.cmpExpandedSample] || expModel.samples[0];
      if (curSample && curSample.not_measured) { drawer.appendChild(make("p", "Not measured. " + curSample.not_measured, "help-copy")); }
      if (curSample && curSample.report) {
        var rep = curSample.report;
        var pMap = buildPanelLookup(rep.panel);
        renderStopStrip(drawer, rep, null);
        var sampleCi = reportCi(rep);
        var chartW = make("div", null, "trace-chart-wrap");
        renderTrajectory(chartW, rep.iterations, res.isPlaceholder, sampleCi);
        drawer.appendChild(chartW);

        var jpW = make("div", null, "trace-section");
        renderJudgeProgress(jpW, rep.judge_progress, pMap, rep.iterations, sampleCi, true, rep.pool_total);
        drawer.appendChild(jpW);
        renderEvidence(drawer, rep);
        var freshW = make("div", null, "pack-freshness");
        renderPackFreshness(freshW, rep.calibration_audit || currentCalibrationAudit());
        drawer.appendChild(freshW);
      }
      details.appendChild(drawer);
    }
    root.appendChild(details);
  }

  byId("cmpExportBtn").addEventListener("click", function () {
    if (!S.cmpResults) { return; }
    var exportCmp = Object.assign(ratingsSourceFields(S.cmpResults.ratings_source), S.cmpResults, {
      calibration_audit: currentCalibrationAudit(),
      unsigned_stamp: (currentCalibrationAudit() && currentCalibrationAudit().unsigned_stamp) || null
    });
    var blob = new Blob([JSON.stringify(exportCmp, null, 2)], { type: "application/json" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "aim-deploy-llm-comparison.json";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
  });

  byId("cmpNewRunBtn").addEventListener("click", function () { go(0); });

  /* ------------------------------------------------------------------
     3-Step Navigation & Readiness (Mode A & Mode B)
     ------------------------------------------------------------------ */
  function compareInputsReady() {
    var useTarget = !byId("cmpUseTarget") || byId("cmpUseTarget").checked;
    if (!useTarget) { return getValidCompareModels().length > 0; }
    var tVal = byId("cmpTargetTheta").value.trim();
    return tVal !== "" && isFinite(Number(tVal)) && getValidCompareModels().length > 0;
  }

  function sampleReady() {
    if (isPortfolioMode()) { return collectPortfolioTexts().length >= 2; }
    return byId("ratedText").value.trim().length > 0;
  }

  // The steps a user can go to now, counted from 0.
  function stepReachable(idx) {
    if (idx === 0) { return true; }
    if (S.measureMode === "compare") { return idx === 1 ? compareInputsReady() : !!S.cmpResults; }
    return idx === 1 ? sampleReady() : !!S.report;
  }

  function goToStep(idx) {
    if (stepReachable(idx)) { go(S.measureMode === "compare" ? idx : idx + 2); }
  }

  // A reachable step is a button. A step that cannot be opened yet is plain text.
  function drawStep(li, idx, label, activeIdx) {
    var btn = li.querySelector("button");
    if (!stepReachable(idx)) {
      li.textContent = label;
      btn = null;
    } else if (btn) {
      btn.textContent = label;
    } else {
      empty(li);
      btn = make("button", label);
      btn.type = "button";
      btn.addEventListener("click", function () { goToStep(idx); });
      li.appendChild(btn);
    }
    li.className = idx === activeIdx ? "on" : (idx < activeIdx ? "done" : "");
    li.removeAttribute("aria-current");
    if (btn) { btn.removeAttribute("aria-current"); }
    if (idx === activeIdx) { (btn || li).setAttribute("aria-current", "step"); }
  }

  function ready() {
    if (S.measureMode === "compare") { return S.cmpStep === 0 && compareInputsReady(); }
    if (S.screen === 0) { return S.keyOk; }
    if (S.screen === 1) { return S.live ? (!!S.level && S.picked.length > 0) : (!!S.level && S.picked.length > 0 && severityNumber() !== null); }
    return S.screen === 2 && sampleReady();
  }

  function notReadyWords() {
    if (S.measureMode === "compare" && S.cmpStep === 0) {
      var useTarget = !byId("cmpUseTarget") || byId("cmpUseTarget").checked;
      return useTarget
        ? ("Set a numeric target " + getScaleDisplay().shortName + " location and add at least one candidate LLM output to continue.")
        : "Add at least one candidate LLM output to continue.";
    }
    if (S.screen === 0) { return S.live ? S.cfg.labels.paste_key_live : "Set a key to continue. A made-up key works: this wizard is a mock."; }
    if (S.screen === 1) { return "Pick a level, a judge and a severity to continue."; }
    if (S.screen === 2) { return "Add a text to continue."; }
    return "";
  }

  function refresh() {
    var activeIdx = S.measureMode === "compare" ? S.cmpStep : (S.screen - 2);

    // Update Mode A screens
    Array.prototype.forEach.call(document.querySelectorAll("#standardFlow .screen"), function (s) {
      s.hidden = Number(s.getAttribute("data-screen")) !== S.screen;
    });
    // Update Mode B screens
    Array.prototype.forEach.call(document.querySelectorAll("#compareFlow .compare-screen"), function (s) {
      s.hidden = Number(s.getAttribute("data-cmp-step")) !== S.cmpStep;
    });

    // Update 3-step rail labels & states
    var labels = S.measureMode === "compare"
      ? ["Target & outputs", "Stopping rules", "Compare"]
      : ["Sample", "Stopping rules", "Measurement"];
    Array.prototype.forEach.call(document.querySelectorAll("#steps li"), function (li, idx) {
      drawStep(li, idx, labels[idx], activeIdx);
    });

    if (S.measureMode === "compare") {
      byId("back").disabled = S.cmpStep === 0 || S.cmpRunning;
      byId("next").hidden = S.cmpStep >= 1;
    } else {
      byId("back").disabled = S.screen <= 2;
      byId("next").hidden = S.screen >= 3;
    }
    byId("next").disabled = !ready();
    byId("nextWhy").textContent = byId("next").disabled && !byId("next").hidden ? notReadyWords() : "";
    updateContextRail();
    showTextCheck();
  }

  function go(n) {
    if (S.measureMode === "compare") {
      S.cmpStep = Math.max(0, Math.min(2, n));
      if (S.cmpStep === 1) { drawCompareReview(); }
      if (S.cmpStep === 2) { drawCompareResults(); }
      refresh();
      window.scrollTo(0, 0);
      focusView(stepHeading());
      return;
    }
    S.screen = Math.max(2, Math.min(4, n));
    if (S.screen === 3) { syncStoppingControls(); drawReview(); }
    if (S.screen === 4) { drawReport(); }
    refresh();
    window.scrollTo(0, 0);
    focusView(stepHeading());
  }

  byId("next").addEventListener("click", function () {
    if (S.measureMode === "compare") { go(S.cmpStep + 1); } else { go(S.screen + 1); }
  });
  byId("back").addEventListener("click", function () {
    if (S.measureMode === "compare") { go(S.cmpStep - 1); } else { go(S.screen - 1); }
  });


  /* ------------------------------------------------------------------
     Pack Sheet & Left-Rail Drag-and-Drop Event Bindings
     ------------------------------------------------------------------ */
  if (byId("addPackBtn")) {
    byId("addPackBtn").addEventListener("click", function () { openPackSheet(null); });
  }
  if (byId("packSheetClose")) {
    byId("packSheetClose").addEventListener("click", closePackSheet);
  }
  if (byId("packCancelBtn")) {
    byId("packCancelBtn").addEventListener("click", closePackSheet);
  }
  if (byId("packImportOverlay")) {
    byId("packImportOverlay").addEventListener("click", function (ev) {
      if (ev.target === byId("packImportOverlay")) { closePackSheet(); }
    });
  }
  if (byId("packPickBtn") && byId("packFileInput")) {
    byId("packPickBtn").addEventListener("click", function () { byId("packFileInput").click(); });
    byId("packFileInput").addEventListener("change", function (ev) {
      var f = ev.target.files && ev.target.files[0];
      if (f) { handlePackFileChosen(f); }
    });
  }
  if (byId("packChooseAnotherBtn")) {
    byId("packChooseAnotherBtn").addEventListener("click", function () {
      resetPackSheetToStepOne();
      if (byId("packPickBtn")) { byId("packPickBtn").focus(); }
    });
  }
  if (byId("packUnsignedOptIn") && byId("packInstallUnsignedBtn")) {
    byId("packUnsignedOptIn").addEventListener("change", function () {
      byId("packInstallUnsignedBtn").disabled = !byId("packUnsignedOptIn").checked;
    });
  }
  if (byId("packInstallSwitchBtn")) {
    byId("packInstallSwitchBtn").addEventListener("click", function () {
      runPackInstall({ allowUnsigned: false, switchAfter: true });
    });
  }
  if (byId("packInstallOnlyBtn")) {
    byId("packInstallOnlyBtn").addEventListener("click", function () {
      runPackInstall({ allowUnsigned: false, switchAfter: false });
    });
  }
  if (byId("packInstallUnsignedBtn")) {
    byId("packInstallUnsignedBtn").addEventListener("click", function () {
      if (!byId("packUnsignedOptIn") || !byId("packUnsignedOptIn").checked) { return; }
      runPackInstall({ allowUnsigned: true, switchAfter: false });
    });
  }

  function wireFileDropTarget(el, onDropFile, hintEl) {
    if (!el) { return; }
    var depth = 0;
    el.addEventListener("dragenter", function (ev) {
      ev.preventDefault();
      depth += 1;
      el.classList.add("is-dragover");
      if (hintEl) { hintEl.hidden = false; }
    });
    el.addEventListener("dragover", function (ev) {
      ev.preventDefault();
    });
    el.addEventListener("dragleave", function (ev) {
      ev.preventDefault();
      depth = Math.max(0, depth - 1);
      if (depth === 0) {
        el.classList.remove("is-dragover");
        if (hintEl) { hintEl.hidden = true; }
      }
    });
    el.addEventListener("drop", function (ev) {
      ev.preventDefault();
      depth = 0;
      el.classList.remove("is-dragover");
      if (hintEl) { hintEl.hidden = true; }
      var f = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
      if (f) { onDropFile(f); }
    });
  }

  wireFileDropTarget(byId("scalePanel"), function (file) { openPackSheet(file); }, byId("scaleDropHint"));
  wireFileDropTarget(byId("packDropZone"), function (file) { handlePackFileChosen(file); }, null);

  function copyText(text) {
    if (!text) { return; }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text);
      return;
    }
    var box = document.createElement("textarea");
    box.value = text;
    document.body.appendChild(box);
    box.select();
    try { document.execCommand("copy"); } catch (err) { /* ignore */ }
    document.body.removeChild(box);
  }

  function setScaleMode(mode) {
    S.scaleMode = mode === "active" ? "active" : "passive";
    var passiveBtn = byId("scaleMhcBtn");
    var activeBtn = byId("scaleActiveMhcBtn");
    var panel = byId("activePackPanel");
    if (passiveBtn) {
      passiveBtn.classList.toggle("is-active", S.scaleMode === "passive");
      passiveBtn.setAttribute("aria-checked", S.scaleMode === "passive" ? "true" : "false");
    }
    if (activeBtn) {
      activeBtn.classList.toggle("is-active", S.scaleMode === "active");
      activeBtn.setAttribute("aria-checked", S.scaleMode === "active" ? "true" : "false");
    }
    if (panel) { panel.hidden = S.scaleMode !== "active"; }
    applyReadsCap();
    if (typeof applyCmpReadsCap === "function") { applyCmpReadsCap(); }
    updateReadsNote();
  }

  function renderActiveTasks(pack) {
    var list = empty(byId("activeTaskList"));
    if (!list || !pack) { return; }
    (pack.tasks || []).forEach(function (task) {
      var card = make("div", null, "active-task-card");
      card.appendChild(make("h4", task.task_id + " · L" + task.target_level + " " + (task.level_name || "") + " · " + (task.title || "")));
      var prompt = make("pre", task.prompt_text || "");
      card.appendChild(prompt);
      var label = make("label", "Performer response");
      label.setAttribute("for", "activeResp-" + task.task_id);
      card.appendChild(label);
      var area = make("textarea");
      area.id = "activeResp-" + task.task_id;
      area.rows = 3;
      area.setAttribute("data-task-id", task.task_id);
      area.placeholder = "Paste the performer response for " + task.task_id;
      card.appendChild(area);
      list.appendChild(card);
    });
    var meta = byId("activePackMeta");
    if (meta) {
      meta.textContent = (pack.task_count || activePackTaskCount()) + " calibrated tasks · SHA256 " + (pack.sha256 || "") + " · Apache-2.0";
    }
    var scaleIdEl = byId("activePackScaleId");
    if (scaleIdEl && pack.scale_id) { scaleIdEl.textContent = pack.scale_id; }
    var elicitBtn = byId("activeElicitBtn");
    var elicitStatus = byId("activeElicitStatus");
    var elicit = pack.elicitation || {};
    if (elicitBtn) { elicitBtn.disabled = !elicit.enabled; }
    if (elicitStatus) {
      elicitStatus.textContent = elicit.enabled
        ? "Target elicitation is configured."
        : "Elicitation is off. Paste or import performer responses.";
    }
  }

  function collectActiveResponses() {
    var out = {};
    Array.prototype.forEach.call(document.querySelectorAll("#activeTaskList textarea[data-task-id]"), function (box) {
      var taskId = box.getAttribute("data-task-id");
      if (taskId && box.value && box.value.trim()) { out[taskId] = box.value; }
    });
    return out;
  }

  function fillActiveResponses(responses) {
    if (!responses) { return; }
    Object.keys(responses).forEach(function (taskId) {
      var box = byId("activeResp-" + taskId);
      if (box && typeof responses[taskId] === "string") { box.value = responses[taskId]; }
    });
  }

  function renderActiveScore(report) {
    var box = empty(byId("activeScoreResult"));
    if (!box || !report) { return; }
    renderMockBanner(box, report.ratings_source);
    box.appendChild(make("p", "Pooled location: " + fmtMaybe(report.theta_hat, 4)
      + " · SE " + fmtMaybe(report.se, 4)));
    box.appendChild(make("p", "80% CI " + (report.ci_80 ? (fmtMaybe(report.ci_80[0], 3) + " to " + fmtMaybe(report.ci_80[1], 3)) : "—")
      + " · 95% CI " + (report.ci_95 ? (fmtMaybe(report.ci_95[0], 3) + " to " + fmtMaybe(report.ci_95[1], 3)) : "—")
      + " · 99% CI " + (report.ci_99 ? (fmtMaybe(report.ci_99[0], 3) + " to " + fmtMaybe(report.ci_99[1], 3)) : "—")));
    var age = report.calibration_age || {};
    box.appendChild(make("p", "Ratings source: " + (report.ratings_source || "not available")
      + " · Calibration pack: " + (report.calibration_pack_id || "not available")
      + " · Calibration age (days): " + (typeof age.age_days === "number" ? age.age_days : "not available"), "help-copy"));
    ((report.live_run && report.live_run.lines) || []).forEach(function (text) { box.appendChild(make("p", text, "help-copy")); });
    renderBoundarySeR5(box, report);
    var cap = report.capability || {};
    box.appendChild(make("h3", "Process Capability (Taguchi Cpk)"));
    if (cap.available) {
      box.appendChild(make("p", "LSL (business goal lower limit on MHC): " + fmtMaybe(cap.lsl, 4)));
      box.appendChild(make("p", "Cpl: " + fmtMaybe(cap.cpl, 4)
        + (cap.cpl_ci_95 ? (" · 95% CI " + fmtMaybe(cap.cpl_ci_95[0], 3) + " to " + fmtMaybe(cap.cpl_ci_95[1], 3)) : "")));
      box.appendChild(make("p", "Cpl_adj: " + fmtMaybe(cap.cpl_measurement_adjusted, 4)
        + " · Taguchi Cpm: " + fmtMaybe(cap.cpm, 4)
        + " · lower-tail Taguchi loss: " + fmtMaybe(cap.taguchi_shortfall_loss, 4)));
      if (cap.note) { box.appendChild(make("p", cap.note, "help-copy")); }
      if (cap.boundary_se_r5) {
        box.appendChild(make("p", "Taguchi Cpk reporting uses the same locations. Combined boundary SE · Oct 25 frozen ruler: "
          + fmtMaybe(cap.boundary_se_r5.se_combined_oct25, 4)
          + " · Cal-2027.01 r5 matched-panel: " + fmtMaybe(cap.boundary_se_r5.se_combined_r5, 4), "help-copy"));
      }
    } else {
      box.appendChild(make("p", cap.reason || "Needs a business goal lower limit and at least 2 scored tasks.", "help-copy"));
    }
  }

  function loadActivePack() {
    return call("GET", "/api/active-pack").then(function (res) {
      if (res.status === 200 && res.data) {
        S.activePack = res.data;
        applyActivePackTaskCount();
        renderActiveTasks(res.data);
      }
    });
  }

  if (byId("scaleMhcBtn")) {
    byId("scaleMhcBtn").addEventListener("click", function () { setScaleMode("passive"); });
  }
  if (byId("scaleActiveMhcBtn")) {
    byId("scaleActiveMhcBtn").addEventListener("click", function () {
      setScaleMode("active");
      if (!S.activePack) { loadActivePack(); }
    });
  }
  if (byId("activeExportJsonBtn")) {
    byId("activeExportJsonBtn").addEventListener("click", function () {
      copyText(S.activePack && S.activePack.exports ? S.activePack.exports.json : "");
    });
  }
  if (byId("activeExportMdBtn")) {
    byId("activeExportMdBtn").addEventListener("click", function () {
      copyText(S.activePack && S.activePack.exports ? S.activePack.exports.markdown : "");
    });
  }
  if (byId("activeExportTextBtn")) {
    byId("activeExportTextBtn").addEventListener("click", function () {
      copyText(S.activePack && S.activePack.exports ? S.activePack.exports.text : "");
    });
  }
  if (byId("activeImportBtn")) {
    byId("activeImportBtn").addEventListener("click", function () {
      var raw = byId("activeImportJson") ? byId("activeImportJson").value : "";
      try {
        var parsed = JSON.parse(raw);
        var responses = parsed.responses && typeof parsed.responses === "object" ? parsed.responses : parsed;
        fillActiveResponses(responses);
        say("activeScoreStatus", "Imported responses keyed by task_id.");
      } catch (err) {
        say("activeScoreStatus", "The JSON import could not be read.");
      }
    });
  }
  if (byId("activeElicitBtn")) {
    byId("activeElicitBtn").addEventListener("click", function () {
      call("POST", "/api/active/elicit", { task_ids: [] }).then(function (res) {
        var data = res.data || {};
        if (data.responses) { fillActiveResponses(data.responses); }
        say("activeScoreStatus", data.reason || (data.ok ? "Elicited responses." : "Elicitation is off."));
      });
    });
  }
  function activeBusy(on) {
    byId("activeScoreBtn").disabled = on;
    byId("activeStopBtn").hidden = !on || !S.activeJob;
    syncPackSwitch();
    holdButton(byId("activeStopBtn"), false);
    if (on && S.activeJob) { moveFocus(["activeScoreBtn", "activeConfirmBtn"], "activeStopBtn"); }
    if (!on) { moveFocus(["activeStopBtn", "activeConfirmBtn"], "activeScoreBtn"); }
  }

  // The scoring that ended last, with or without a result, is the one whose run record can be saved.
  function offerActiveRecord(runId) {
    if (runId) { S.activeRunId = runId; }
    byId("activeSaveRecordBtn").hidden = !S.activeRunId;
    say("activeRecordMsg", "");
  }
  byId("activeSaveRecordBtn").addEventListener("click", function () {
    saveRunRecordFile(S.activeRunId, "activeRecordMsg");
  });

  // The active scoring request as the page stands now, or null when a limit cannot be used.
  function activeRequest() {
    var limits = readLimits("active");
    if (!limits) { return null; }
    var lslRaw = byId("activeLsl").value.trim();
    var body = Object.assign({
      level: S.level || "L10",
      responses: collectActiveResponses(),
      import_json: byId("activeImportJson").value
    }, limits);
    if (lslRaw) { body.lsl = Number(lslRaw); }
    if (byId("activeSaveRawReplies").checked) { body.save_raw_replies = true; }
    if (S.live) { body.confirmed_routes = reroutedJudges(); }
    return body;
  }

  // Everything a confirmed number of calls stands for: the mode, the pack in use and the request.
  function activeRequestKey(body) {
    return JSON.stringify([!!S.live, S.activePackId || null, body]);
  }

  function startActiveScore(countedAgain) {
    byId("activeConfirm").hidden = true;
    var body = activeRequest();
    if (!body) { say("activeScoreStatus", "Correct the limits for live scoring first."); return; }
    if (!packReady("active", "activeScoreBtn", "activeScoreStatus")) { return; }
    postActiveScore(body, null, countedAgain);
  }

  // A confirmation covers only the page it was given for. After any change the calls are counted and asked about again.
  function confirmActiveScore() {
    var confirmed = S.activeConfirmed;
    var body = activeRequest();
    S.activeConfirmed = null;
    if (confirmed && body && activeRequestKey(body) === confirmed.key) {
      postActiveScore(body, confirmed.calls);
    } else {
      startActiveScore(true);
    }
  }

  // The app answers a live request with the number of calls first. It makes them only when that number comes back.
  function postActiveScore(body, confirmedCalls, countedAgain) {
    var key = activeRequestKey(body);
    var sent = confirmedCalls ? Object.assign({}, body, { confirmed_calls: confirmedCalls }) : body;
    byId("activeConfirm").hidden = true;
    S.activeJob = null;
    activeBusy(true);
    say("activeScoreStatus", "");
    return call("POST", "/api/active/score", sent).then(function (res) {
      var data = res.data;
      if (res.status !== 200 || !data) {
        activeBusy(false);
        say("activeScoreStatus", "Active scoring did not start. " + message(res));
        if (res.status === 0) { loadRuns(); }
      } else if (data.confirm_calls) {
        activeBusy(false);
        S.activeConfirmed = { key: key, calls: data.confirm_calls };
        say("activeConfirmText", (countedAgain ? "The page changed after the calls were counted, so they were counted again. " : "") +
          data.calls_note + " A failed call can be sent once more. Your provider bills them." +
          (data.found ? " " + textCheckWords(data.found, data.tasks) : ""));
        byId("activeConfirm").hidden = false;
        focusView(byId("activeConfirmText"));
      } else if (data.job) {
        S.activeJob = data.job;
        activeBusy(true);
        pollActiveScore(data.job);
      } else {
        activeBusy(false);
        offerActiveRecord(data.run_id);
        S.activeScore = data;
        renderActiveScore(data);
        say("activeScoreStatus", "Scored active task responses. Indices stay continuous.");
      }
    });
  }

  // A failed status reply is not the end of the run: this asks again for as long as it takes and keeps Stop.
  function pollActiveScore(job) {
    askAgain("/api/status?job=" + encodeURIComponent(job), function (text) {
      say("activeScoreStatus", text && text + " If Stop scoring does not work, stop the app to end the run now.");
    }).then(function (res) {
      var d = res.data || {};
      if (res.status === 200 && (d.status === "queued" || d.status === "running")) {
        sayChanged("activeScoreStatus", d.calls_made + " of " + d.calls_planned + " calls made, " + d.reads_ok + " usable."
          + (d.journal && d.journal.problem ? " " + d.journal.problem : ""));
        setTimeout(function () { pollActiveScore(job); }, 300);
        return;
      }
      S.activeJob = null;
      activeBusy(false);
      offerActiveRecord(d.run_id);
      if (d.report) {
        S.activeScore = d.report;
        renderActiveScore(d.report);
        say("activeScoreStatus", d.report.live_run.note || "Scored active task responses. Indices stay continuous.");
      } else {
        say("activeScoreStatus", res.status !== 200 ? message(res) : (d.error || "Active scoring stopped before a usable read."));
        if (res.status === 404) { loadRuns(); }
      }
    });
  }

  byId("activeScoreBtn").addEventListener("click", function () { startActiveScore(); });
  byId("activeConfirmBtn").addEventListener("click", confirmActiveScore);
  byId("activeConfirmCancelBtn").addEventListener("click", function () {
    byId("activeConfirm").hidden = true;
    byId("activeScoreBtn").focus();
    say("activeScoreStatus", "No judge call was made.");
  });
  byId("activeStopBtn").addEventListener("click", function () {
    if (isHeld(byId("activeStopBtn"))) { return; }
    holdButton(byId("activeStopBtn"), true);
    call("POST", "/api/cancel", { job: S.activeJob }).then(function (res) {
      if (res.status === 0) { holdButton(byId("activeStopBtn"), false); }
    });
  });
  function copyActiveScore(kind) {
    var exports = S.activeScore && S.activeScore.exports ? S.activeScore.exports : {};
    copyText(exports[kind] || "");
  }
  if (byId("activeExportScoreJsonBtn")) {
    byId("activeExportScoreJsonBtn").addEventListener("click", function () { copyActiveScore("json"); });
  }
  if (byId("activeExportScoreHtmlBtn")) {
    byId("activeExportScoreHtmlBtn").addEventListener("click", function () { copyActiveScore("html"); });
  }
  if (byId("activeExportScoreMdBtn")) {
    byId("activeExportScoreMdBtn").addEventListener("click", function () { copyActiveScore("markdown"); });
  }
  if (byId("activeExportScoreTextBtn")) {
    byId("activeExportScoreTextBtn").addEventListener("click", function () { copyActiveScore("text"); });
  }
  setScaleMode("passive");
  loadActivePack();

  call("GET", "/api/config").then(function (res) {
    if (!res.data) { return; }
    S.cfg = res.data;
    S.keys = Array.isArray(S.cfg.keys) ? S.cfg.keys : [];
    applyActivePackTaskCount();
    var r5Note = byId("activeBoundarySeR5Note");
    var r5cfg = S.cfg && S.cfg.boundary_se_r5;
    if (r5Note && r5cfg && r5cfg.upper_tail_disclosure_12_13 && r5cfg.upper_tail_disclosure_12_13.note) {
      disclosureNode(r5Note, r5cfg.upper_tail_disclosure_12_13.note + " " + (r5cfg.unsigned_note || ""));
    }
    renderNewMhcPackNotes();
    fillText();
    syncStoppingControls();
    S.madeUp = !!S.cfg.made_up;
    showKey(S.cfg.key);
    renderProviderKeys();
    drawLevels();
    fetchJudges();
    updateSampleCounter();
    loadPacks(null);
    openFirstView();
    loadRuns();
  });
})();
