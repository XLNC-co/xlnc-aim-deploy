"""Server-side HTML for one result summary (schema aim_harbor.summary.v1, see aim_harbor/summary.py).

One renderer for the page and the tests. Rules it enforces (the summary schema invariants and word rules):
- pass@1 FIRST, then the level on the Model of Hierarchical Complexity (MHC) scale with its standard error, gates, judges,
  the release's trial label line, and a plain-words "Why both numbers" note. An answer-key run has no level; the Rasch
  measure (AIM Deploy inverted CAT; item locations from declared MHC levels) sits beside pass@1 instead.
- An error is rendered as an error (class "err", type and message), never as 0 or a blank number. A null number with no
  error and no status word reads "not reported", never 0.
- A gate AIM did not report reads NOT REPORTED, never PASS.
- source == "recorded_example" puts a RECORDED EXAMPLE label on the result and on every number block.
No scoring math here: the level comes in the summary (Track B computes it with the release's cut mapping). The cut values
drawn on the ruler and the cut standard errors in the note are read from the release (aim.deploy.cut_se.load_cut_se),
never typed in. The visual ruler is adapted from an earlier demo page ruler.
"""
from __future__ import annotations

import html
import math
from typing import Any, Optional

SCHEMA = "aim_harbor.summary.v1"
RECORDED_LABEL = "RECORDED EXAMPLE"
MHC_FULL = "Model of Hierarchical Complexity (MHC) scale"
MHC_SHORT = "the MHC scale"
EVIDENCE_SCOPE = ("Designed for behavioral residuals (texts) from people, AI systems, or robots; the shipped calibration "
                  "and validation evidence covers AI-generated texts only.")
DEFAULT_WHY_BOTH = (
    "The pass rate (pass@1) is the share of scored tasks the performer passed on the first try. It is easy to read, but it "
    "depends on which tasks were in the set: an easier set gives a higher rate. The level on the MHC scale places the work "
    "on one ruler, and it comes with a standard error, so results from different task sets can sit side by side. "
    + EVIDENCE_SCOPE + " An errored trial is left out of both numbers; it is never counted as 0."
)
GATE_WORDS = {"pass": "PASS", "fail": "FAIL", "not_reported": "NOT REPORTED"}
# A block scored by the open-source release scorer (aim_harbor.release_score.calibration_version) shows its SE with
# this label beside the headline (data/README.md: the plain SE is not SE_test).
RELEASE_CAL_PREFIX = "aim-deploy-r1:"
PLAIN_SE_LABEL = ("This is the release scorer's plain standard error, 1/sqrt(test information). It treats every read "
                  "as independent, so it is not the standard error the stopping test uses (SE_test).")
PERSON_STATUS_WORDS = {
    "estimated": "estimated",
    "extreme_high": "extreme: every item passed, so no finite measure",
    "extreme_low": "extreme: every item failed, so no finite measure",
    "error": "error",
}
# Answer-key runs: the Rasch measure comes from the release's own inverted CAT with item
# locations from each task's declared MHC level (aim_harbor/icat.py).
RASCH_TITLE = "Rasch measure (AIM Deploy inverted CAT; item locations from declared MHC levels)"
RASCH_PLAIN = ("Each item sits at its task's declared level on the MHC scale (0.8 logits per stage), set by the task "
               "author and not fitted from these answers, so the measure is only as good as those levels. An item with "
               "no declared level is left out. A performer who got every item right or every item wrong has no finite "
               "measure and is shown as above or below the range, never as a number.")
ITEM_STATUS_WORDS = {
    "used": "used",
    "NO_DECLARED_LEVEL": "no declared level: left out",
    "INVALID_DECLARED_LEVEL": "declared level is not a number: left out",
}


def esc(x: Any) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


def num(x: Any, digits: int = 2) -> Optional[str]:
    """A finite number as text with a true minus sign, or None (the caller decides what None reads as; never '0')."""
    if not _finite(x):
        return None
    v = float(x)
    s = f"{abs(v):.{digits}f}"
    return ("−" + s) if v < 0 and float(s) != 0 else s


def err_html(error: Any, what: str = "Error") -> str:
    if isinstance(error, dict):
        t, m = error.get("type") or "Error", error.get("message") or ""
    else:
        t, m = "Error", str(error)
    return (f'<div class="err" role="alert"><strong>{esc(what)}: error</strong> '
            f'<span class="err-type">{esc(t)}</span><span class="err-msg">{esc(m)}</span></div>')


def _missing(word: str = "not reported") -> str:
    return f'<span class="missing">{esc(word)}</span>'


def _err_cell() -> str:
    return '<span class="err-inline">error</span>'


def _rec_tag(recorded: bool) -> str:
    return f'<span class="rec-tag">{RECORDED_LABEL}</span>' if recorded else ""


def _level_word(level: Any) -> Optional[str]:
    if level is None or level == "":
        return None
    s = str(level).strip()
    return ("L" + s) if s.isdigit() else s


def _level_int(level: Any) -> Optional[int]:
    s = str(level or "").strip().upper().lstrip("L")
    return int(s) if s.isdigit() else None


def _release_cuts():
    """The release's cut table (lower cuts and cut standard errors), or None if the release cannot be loaded."""
    try:
        from aim.deploy import cut_se as CSE  # the release package in this repository; read only
        return CSE.load_cut_se()
    except Exception:  # the ruler and the cut note are optional extras; the result still renders
        return None


def _trial_label(aim: dict) -> str:
    lab = aim.get("trial_label")
    if lab:
        return str(lab)
    try:
        from aim.deploy.severity import RESULT_LABEL  # the release's own line (severity.RESULT_LABEL)
        return RESULT_LABEL
    except Exception:
        return (
            "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional "
            "scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."
        )


# ------------------------------------------------------------------------------------------------ pass@1 block
def pass_block(s: dict, recorded: bool) -> str:
    p = s.get("pass_at_1")
    head = f'<h3 class="block-h">Pass rate (pass@1) {_rec_tag(recorded)}</h3>'
    if not isinstance(p, dict):
        return f'<section class="block" aria-label="Pass rate">{head}{err_html({"type": "SchemaError", "message": "pass_at_1 is missing from the result"}, "Pass rate")}</section>'
    n_total, n_valid, n_err = p.get("n_total") or 0, p.get("n_valid") or 0, p.get("n_errored") or 0
    v = p.get("value")
    if n_total == 0:
        body = ('<p class="big na">Not applicable</p><p class="muted">This result has no Harbor trials, so there is no pass '
                'rate. The level below is the result.</p>')
    elif n_valid == 0 or not _finite(v):
        body = (f'<p class="big">{_err_cell()}</p><p class="muted">No trial could be scored: {n_err} of {n_total} '
                f'errored. Errored trials are left out; they are never counted as 0.</p>')
    else:
        pct = f"{100.0 * float(v):.0f}%"
        passed = round(float(v) * n_valid)
        extra = (f" {n_err} errored trial{'s' if n_err != 1 else ''} left out (never counted as 0)." if n_err else "")
        body = (f'<p class="big" data-field="pass_at_1">{esc(pct)}</p><p class="muted">{passed} of {n_valid} scored '
                f'trial{"s" if n_valid != 1 else ""} passed.{esc(extra)}</p>')
    return f'<section class="block" aria-label="Pass rate">{head}{body}</section>'


# ------------------------------------------------------------------------------------------------ level block
def ruler_svg(measure: float, se: Optional[float], cuts) -> str:
    """Adapted from an earlier demo page ruler: bands between the release's lower cuts, dot = measure, bar = +/- 1 SE."""
    orders = sorted(getattr(cuts, "lower_cuts", {}) or {})
    if not orders:
        return ""
    lows = [float(cuts.lower_cuts[k]) for k in orders]
    x0, x1 = min(lows[0], measure - (se or 0)) - 0.6, max(lows[-1], measure + (se or 0)) + 0.6
    w, h, L, R, top, bh = 560, 140, 16, 544, 28, 46

    def sx(v: float) -> float:
        return L + (v - x0) / (x1 - x0) * (R - L)

    edges = [x0] + lows + [x1]
    names = [f"below L{orders[0]}"] + [f"L{k}" for k in orders]
    parts = [f'<svg class="ruler" viewBox="0 0 {w} {h}" role="img" aria-label="Ruler on the MHC scale: the dot is the '
             f'measure, the bar is one standard error each side">']
    for i, nm in enumerate(names):
        a, b = sx(edges[i]), sx(edges[i + 1])
        # XLNC Platinum tokens (brand.TOKENS): bg / surface-2 bands, border lines, ink text, muted captions.
        fill = "#F7F8FA" if i % 2 == 0 else "#F0F3F7"
        parts.append(f'<rect x="{a:.1f}" y="{top}" width="{max(b - a, 0):.1f}" height="{bh}" fill="{fill}" stroke="#CDD5DF"/>')
        parts.append(f'<text x="{(a + b) / 2:.1f}" y="{top - 8}" text-anchor="middle" font-size="14" fill="#12161C">{esc(nm)}</text>')
    for c in lows:
        parts.append(f'<line x1="{sx(c):.1f}" x2="{sx(c):.1f}" y1="{top - 2}" y2="{top + bh + 2}" stroke="#4A5462" stroke-width="1.5"/>')
    y = top + bh / 2
    if _finite(se):
        # Uncertainty made visible (brand signature): accent wash over the same +/- 1 SE span as the bar.
        a, b = sx(measure - se), sx(measure + se)
        parts.append(f'<rect x="{a:.1f}" y="{top + 4}" width="{max(b - a, 0):.1f}" height="{bh - 8}" rx="{(bh - 8) / 2:.1f}" '
                     f'fill="#1D5FA8" opacity="0.20"/>')
        parts.append(f'<line x1="{a:.1f}" x2="{b:.1f}" y1="{y}" y2="{y}" stroke="#1D5FA8" '
                     f'stroke-width="4" stroke-linecap="round"/>')
    parts.append(f'<circle cx="{sx(measure):.1f}" cy="{y}" r="7" fill="#12161C" stroke="#fff" stroke-width="2"/>')
    parts.append(f'<text x="{L}" y="{top + bh + 22}" font-size="13" fill="#4A5462">simpler</text>')
    parts.append(f'<text x="{R}" y="{top + bh + 22}" font-size="13" text-anchor="end" fill="#4A5462">more complex</text>')
    parts.append(f'<text x="{(L + R) / 2}" y="{top + bh + 44}" font-size="13" text-anchor="middle" fill="#4A5462">dot = '
                 f'measure; bar = ±1 standard error</text>')
    return "".join(parts) + "</svg>"


def _is_aim_panel_summary(s: dict) -> bool:
    """An AIM judge-panel job: kind aim_panel, or a regrade with no Rasch block (answer-key sweeps and regrades always
    carry a rasch block, sweep.sweep; AIM-panel summaries never do, aim_results.summary_from_job)."""
    kind = s.get("kind")
    return kind == "aim_panel" or (kind == "regrade" and s.get("rasch") is None and bool(s.get("trials")))


def level_block(s: dict, recorded: bool) -> str:
    head = f'<h3 class="block-h">Level on the {MHC_FULL} {_rec_tag(recorded)}</h3>'
    aim = s.get("aim")
    if aim is None:
        if _is_aim_panel_summary(s):
            n = len(s.get("trials") or [])
            return (f'<section class="block" aria-label="Level">{head}<p class="big na" data-field="level">'
                    f'Per-trial levels not shown</p><p class="muted">This Harbor run used the AIM judge panel on {n} '
                    f'trial{"s" if n != 1 else ""}. This result format carries one level, so each trial&#39;s level and '
                    f'standard error are not shown here; they are in each trial&#39;s verifier/aim_block.json. Errored '
                    f'trials are listed below as errors.</p></section>')
        if isinstance(s.get("rasch"), dict):
            return rasch_beside_block(s, recorded)   # answer-key run: the Rasch measure sits beside pass@1
        return (f'<section class="block" aria-label="Level">{head}<p class="big na">Not part of this result</p>'
                f'<p class="muted">This run was graded by an answer key, not by an AIM judge panel, so it has no level '
                f'on {MHC_SHORT}.</p></section>')
    if not isinstance(aim, dict):
        return f'<section class="block" aria-label="Level">{head}{err_html({"type": "SchemaError", "message": "aim block is not an object"}, "Level")}</section>'
    out = [head]
    if aim.get("error"):
        out.append('<p class="big" data-field="level">' + _err_cell() + "</p>")
        out.append(err_html(aim["error"], "AIM measure"))
        out.append('<p class="muted">No measure or level is shown because the run errored. It is not a 0.</p>')
    else:
        m, se = num(aim.get("measure")), num(aim.get("se"))
        lvl = _level_word(aim.get("level"))
        word = aim.get("level_status_word")
        tag = f' <span class="status">{esc(word)}</span>' if word else ""
        out.append(f'<p class="big" data-field="level">{esc(lvl) if lvl else _missing()}{tag}</p>')
        if any(str((j or {}).get("provider") or "").startswith("FAKE JUDGES") for j in (aim.get("judges") or [])
               if isinstance(j, dict)):
            out.append('<p class="muted" data-field="fake-judges-note"><strong>FAKE JUDGES.</strong> The ratings are '
                       'test data, not a calibration. This is not a real result.</p>')
        m_txt = esc(m) + " logits" if m is not None else (_err_cell() if aim.get("measure") is not None else _missing())
        se_txt = esc(se) if se is not None else (_err_cell() if aim.get("se") is not None else _missing())
        out.append(f'<p class="sub">Measure <span data-field="measure">{m_txt}</span>, standard error '
                   f'<span data-field="se">{se_txt}</span></p>')
        if str(aim.get("calibration_version") or "").startswith(RELEASE_CAL_PREFIX) and se is not None:
            # The release scorer's SE is its plain SE, not the stopping test's SE (data/README.md).
            out.append(f'<p class="muted" data-field="se-label">{esc(PLAIN_SE_LABEL)}</p>')
        cuts = _release_cuts()
        k = _level_int(aim.get("level"))
        if cuts is not None and m is not None:
            out.append(ruler_svg(float(aim["measure"]), float(aim["se"]) if se is not None else None, cuts))
            ses = []
            for j in sorted(getattr(cuts, "cut_se", {}) or {}):
                ses.append(f"L{j} {float(cuts.cut_se[j]):.4f}")
            if k is not None and ses:
                out.append('<p class="muted">The level is the band of the release\'s cut mapping that holds the measure. '
                           'The cuts between bands have their own standard errors (' + esc(", ".join(ses)) +
                           '), so a neighboring band is not ruled out.</p>')
    out.append(f'<p class="label-line" data-field="trial_label">{esc(_trial_label(aim))}</p>')
    meta = []
    if aim.get("calibration_version"):
        meta.append(f"Calibration: {aim['calibration_version']}")
    if aim.get("row_key"):
        meta.append(f"Row key: {aim['row_key']}")
    if meta:
        out.append('<p class="muted mono">' + esc(" · ".join(meta)) + "</p>")
    out.append(gates_html(aim.get("gates"), recorded))
    out.append(judges_html(aim.get("judges"), recorded))
    return '<section class="block" aria-label="Level">' + "".join(out) + "</section>"


def gates_html(gates: Any, recorded: bool) -> str:
    h = f'<h4>Gates {_rec_tag(recorded)}</h4>'
    if not gates:
        return h + '<p class="muted">AIM reported no gate results for this run. <span class="gate gate-not_reported">NOT REPORTED</span></p>'
    rows = []
    for g in gates:
        st = g.get("status") if isinstance(g, dict) else None
        st = st if st in GATE_WORDS else "not_reported"   # anything unknown is never shown as passed
        rows.append(f'<tr><td>{esc(g.get("name") if isinstance(g, dict) else g)}</td><td><span class="gate gate-{st}">'
                    f'{GATE_WORDS[st]}</span></td><td>{esc((g.get("detail") if isinstance(g, dict) else "") or "")}</td></tr>')
    return (h + '<table class="tbl"><thead><tr><th scope="col">Gate</th><th scope="col">Result</th><th scope="col">Detail</th>'
            '</tr></thead><tbody>' + "".join(rows) + "</tbody></table>")


def judges_html(judges: Any, recorded: bool) -> str:
    h = f'<h4>Judges (provenance) {_rec_tag(recorded)}</h4>'
    if not judges:
        return h + '<p class="muted">No judge provenance was reported.</p>'
    rows = "".join(f'<tr><td class="mono">{esc(j.get("id"))}</td><td>{esc(j.get("provider"))}</td>'
                   f'<td>{esc(j.get("severity_source"))}</td></tr>' for j in judges if isinstance(j, dict))
    return (h + '<table class="tbl"><thead><tr><th scope="col">Judge</th><th scope="col">Provider</th>'
            '<th scope="col">Severity source</th></tr></thead><tbody>' + rows + "</tbody></table>")


# ------------------------------------------------------------------------------------------------ trials and Rasch
def trials_html(s: dict, recorded: bool) -> str:
    trials = s.get("trials") or []
    if not trials:
        return ""
    rows = []
    for t in trials:
        if t.get("status") == "error" or t.get("error"):
            e = t.get("error") or {"type": "Error", "message": "trial errored"}
            res = (f'{_err_cell()} <span class="err-type">{esc(e.get("type"))}</span> '
                   f'<span class="err-msg">{esc(e.get("message"))}</span>')
            cls = ' class="row-err"'
        else:
            r = t.get("reward")
            res = ("1 (pass)" if r == 1 else "0 (fail)" if r == 0 else _missing())
            cls = ""
        items = t.get("items") or {}
        it = ", ".join(f"{k}: {v}" for k, v in sorted(items.items())) if items else ""
        rows.append(f'<tr{cls}><td class="mono">{esc(t.get("trial"))}</td><td>{esc(t.get("task"))}</td>'
                    f'<td>{esc(t.get("performer"))}</td><td data-field="reward">{res}</td><td class="mono">{esc(it)}</td></tr>')
    return (f'<section class="block wide" aria-label="Trials"><h3 class="block-h">Trials {_rec_tag(recorded)}</h3>'
            '<table class="tbl"><thead><tr><th scope="col">Trial</th><th scope="col">Task</th><th scope="col">Performer</th>'
            '<th scope="col">Reward</th><th scope="col">Items</th></tr></thead><tbody>' + "".join(rows) +
            "</tbody></table></section>")


def rasch_html(s: dict, recorded: bool) -> str:
    r = s.get("rasch")
    if r is None:
        return ""
    head = f'<h3 class="block-h">{esc(RASCH_TITLE)}: every performer {_rec_tag(recorded)}</h3>'
    if not isinstance(r, dict):
        return f'<section class="block wide">{head}{err_html({"type": "SchemaError", "message": "rasch is not an object"})}</section>'
    out = [head]
    if r.get("error"):
        out.append(err_html({"type": "RaschError", "message": r["error"]}, "Rasch"))
    prow = []
    for p in r.get("persons") or []:
        st = p.get("status")
        m = num(p.get("measure"))
        if st == "error":
            mtxt = _err_cell()
        elif m is not None:
            mtxt = esc(m)
        else:
            mtxt = _missing(PERSON_STATUS_WORDS.get(st, "not reported"))
        se = num(p.get("se"))
        prow.append(f'<tr><td>{esc(p.get("performer"))}</td><td data-field="measure">{mtxt}</td>'
                    f'<td>{esc(se) if se is not None else _missing("none")}</td><td>{esc(PERSON_STATUS_WORDS.get(st, st))}</td>'
                    f'<td>{esc(p.get("note") or "")}</td></tr>')
    if prow:
        out.append('<table class="tbl"><thead><tr><th scope="col">Performer</th><th scope="col">Measure (logits)</th>'
                   '<th scope="col">Standard error</th><th scope="col">Status</th><th scope="col">Note</th></tr></thead><tbody>'
                   + "".join(prow) + "</tbody></table>")
    irow = []
    for i in r.get("items") or []:
        lv, loc = num(i.get("mhc_level")), num(i.get("location"))
        st = i.get("status")
        irow.append(f'<tr><td class="mono">{esc(i.get("item"))}</td>'
                    f'<td data-field="mhc_level">{esc(lv) if lv is not None else _missing("none declared")}</td>'
                    f'<td data-field="location">{esc(loc) if loc is not None else _missing("none")}</td>'
                    f'<td>{esc(ITEM_STATUS_WORDS.get(st, st))}</td></tr>')
    if irow:
        out.append('<details><summary>Items and their declared MHC levels</summary><table class="tbl"><thead><tr>'
                   '<th scope="col">Item</th><th scope="col">Declared MHC level</th><th scope="col">Location (logits)</th>'
                   '<th scope="col">Status</th></tr></thead><tbody>' + "".join(irow) + "</tbody></table></details>")
    out.append(f'<p class="muted">{esc(RASCH_PLAIN)}</p>')
    out.append(f'<p class="muted mono">Engine: {esc(r.get("engine"))} · engine file {esc(r.get("aim_commit"))}</p>')
    return '<section class="block wide" aria-label="Rasch">' + "".join(out) + "</section>"


def rasch_beside_block(s: dict, recorded: bool) -> str:
    """The Rasch measure beside pass@1 for an answer-key run: one line per performer (the full table is below)."""
    r = s.get("rasch") or {}
    head = f'<h3 class="block-h">{esc(RASCH_TITLE)} {_rec_tag(recorded)}</h3>'
    out = [head]
    if r.get("error"):
        out.append('<p class="big" data-field="rasch">' + _err_cell() + "</p>")
        out.append(err_html({"type": "RaschError", "message": r["error"]}, "Rasch measure"))
        out.append('<p class="muted">No measure is shown because none could be estimated. It is not a 0.</p>')
    rows = []
    for p in r.get("persons") or []:
        st = p.get("status")
        m, se = num(p.get("measure")), num(p.get("se"))
        if st == "error":
            val = _err_cell()
        elif m is not None:
            val = esc(m) + " logits" + (f", standard error {esc(se)}" if se is not None else ", standard error " + _missing("none"))
        else:
            val = _missing(PERSON_STATUS_WORDS.get(st, "not reported"))
        rows.append(f'<li><span class="mono">{esc(p.get("performer"))}</span>: <span data-field="measure">{val}</span></li>')
    if rows:
        out.append('<ul class="plain">' + "".join(rows) + "</ul>")
    out.append(f'<p class="muted">{esc(RASCH_PLAIN)}</p>')
    out.append(f'<p class="muted">This run was graded by an answer key, not by an AIM judge panel, so it has no level on '
               f'{MHC_SHORT}; the Rasch measure sits beside pass@1 instead.</p>')
    return '<section class="block" aria-label="Rasch measure">' + "".join(out) + "</section>"


# ------------------------------------------------------------------------------------------------ whole result
def render_summary(s: Any) -> str:
    """The results view for one summary. Never raises: a malformed summary renders as an error box."""
    if isinstance(s, dict) and s.get("schema") != SCHEMA and s.get("schema") == _seat_summary_schema():
        return render_seat_summary(s)
    if isinstance(s, dict) and s.get("error") and s.get("schema") != SCHEMA:
        return '<div class="result">' + err_html(s["error"], "Run") + "</div>"
    if not isinstance(s, dict) or s.get("schema") != SCHEMA:
        return '<div class="result">' + err_html({"type": "SchemaError", "message": "The result does not follow the "
                                                 "summary schema " + SCHEMA}, "Result") + "</div>"
    recorded = s.get("source") != "live"
    banner = (f'<div class="rec-banner" role="note"><strong>{RECORDED_LABEL}.</strong> Recorded results replayed from a '
              'file. Nothing was run and no judge was called.</div>') if recorded else ""
    kind = {"answer_key": "Harbor run, answer-key grader", "aim_panel": "Harbor run, AIM judge panel",
            "aim_text": "AIM Deploy only (no Harbor)", "import": "Imported Harbor run",
            "regrade": "Re-scored Harbor job"}.get(s.get("kind"), str(s.get("kind")))
    meta = f'<p class="muted">{esc(kind)}' + (f' · <span class="mono">{esc(s.get("job_dir"))}</span>' if s.get("job_dir") else "") + "</p>"
    why = s.get("why_both") or DEFAULT_WHY_BOTH
    # a note that came with the summary (a recorded example, a scored block) does not say what the evidence covers
    scope = f"<p>{esc(EVIDENCE_SCOPE)}</p>" if s.get("aim") and EVIDENCE_SCOPE not in why else ""
    main = ('<div class="result-grid"><div class="result-main">' + pass_block(s, recorded) + level_block(s, recorded) +
            '</div><aside class="why" aria-label="Why both numbers"><h3>Why both numbers</h3><p>' + esc(why) + "</p>" + scope
            + (f'<p>{_rec_tag(True)}</p>' if recorded else "") + "</aside></div>")
    return ('<div class="result' + (" recorded" if recorded else "") + '">' + banner + meta + main +
            trials_html(s, recorded) + rasch_html(s, recorded) + "</div>")


# ------------------------------------------------------------------------------------------------ seat result
# A seat summary (aim_harbor/seat_results.py) has its own page: a location and a range for each scored trial, the
# base's block lines as given, and no pass block, no rate, no level word and no ruler.
SEAT_HEADING = "Location and range from Cal-2027.01 seats"
SEAT_PLAIN = ("This trial was scored with Cal-2027.01 seats. It reports a location and a range only. It carries no pass "
              "or fail and no level. The value `aim_seat_scored` marks a scored trial; it is not a pass and not a rate.")
SEAT_REWARD_WORDS = "not reported for seat results"
SEAT_NO_PROVIDER = ("Seat scoring uses no provider. Your provider choice and key are not used for this result.")
SEAT_STATUS_WORDS = {"seat_scored": "scored", "error": "error"}


def _seat_summary_schema() -> Optional[str]:
    try:
        from aim_harbor import seat_results  # the seat path; imported only when a summary is shown
    except Exception:
        return None
    return seat_results.SEAT_SUMMARY_SCHEMA


def _seat_heading(text: str, recorded: bool, tag: str = "h3") -> str:
    """A heading of the seat page; a recorded example has the words RECORDED EXAMPLE before it."""
    lead = (_rec_tag(True) + " ") if recorded else ""
    return f'<{tag} class="block-h">{lead}{esc(text)}</{tag}>'


def _seat_numbers(seat: Any):
    """Location, standard error and range as text, read from the seat block's result; None where there is none."""
    res = seat.get("result") if isinstance(seat, dict) else None
    if not isinstance(res, dict) or res.get("scored") is not True:
        return None, None, None
    loc, se, lo, hi = num(res.get("location"), 3), num(res.get("se"), 3), num(res.get("range_low"), 3), num(
        res.get("range_high"), 3)
    rng = f"{lo} to {hi}" if lo is not None and hi is not None else None
    return loc, se, rng


def _seat_lines(seat: Any, warning_prefix: str, remedy_prefix: str) -> str:
    """The base document's own lines: each warning above the block lines, the block lines as given, and for a refusal
    its message with the remedy line under it."""
    res = seat.get("result") if isinstance(seat, dict) else None
    if not isinstance(res, dict):
        return ""
    out = []
    for w in res.get("warnings") or []:
        text = w.get("text") if isinstance(w, dict) else w
        out.append(f'<p class="warn" data-field="warning">{esc(warning_prefix + str(text))}</p>')
    lines = res.get("block_lines") or []
    if lines:
        out.append('<div class="block-lines">' + "".join(f'<p class="block-line">{esc(line)}</p>' for line in lines)
                   + "</div>")
    ref = res.get("refusal")
    if isinstance(ref, dict):
        out.append(err_html({"type": ref.get("code") or "Error", "message": ref.get("message") or ""}, "Seat scorer"))
        if ref.get("remedy"):
            out.append(f'<p class="remedy" data-field="remedy">{esc(remedy_prefix + str(ref["remedy"]))}</p>')
    return "".join(out)


def render_seat_summary(summary: Any, *, recorded: bool = False) -> str:
    """The results view for one seat summary. Never raises: a malformed summary renders as an error box.

    `recorded` is set by the caller for a recorded example (the seat summary has no source of that name)."""
    try:
        from aim.deploy import messages as M  # the base's two prefixes; no literal here
        from aim_harbor import seat_results as SR
        SR.validate_seat_summary(summary)
        warning_prefix, remedy_prefix = M.WARNING_PREFIX, M.REMEDY_PREFIX
    except Exception as e:
        return '<div class="result">' + err_html({"type": "SchemaError", "message": "The result does not follow the "
                                                 "summary schema " + str(_seat_summary_schema()) + f" ({e})"},
                                                 "Result") + "</div>"
    banner = (f'<div class="rec-banner" role="note"><strong>{RECORDED_LABEL}.</strong> Recorded results replayed from a '
              'file. Nothing was run and no judge was called.</div>') if recorded else ""
    meta = (f'<p class="muted"><span class="mono">{esc(summary.get("job_dir"))}</span></p>'
            if summary.get("job_dir") else "")
    rows, details = [], []
    for t in summary["trials"]:
        seat = t.get("seat")
        loc, se, rng = _seat_numbers(seat)
        errored = t.get("status") == "error"
        cls = ' class="row-err"' if errored else ""
        status = _err_cell() if errored else esc(SEAT_STATUS_WORDS.get(t.get("status"), t.get("status")))
        rows.append(f'<tr{cls}><td class="mono">{esc(t.get("trial"))}</td><td>{esc(t.get("task"))}</td>'
                    f'<td>{esc(t.get("performer"))}</td><td data-field="status">{status}</td>'
                    f'<td data-field="location">{esc(loc) if loc is not None else _missing()}</td>'
                    f'<td data-field="se">{esc(se) if se is not None else _missing()}</td>'
                    f'<td data-field="range">{esc(rng) if rng is not None else _missing()}</td>'
                    f'<td data-field="reward">{_missing(SEAT_REWARD_WORDS)}</td></tr>')
        # The summary's own seat block (one text) also carries a refusal; a job row carries the message and its remedy.
        shown = seat if seat is not None else summary.get("seat")
        body = _seat_lines(shown, warning_prefix, remedy_prefix)
        if errored and not (isinstance(shown, dict) and isinstance(shown.get("result"), dict)
                            and isinstance(shown["result"].get("refusal"), dict)):
            body += err_html(t.get("error") or "", "Trial")
            if t.get("remedy"):
                body += f'<p class="remedy" data-field="remedy">{esc(remedy_prefix + str(t["remedy"]))}</p>'
        details.append(f'<section class="block wide seat-trial" aria-label="Seat block">'
                       f'{_seat_heading("Trial " + str(t.get("trial")), recorded, "h4")}{body}</section>')
    table = ('<table class="tbl"><thead><tr><th scope="col">Trial</th><th scope="col">Task</th>'
             '<th scope="col">Performer</th><th scope="col">Status</th><th scope="col">Location</th>'
             '<th scope="col">Standard error</th><th scope="col">Range</th><th scope="col">Reward</th></tr></thead>'
             "<tbody>" + "".join(rows) + "</tbody></table>")
    main = (f'<section class="block wide" aria-label="Seat result">{_seat_heading(SEAT_HEADING, recorded)}'
            f'<p>{esc(SEAT_PLAIN)}</p><p class="muted" data-field="no-provider">{esc(SEAT_NO_PROVIDER)}</p>'
            f'{table}</section>')
    note = f'<p class="muted" data-field="note">{esc(summary.get("note"))}</p>'
    return ('<div class="result seat' + (" recorded" if recorded else "") + '">' + banner + meta + main +
            "".join(details) + note + "</div>")
