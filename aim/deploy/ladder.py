"""AIM Deploy Mode 1: the highest MHC level the texts clear at the mode's confidence. Billing-free, pure, no network.

Mode 1 runs the existing one-sided test (sequential_test.decide_on_reads, unchanged) at each cut of a ladder of
consecutive levels on the same reads, lowest level first. A level is CLEARED when its test says ABOVE. The walk stops at
the first level that is not cleared; that level's decision is the measurement's decision.
  NOT_SHOWN        the next level up is not shown to meet its cut at this confidence (never "below", never "ruled out")
  NOT_DECIDED_YET  the SE floor with the read cap, or the SE backstop, ended it; the next level is "not decided yet"
  CONTINUE         read on
If every level in the ladder is cleared, the top level's ABOVE ends it.

Stateless by design (closed test, rule D). A level counts as cleared only if its test says ABOVE on the
reads at THIS call. Nothing from an earlier read is kept, so a level that was cleared and then falls back is not cleared
(`cleared_levels` is recomputed from scratch every call and only the stop read's record is returned).

Standard at each cut: the combined SE, sqrt(SE_test^2 + se_cut_k^2), where se_cut_k is the
cut's own SE from cuts_source (`cuts.se(k)`). The test at cut k is sequential_test.decide_on_reads with that combined SE as
the stop SE, so z_k = (theta - cut_k) / combined SE_k. A ladder level whose cut has no se_cut is refused.

Cut SE source: the cut SEs come only from the cut SE file (cut_se.load_cut_se), which names the cut SE certification
by id and sha256. `run_between` refuses (CUT_SE_CERT_REQUIRED) for any cuts that did not pass that gate: there is no test-SE
fallback. Each cut and cut SE in a record carries its status, the C2-T sentence is in the record once (`cut_se_note`), and a
claim at a level carries that level's band label (`claim_label`: the weaker of its two bounding cuts, so TENTATIVE at L10 and
EXPLORATORY at L11 and L12). The labels are never final. L8, L9 and L13 have no cut SE and no claim.

Range (the Mode 1 range rule): the Mode 1 range is theta +/- 2.3 x u_c, with u_c = sqrt(SE_test^2 + 0.715^2).
SE_test is the estimate's own stopping-test SE (not SE_widened, not the cut-combined SE); 0.715 logit is the panel offset allowance (a Type B term, not a correction).
It is computed by `range_interval`; the same range, on the cut's own estimate, is in each `per_cut` row. ``z95`` is still accepted by `decide_ladder` and ignored.
The label comes from `range_line` (pair, stop rule, mode, and the printed score's distance to the cut); the default label is "interval (not yet calibrated for this case)", never "certified".
Coverage (XLNC simulation, sealed results), for texts within 0.3 logit of a waypoint only: at least 95% in every near-cut condition tested for the Deploy pair (minimum 95.15%), 94.82% for the CERT L11 pair (a two-judge pair; a one-judge panel has no coverage row), 90.0% for the CERT L12 pair (no 95% wording). Checked in simulation only.
The far-from-cut simulation (gate N1-sim, scored by the printed score's distance to the cut) failed for the Deploy and CERT L11 pairs. N1_FAR_FROM_CUT_SIM_CONFIRMED is False, so a step-4 result prints the not-yet-calibrated label and no calibrated label prints.
If the estimate has no finite SE_test there is no range.
The range is a range, not a credential and not a bound the stop rule controls at both ends; `range_consistent_with_claim` says
when its lower end sits above a cut that was not cleared. The clear test itself is unchanged: one-sided, boundary 2.55 for Full.

Scored per cut (the decision on the panel offset question): each cut L_k is scored by its own call, estimator(k, log), once per cut. That call's
theta_k and se_test_k are used for cut k only, never at another cut. `decide_ladder` takes them through `estimate_at`, and
`run_between` passes estimator(k, reads) there by default. The measured-level estimate (estimator(level, log)) is still
returned as `theta` / `se_test` / `range` for the location; it is the same single-level path as before.

Cut claims (`classify_cut`, `apply_order_guard`, record key `per_cut`): for each cut, z_k = (theta_k - cut_k) / sqrt(SE_test_k^2 +
se_cut_k^2). ABOVE if z_k >= the stop config's boundary (2.55 for Full); NOT_SHOWN if z_k <= -boundary (the spec's word for
this is "below"; here it keeps the wording above, never "below" and never "ruled out"); else OPEN. The cut-order guard keeps an
ABOVE at L_k only when every lower cut is ABOVE, and a NOT_SHOWN at L_k only when every higher cut is NOT_SHOWN; any other claim
is turned into OPEN and listed in `order_guard_demoted`.

Two readings per cut. The z rule above uses the reads in hand only; it applies none of the stop rule's minimums. So it is
kept, unchanged, in `z_claim_on_reads_in_hand`, which is not a claim. The field `claim` is gated by the walk: a cut the walk never
reached reports NOT_REACHED (the walk stops at the first cut that is not ABOVE); a cut the walk reached takes the walk's own
decision at that cut, sequential_test.decide_on_reads, with its minimum reads, minimum distinct judges, look schedule, SE backstop
and read cap. ABOVE and NOT_SHOWN stay as they are; CONTINUE and NOT_DECIDED_YET become OPEN. So with one read, no cut claims
ABOVE. The same reads, judges and cut can therefore differ between the two fields; only `highest_cleared_level` and the walk's
`per_level` carry the simulated familywise bound.

HELD (Mode 1 results are held until the panel offset is fixed). `HOLD_FIX_LANDED` (the panel offset fix flag) is False. While it is
False, `run_between` and the measurement loop refuse to produce a Mode 1 result (MODE1_HELD). `decide_ladder` stays pure so
tests and internal replays can build the internal record. Scoring each cut with its own cells does not remove the panel
offset, so the flag stays False; flip it only in a pinned change that XLNC approves.

Status: early preview. The ladder check found the lowest-first walk valid at 2.55 with no alpha split. The range is theta +/- 2.3 x sqrt(SE_test^2 + 0.715^2)
(the Mode 1 range rule). Still open: the panel offset decision. This module imports nothing outside the standard library, cut_se and sequential_test.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

from aim.deploy import cut_se as CSE
from aim.deploy import sequential_test as SQ

HYPOTHESIS = "between"
CONFIG_INVALID = "MEASURE_CONFIG_INVALID"
CUTS_REQUIRED = "CUTS_REQUIRED"
CUT_SE_REQUIRED = "CUT_SE_REQUIRED"
CUT_SE_CERT_REQUIRED = "CUT_SE_CERT_REQUIRED"
MODE1_HELD = "MODE1_HELD"
ITEMS_EXHAUSTED = "ITEMS_EXHAUSTED"
NEXT_NOT_DECIDED = "next level not decided yet"
NEXT_STILL_READING = "still reading"
RANGE_LABEL = "interval (not yet calibrated for this case)"       # the Mode 1 range label unless range_line returns a calibrated one; never "certified"
RANGE_K = 2.3                              # the Mode 1 range is theta +/- RANGE_K x sqrt(SE_test^2 + 0.715^2)
SHOWN_LEVELS = (8, 9, 10, 11, 12)          # the scale the pack shows: a static list, read from no config file
EXPLORATORY_LEVELS = (8, 9)                # location and range only, no test
STANDARD_LEVELS = (10, 11, 12)             # the ladder: the levels the test is run at

#: Mode 1 results are held until the panel offset fix lands. Flip only in a pinned change that XLNC approves.
HOLD_FIX_LANDED = False
HELD_MESSAGE = ("Mode 1 results are held until the panel offset fix lands and XLNC approves lifting the hold: scoring "
                "each cut with its own cells does not remove the panel offset, so no Mode 1 result may leave the "
                "internal record yet.")
CLAIM_ABOVE = "ABOVE"
CLAIM_NOT_SHOWN = "NOT_SHOWN"                # the spec's "below": not shown to meet the cut at this confidence
CLAIM_OPEN = "OPEN"
CLAIM_NOT_REACHED = "NOT_REACHED"            # the walk stopped at a lower cut; this cut has no claim
CUT_NO_ESTIMATE = "no usable estimate at this cut"


class LadderError(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code, self.detail = code, detail


def check_ladder(between: bool, ladder: Any, offered_levels: Sequence[int]) -> None:
    """A 'between' measurement needs a ladder of consecutive offered levels, ascending; any other hypothesis has none."""
    if not between:
        if ladder:
            raise LadderError(CONFIG_INVALID, "a ladder belongs to the 'between' hypothesis only")
        return
    if (not isinstance(ladder, tuple) or not ladder or any(isinstance(k, bool) or not isinstance(k, int) for k in ladder)
            or not set(ladder) <= set(offered_levels) or any(b - a != 1 for a, b in zip(ladder, ladder[1:]))):
        raise LadderError(CONFIG_INVALID, "a 'between' measurement needs a ladder: consecutive offered levels, ascending")


def require_cuts(cuts: Any, ladder: Sequence[int] = ()) -> None:
    """The EXPLORATORY cuts, and a cut SE for every ladder level (the combined SE needs it)."""
    if cuts is None:
        raise LadderError(CUTS_REQUIRED, "a 'between' measurement needs the EXPLORATORY cuts from cuts_source")
    why = CSE.cuts_not_certified(cuts)
    if why is not None:
        raise LadderError(CUT_SE_CERT_REQUIRED, "Mode 1 refuses: the cut SEs must come from the cut SE file that names its "
                                                "certification id and sha256 (cut_se.load_cut_se); no other cut SE is used. "
                                                + why)
    for k in ladder:
        if k not in CSE.LADDER_LEVELS:
            raise LadderError(CUT_SE_REQUIRED, f"L{k} is display only: it has no cut SE and no claim")
        se = cuts.se(k)
        if se is None or isinstance(se, bool) or not math.isfinite(float(se)) or float(se) <= 0:
            raise LadderError(CUT_SE_REQUIRED, f"the cut at L{k} has no usable cut SE; Mode 1 tests each cut with the combined SE")


def require_results_released() -> None:
    """The hold: no Mode 1 result until the panel offset fix has landed and XLNC has approved lifting the hold."""
    if not HOLD_FIX_LANDED:
        raise LadderError(MODE1_HELD, HELD_MESSAGE)


def combined_se(se_test: float, se_cut: float) -> float:
    return math.sqrt(float(se_test) ** 2 + float(se_cut) ** 2)


def classify_cut(theta: Optional[float], se_test: Optional[float], cut: float, se_cut: float, boundary_z: float):
    """One cut's raw claim from its own estimate. Returns (claim, z, combined SE); z and the SE are None when the estimate
    is missing or not finite (the cut stays OPEN)."""
    if not e_finite(theta) or not e_finite(se_test) or float(se_test) <= 0:
        return CLAIM_OPEN, None, None
    se_c = combined_se(se_test, se_cut)
    z = (float(theta) - float(cut)) / se_c
    b = float(boundary_z)
    return (CLAIM_ABOVE if z >= b else CLAIM_NOT_SHOWN if z <= -b else CLAIM_OPEN), z, se_c


def apply_order_guard(ladder: Sequence[int], raw: dict):
    """The cut-order guard. ABOVE at L_k stands only if every lower ladder cut is ABOVE; NOT_SHOWN at L_k stands only if every
    higher ladder cut is NOT_SHOWN. Returns (claims, demoted): ``demoted`` lists the cuts whose raw claim was turned OPEN."""
    ks = list(ladder)
    claims, demoted = {}, []
    for i, k in enumerate(ks):
        c = raw[k]
        if c == CLAIM_ABOVE and any(raw[j] != CLAIM_ABOVE for j in ks[:i]):
            c = CLAIM_OPEN
        elif c == CLAIM_NOT_SHOWN and any(raw[j] != CLAIM_NOT_SHOWN for j in ks[i + 1:]):
            c = CLAIM_OPEN
        if c != raw[k]:
            demoted.append(k)
        claims[k] = c
    return claims, demoted


def gate_claim(k: int, walk_rows: Sequence[dict]) -> str:
    """The gated per-cut claim. ``walk_rows`` are the walk's per-level rows, lowest cut first; the walk stops at the
    first cut that is not ABOVE, so a cut with no row was not reached. A reached cut takes the walk's own stop decision."""
    for row in walk_rows:
        if row["level"] == k:
            o = row["outcome"]
            return CLAIM_ABOVE if o == SQ.ABOVE else CLAIM_NOT_SHOWN if o == SQ.NOT_SHOWN else CLAIM_OPEN
    return CLAIM_NOT_REACHED


#: The Mode 1 range rule: the Mode 1 range is theta +/- 2.3 x
#: sqrt(SE_test^2 + 0.715^2). 0.715 logit is the panel offset allowance: a Type B term (offset magnitude 0.713 with its own
#: SE 0.054, from 25 capped texts). It is an interim allowance, not a correction: theta is not shifted.
RANGE_OFFSET_ALLOWANCE = 0.715
RANGE_GATE_LOGIT = 0.3             # range rule gate (open point N1): the gate is abs(printed score - cut), never the true value
RANGE_GATE_DECIMALS = 9            # the distance is rounded to 9 decimals before the test: an exact 0.3 is near
PAIR_DEPLOY = "deploy"             # Mistral Small 3.2 + GLM 5.3 Flash
PAIR_CERT_L11 = "cert_l11"         # the L11 pair (this release lists no judge ids for it)
PAIR_CERT_L12 = "cert_l12"         # the L12 pair (this release lists no judge ids for it): no 95% wording (L4d)
PAIR_NO_ROW = "no_row"             # a seated pair with no coverage row (L4d). Any other non-empty pair id is treated the same.
MODE_HYPOTHESIS = "hypothesis"     # the buyer gave a target
MODE_MEASUREMENT = "measurement"   # no target given. Any other value (None included) means the mode is not recorded: L4e.
STOP_RULE_STOPPING_TEST = "stopping_test"
STOP_RULE_READ_LIMIT = "read_limit_40"
STOP_PATH_UNRECORDED = "unrecorded"    # None and "" mean the same
SIMULATED_STOP_RULES = (STOP_RULE_STOPPING_TEST, STOP_RULE_READ_LIMIT)   # the covered stop paths; every other recorded end is not covered
RANGE_LABEL_DEPLOY = "95% interval (simulation-checked)"
RANGE_LABEL_L11 = "interval (simulation-checked, about 95%)"
RANGE_LABEL_MEASUREMENT = "Interval (k = 2.3)"
MEASUREMENT_CHECK = "Interval check: NOT YET CALIBRATED for this stopping rule"
LINE_L4A, LINE_L4B, LINE_L4C, LINE_L4D, LINE_L4E = "L4a", "L4b", "L4c", "L4d", "L4e"
#: Buyer text of the range lines, copied word for word from the wording of record (file sha256 28e76295).
#: The final wording and its public use need XLNC's approval; this text is not a public claim. L4e is a marker, not text.
L4A_TEXT = '95% interval (simulation-checked). The range is theta +/- 2.3 x the combined standard uncertainty, which includes an allowance of 0.715 logit for the panel offset. In simulation, an interval made this way contained the true value in at least 95% of runs in every condition we tested, for the Deploy judge pair, for texts within 0.3 logit of a waypoint, with panel offsets from -0.77 to +0.28 logit and repeated-view shares 0.288 and 0.5. With no panel offset it contained it in 99.7% to 100% of runs, so it can be wider than needed. For a text further than 0.3 logit from a waypoint, coverage was not simulated. It is not yet checked on real texts with known values. It is a range, not a bound.'
L4B_TEXT = 'interval (simulation-checked, about 95%). The range is theta +/- 2.3 x the combined standard uncertainty, which includes an allowance of 0.715 logit for the panel offset. In simulation, an interval made this way contained the true value in about 95% (94.8% or more in the least favorable condition) of runs, for the L11 judge pair, for texts within 0.3 logit of a waypoint, with panel offsets from -0.77 to +0.28 logit and repeated-view shares 0.288 and 0.5. With no panel offset it contained it in 99.7% to 100% of runs, so it can be wider than needed. For a text further than 0.3 logit from a waypoint, coverage was not simulated. It is not yet checked on real texts with known values. It is a range, not a bound.'
L4C_HYPOTHESIS_TEXT = 'interval (not yet calibrated for this case). The range is theta +/- 2.3 x the combined standard uncertainty, which includes an allowance of 0.715 logit for the panel offset. Its coverage is not yet calibrated for this case. It is a range, not a bound.'
L4C_MEASUREMENT_TEXT = 'Interval (k = 2.3). The range is theta +/- 2.3 x the combined standard uncertainty, which includes an allowance of 0.715 logit for the panel offset. Interval check: NOT YET CALIBRATED for this stopping rule. It is a range, not a bound.'
L4D_TEXT = 'The range is theta +/- 2 x the standard error used by the stopping test. Its coverage is not verified at a stated level. It is a range, not a bound.'
#: One-judge wording (source 5ae9c9f9, section 7.3) for a result from one judge; first a CANDIDATE, now approved (ONE_JUDGE_WORDING_APPROVED). No coverage figure prints.
#: It leaves the code only through candidate_text (see below).
L4D_ONE_JUDGE_TEXT = 'The range is theta +/- 2 x the standard error used by the stopping test. This result comes from one judge. Its coverage is not verified at a stated level, and coverage was not simulated for a one-judge panel. It is a range, not a bound.'
#: One-judge wording (with the severity-note text from 5ae9c9f9 section 7.4), approved like the wording above. Before that
#: approval nothing could print or emit these as final: they go out only through candidate_text, which adds CANDIDATE_MARKER until
#: ONE_JUDGE_WORDING_APPROVED is True. Flip that flag only in a pinned change after the wording is reviewed and approved.
ONE_JUDGE_SEVERITY_NOTE = 'One judge scored this result. Check the severity you supplied for that judge. An error in it moves the score in full.'
#: The final sealed wording for a stop that read fewer than 2 distinct judges (the one-judge stop certificate, CERT.md sha256 1187ae5c,
#: its in-scope and out-of-scope sentences, word for word). The run output carries the status below and one
#: of the two sentences; one_judge_stop_sentence picks it from the judge id, the order's level and the stop mode. Both leave the code only
#: through candidate_text, like the other one-judge wording.
ONE_JUDGE_STOP_STATUS = 'UNCERTIFIED_ONE_JUDGE_STOP'
ONE_JUDGE_STOP_SENTENCE_IN_SCOPE = "This stop used one judge, Mistral Small 3.2 24B. XLNC's simulation study checked a stop with that one judge at L10 and at L11, for a judge-by-text share of read variance of 0.5 or lower. That share has not been measured, and the study assumed no bias in the estimate."
ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE = "This stop used one judge. XLNC's simulation study did not check a stop with this judge or at this level, so this stop is UNCERTIFIED and no error rate is claimed for it."
#: The scope of XLNC's simulation study of a one-judge stop: this judge alone, at these levels, in the Full stopping setting.
STOP_STUDY_JUDGE_ID = 'mistral-small-3-2-24b-instruct'
STOP_STUDY_LEVELS = (10, 11)
#: The study scope: the study modeled only stops made by the stopping test after at least STOP_STUDY_MIN_READS
#: scored reads (reason REASON_ONE_SIDED) and stops at the read cap (reason REASON_READ_CAP). Any other stop reason is outside the scope.
STOP_STUDY_MIN_READS = 4
STOP_STUDY_REASONS = (SQ.REASON_ONE_SIDED, SQ.REASON_READ_CAP)
#: A one-judge run in which no read was scored gets its own sentence (the approved sentence below, word for
#: word) and keeps the status UNCERTIFIED_ONE_JUDGE_STOP.
ONE_JUDGE_STOP_SENTENCE_NO_SCORED_READ = "No read was scored in this run. XLNC's simulation study did not check this case, so this stop is UNCERTIFIED and no error rate is claimed for it."
#: An in-scope one-judge stop carries stop_status IN_SIMULATION_STUDY_SCOPE. Out of scope keeps
#: UNCERTIFIED_ONE_JUDGE_STOP. A stop with two or more distinct judges read prints neither key.
ONE_JUDGE_STOP_STATUS_IN_SCOPE = 'IN_SIMULATION_STUDY_SCOPE'
CANDIDATE_MARKER = '[CANDIDATE wording, not final, pending review] '
ONE_JUDGE_WORDING_APPROVED = True


def candidate_text(text: str) -> str:
    """The one-judge wording as it may leave the code: with CANDIDATE_MARKER in front until ONE_JUDGE_WORDING_APPROVED is True."""
    return text if ONE_JUDGE_WORDING_APPROVED is True else CANDIDATE_MARKER + text


def stop_config_is_shipped_full(stop_cfg_given: Optional[SQ.OneSidedStopConfig]) -> bool:
    """Scope check for the one-judge stop sentence and status: the stop config in use is the shipped open pack Full
    config. True when the caller passed None (run_between then loads the shipped file) or a config equal to open_pack_stop_config("full")."""
    return stop_cfg_given is None or stop_cfg_given == open_pack_stop_config(SQ.MODE_FULL)


def no_read_was_scored(reads: Sequence[Any]) -> bool:
    """True when the run has reads and none of them was scored."""
    return bool(reads) and not SQ.scoreable_reads(reads)


def stop_in_study_scope(reads: Sequence[Any], level: int, mode: str, *, shipped_full: bool = True, reason: Optional[str] = None) -> bool:
    """True only when XLNC's simulation study of a one-judge stop covers this stop: every read, scored or not, came from
    STOP_STUDY_JUDGE_ID, at least one read was scored (so exactly one distinct judge was scored), the order's level is in
    STOP_STUDY_LEVELS, the stop config is the Full mode, and shipped_full is True (the config in use is the shipped open pack Full
    config, see stop_config_is_shipped_full), at least STOP_STUDY_MIN_READS reads were scored, and the stop reason is one of
    STOP_STUDY_REASONS (the stopping test, or the read cap). Anything else is outside it: another judge, a second judge read even once, no
    scored read, fewer than 4 scored reads, L12, the Fast mode, a caller config that is not the shipped Full config, and any other stop
    reason (ITEMS_EXHAUSTED, COST_STOP_REACHED, SE_TEST_BACKSTOP, an engine halt, or no reason given)."""
    every = frozenset(r.judge_id for r in reads)
    scored = frozenset(r.judge_id for r in SQ.scoreable_reads(reads))
    only = frozenset((STOP_STUDY_JUDGE_ID,))
    return (every == only and scored == only and level in STOP_STUDY_LEVELS and mode == SQ.MODE_FULL and shipped_full is True
            and reason in STOP_STUDY_REASONS and SQ.scoreable_counts(reads)[0] >= STOP_STUDY_MIN_READS)


def one_judge_stop_sentence(reads: Sequence[Any], level: int, mode: str, *, shipped_full: bool = True, reason: Optional[str] = None) -> str:
    """The stop sentence for the run output, with the CANDIDATE marker until the wording is approved: the sealed no-scored-read sentence
    when the run has reads and none was scored; else the sealed in-scope sentence when stop_in_study_scope is True, else the sealed
    out-of-scope sentence."""
    if no_read_was_scored(reads):
        return candidate_text(ONE_JUDGE_STOP_SENTENCE_NO_SCORED_READ)
    if stop_in_study_scope(reads, level, mode, shipped_full=shipped_full, reason=reason):
        return candidate_text(ONE_JUDGE_STOP_SENTENCE_IN_SCOPE)
    return candidate_text(ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE)


#: Open point N1 (the far-from-cut simulation check) is OPEN: the 0.3 logit gate is spec text, not yet confirmed by the far-from-cut
#: simulation. While this is False a result that reaches step 4 gets L4c. Flip only in a pinned change after N1 is closed.
N1_FAR_FROM_CUT_SIM_CONFIRMED = False
#: Internal code (never buyer text, never raised to the buyer path): SE_test is finite but zero or negative. Step 1 trigger of range_line.
SE_TEST_NOT_POSITIVE = "SE_TEST_NOT_POSITIVE"


def range_interval(theta: Optional[float], se_test: Optional[float], label: str = RANGE_LABEL) -> Optional[dict]:
    """theta +/- RANGE_K x sqrt(SE_test^2 + RANGE_OFFSET_ALLOWANCE^2), the Mode 1 range. ``se_test`` is the estimate's own
    stopping-test SE (the SE the XLNC simulation called SE_test), never the widened SE and never the cut-combined SE.
    ``label`` defaults to the not-yet-calibrated label: a calibrated label comes only from `range_line`. Returns None (refuses:
    nothing prints) when theta or SE_test is missing or not finite, or SE_test is zero or negative (an open point)."""
    if not e_finite(theta) or not e_finite(se_test) or float(se_test) <= 0:
        return None
    u_c = math.sqrt(float(se_test) ** 2 + RANGE_OFFSET_ALLOWANCE ** 2)
    half = RANGE_K * u_c
    return {"label": label, "k": RANGE_K, "se": "SE_test", "u_offset": RANGE_OFFSET_ALLOWANCE, "u_c": u_c,
            "low": float(theta) - half, "high": float(theta) + half}


def range_interval_k2(theta: Optional[float], se_test: Optional[float]) -> Optional[dict]:
    """The L4d range (the CERT L12 pair and any pair with no coverage row): theta +/- 2 x SE_test, no label and no 95% wording
    (range rule, C7). Refuses (None) in the same cases as `range_interval`."""
    if not e_finite(theta) or not e_finite(se_test) or float(se_test) <= 0:
        return None
    return {"label": None, "k": 2, "se": "SE_test", "low": float(theta) - 2 * float(se_test), "high": float(theta) + 2 * float(se_test)}


def _finite_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def gate_distance(theta: Any, cut: Any) -> float:
    """abs(theta - cut), rounded to RANGE_GATE_DECIMALS decimals. Plain float subtraction can read an exact 0.3 logit as
    0.30000000000000004 (cut -1.25) or 0.2999999999999998 (cut 2.7), and a float theta built as cut - 0.3 can carry noise (2.7 - 0.3 =
    2.4000000000000004): the rounding removes that noise, so an exact 0.3 is near. Differences smaller than 5e-10 logit are not
    resolved (a stated rounding, no import needed)."""
    return round(abs(float(theta) - float(cut)), RANGE_GATE_DECIMALS)


def _line(line: str, step: int, triggers: list, label: Optional[str], text: Optional[str]) -> dict:
    return {"line": line, "step": step, "triggers": list(triggers), "label": label, "text": text,
            "calibrated": line in (LINE_L4A, LINE_L4B), "prints": line != LINE_L4E,
            "internal_codes": [SE_TEST_NOT_POSITIVE] if "SE_test not positive" in triggers else []}


def range_line(mode: Any, theta: Any, se_test: Any, cut_se: Any, cut: Any, pair: Any, stop_path: Any, *,
               n1_closed: Optional[bool] = None, n_judges: Optional[int] = None) -> dict:
    """The ordered rule for the range line (the Mode 1 range rule). Steps run in order and
    the first match stops the walk. Every result gets exactly one of L4a to L4e. L4e is a spec and code state, not buyer text.
    1. No interval can be built (L4e): the mode is not recorded (not MODE_HYPOTHESIS or MODE_MEASUREMENT); the score or SE_test is not
       finite, or SE_test is zero or negative; in hypothesis mode the cut SE or the cut is not finite; the seated pair is not identified; the stop path is not recorded.
    2. The pair is not Deploy or CERT L11 (the CERT L12 pair, or no coverage row): L4d. When n_judges is given and is 1, the panel is
       one judge, whatever pair id the caller passed: no coverage row exists, so L4d (never L4a or L4b). An n_judges that is not an int
       of 1 or more counts as a pair that is not identified (L4e).
    3. Measurement mode, or a stop path that is not covered (anything but the stopping test or the 40-read limit), or hypothesis mode
       and abs(score - cut) more than 0.3 logit (0.3 included as near; see `gate_distance`): L4c, worded by mode.
    4. Otherwise Deploy gets L4a and CERT L11 gets L4b, but while N1 (the far-from-cut simulation check) is open (``n1_closed`` False, the default from
       N1_FAR_FROM_CUT_SIM_CONFIRMED) a step-4 result gets L4c in hypothesis wording.
    A finite SE_test of zero or less is a step-1 trigger ("SE_test not positive", internal code SE_TEST_NOT_POSITIVE): L4e, no raise.
    Returns {"line", "step", "triggers", "label", "text", "calibrated", "prints", "internal_codes"}."""
    if n1_closed is None:
        n1_closed = N1_FAR_FROM_CUT_SIM_CONFIRMED
    hyp = mode == MODE_HYPOTHESIS
    trig = []
    if not (mode == MODE_HYPOTHESIS or mode == MODE_MEASUREMENT):
        trig.append("mode unrecorded")
    if not _finite_number(theta):
        trig.append("score not finite")
    if not _finite_number(se_test):
        trig.append("SE_test not finite")
    elif se_test <= 0:
        trig.append("SE_test not positive")
    if hyp and not _finite_number(cut_se):
        trig.append("cut SE not finite (target set)")
    if not (isinstance(pair, str) and pair):
        trig.append("seated pair not identified")
    if n_judges is not None and (isinstance(n_judges, bool) or not isinstance(n_judges, int) or n_judges < 1):
        trig.append("seated pair not identified")
    if hyp and not _finite_number(cut):
        trig.append("cut not finite (hypothesis-test mode)")
    if not (isinstance(stop_path, str) and stop_path and stop_path != STOP_PATH_UNRECORDED):
        trig.append("stop path not recorded")
    if trig:
        return _log_internal(_line(LINE_L4E, 1, trig, None, None), se_test)
    one_judge = n_judges == 1
    if one_judge:
        pair = PAIR_NO_ROW
    if pair not in (PAIR_DEPLOY, PAIR_CERT_L11):
        return _line(LINE_L4D, 2, [], None, candidate_text(L4D_ONE_JUDGE_TEXT) if one_judge else L4D_TEXT)
    near = hyp and gate_distance(theta, cut) <= RANGE_GATE_LOGIT
    if not near or stop_path not in SIMULATED_STOP_RULES:      # not near also covers measurement mode (no target, no gate)
        if hyp:
            return _line(LINE_L4C, 3, [], RANGE_LABEL, L4C_HYPOTHESIS_TEXT)
        return _line(LINE_L4C, 3, [], RANGE_LABEL_MEASUREMENT, L4C_MEASUREMENT_TEXT)
    if n1_closed is not True:
        return _line(LINE_L4C, 4, [], RANGE_LABEL, L4C_HYPOTHESIS_TEXT)
    if pair == PAIR_DEPLOY:
        return _line(LINE_L4A, 4, [], RANGE_LABEL_DEPLOY, L4A_TEXT)
    return _line(LINE_L4B, 4, [], RANGE_LABEL_L11, L4B_TEXT)


def zone_of(level: int) -> str:
    """Where a location falls. cuts.order_of gives 7 below the scale and 13 above it."""
    if level in EXPLORATORY_LEVELS:
        return "exploratory (location and range only)"
    if level in STANDARD_LEVELS:
        return "standard-setting"
    return "below the scale (L8)" if level < 8 else "above the scale (L12)"


@dataclass(frozen=True)
class OpenRead(SQ.Read):
    """A read in the open edition: the judge, the item and the category. No spend fields."""
    item_id: str = ""


def decide_ladder(ladder: Sequence[int], cuts: Any, reads: Sequence[SQ.Read], stop_cfg: SQ.OneSidedStopConfig, est: Any,
                  z95: Optional[float] = None, *, estimate_at: Optional[Callable[[int], Any]] = None):
    """One read's Mode 1 decision. ``est`` carries theta, se_test, se_widened and finite. Returns (decision, record).

    ``cuts`` must be what cut_se.load_cut_se returns. decide_ladder re-runs the certification gate on it (require_cuts, through
    cut_se.cuts_not_certified): a hand-built object, or a copy with any cut, cut SE or status changed, raises LadderError
    CUT_SE_CERT_REQUIRED and no record is made.

    ``estimate_at(k)`` returns the estimate scored at cut L_k (estimator(k, log) in the loop). It is called once per ladder cut
    and its result is used for that cut only. When it is None every cut uses ``est`` (a replay of the one-estimate form; the
    record then says ``scored_per_cut`` False). ``est`` itself is the reading-level estimate and feeds the location and the
    range only. ``z95`` is accepted and ignored: the range is fixed (RANGE_K, RANGE_OFFSET_ALLOWANCE)."""
    require_cuts(cuts, ladder)       # the same certification gate as run_between: a forged or hand-built cuts object is refused here too
    ests = {k: (est if estimate_at is None else estimate_at(k)) for k in ladder}       # once per cut, in ladder order
    rows, decision, cleared, nxt = [], None, [], None
    for k in ladder:
        e = ests[k]
        std = float(cuts.lower(k))
        se_cut = cuts.se(k)
        if se_cut is None:
            raise LadderError(CUT_SE_REQUIRED, f"the cut at L{k} has no cut SE")
        se_c = None if e.se_test is None else combined_se(e.se_test, se_cut)
        d = SQ.decide_on_reads(e.theta, se_c, std, reads, stop_cfg, level=k, finite_estimate=e.finite,
                               se_test=se_c, se_widened=e.se_widened)
        rows.append({"level": k, "standard_logit": std, "cut_se": float(se_cut), "cut_status": cuts.status(k),
                     "claim_label": CSE.band_label(cuts, k),
                     "se_test": e.se_test, "se_combined": se_c, "outcome": d.outcome, "reason": d.reason, "z": d.z_stat,
                     "label": d.label})
        decision = d
        if d.outcome != SQ.ABOVE:
            nxt = (k, d.outcome)
            break
        cleared.append(k)
    highest = cleared[-1] if cleared else None
    boundary = float(stop_cfg.boundary_z)
    raw, per_cut = {}, []
    for k in ladder:
        e = ests[k]
        se_cut = float(cuts.se(k))
        raw[k], z_k, se_c = classify_cut(e.theta, e.se_test, float(cuts.lower(k)), se_cut, boundary)
        usable = z_k is not None
        per_cut.append({"level": k, "theta": e.theta if usable else None, "se_test": e.se_test if usable else None,
                        "cut": float(cuts.lower(k)), "cut_se": se_cut, "cut_status": cuts.status(k),
                        "claim_label": CSE.band_label(cuts, k), "se_combined": se_c, "z": z_k, "raw_claim": raw[k],
                        "range": None if not usable else range_interval(e.theta, e.se_test),
                        "note": None if usable else CUT_NO_ESTIMATE})
    claims, demoted = apply_order_guard(ladder, raw)
    for row in per_cut:
        row["z_claim_on_reads_in_hand"] = claims[row["level"]]
        row["claim"] = gate_claim(row["level"], rows)
    rec = {"hypothesis": HYPOTHESIS, "mode": stop_cfg.mode, "confidence": stop_cfg.confidence, "ladder": list(ladder),
           "se_rule": "combined: sqrt(SE_test^2 + se_cut^2) at each cut", "cleared_levels": cleared,
           "highest_cleared_level": highest,
           "highest_cleared_label": None if highest is None else CSE.band_label(cuts, highest),
           "cut_se_note": CSE.C2T_SENTENCE, "cut_se_cert": getattr(cuts, "cut_se_cert", None), "per_level": rows, "scored_per_cut": estimate_at is not None, "per_cut": per_cut,
           "order_guard_demoted": demoted,
           "claim_rule": "claim: gated by the walk (NOT_REACHED if the walk did not reach the cut; else the walk's stop decision, "
                         "with its read, judge, look, backstop and cap minimums); z_claim_on_reads_in_hand: the z rule on the reads "
                         "in hand, after the cut-order guard, not a claim",
           "theta": est.theta, "se_test": est.se_test,
           "se_widened": est.se_widened, "next_level": None, "next_level_status": None}
    if nxt is not None:
        rec["next_level"] = nxt[0]
        rec["next_level_status"] = {SQ.NOT_SHOWN: SQ.NOT_SHOWN_WORDING, SQ.NOT_DECIDED_YET: NEXT_NOT_DECIDED,
                                    SQ.CONTINUE: NEXT_STILL_READING}[nxt[1]]
    if est.finite and est.theta is not None and est.se_test is not None and math.isfinite(est.se_test):
        loc = cuts.order_of(est.theta)
        rec.update(location_level=loc, location_zone=zone_of(loc))
        w = range_interval(est.theta, est.se_test)
        if w is not None:
            lo_lv, hi_lv = cuts.order_of(w["low"]), cuts.order_of(w["high"])
            rec["range"] = dict(w, levels=[lo_lv, hi_lv],
                                note="theta +/- 2.3 x sqrt(SE_test^2 + 0.715^2): a range, not a credential; the label and coverage sentence come from range_line")
            rec["range_consistent_with_claim"] = nxt is None or lo_lv < nxt[0]
            rec["range_levels"] = [lo_lv, hi_lv]
            rec["widened_se_interval"] = dict(w)          # the same interval, kept under its old key
    return decision, rec


def e_finite(x: Any) -> bool:
    return x is not None and not isinstance(x, bool) and math.isfinite(float(x))


OPEN_PACK_TOP_CLAIM_LEVEL = 11             # the open pack makes level claims at L10 and L11 only; L12 is not covered
CLAIM_LEVEL_NOT_COVERED = "CLAIM_LEVEL_NOT_COVERED"


def claim_ladder(ladder: Sequence[int], level: Any) -> tuple:
    """The cuts an order at level may be tested at: no cut above the order's own level (an L10 order is never tested at, and never
    claims, L11 or L12), and none above OPEN_PACK_TOP_CLAIM_LEVEL. An order above that level is refused (CLAIM_LEVEL_NOT_COVERED); an
    order with no cut at or below its level is refused (MEASURE_CONFIG_INVALID)."""
    if isinstance(level, bool) or not isinstance(level, int):
        raise LadderError(CONFIG_INVALID, "the order's level must be an int")
    if level > OPEN_PACK_TOP_CLAIM_LEVEL:
        raise LadderError(CLAIM_LEVEL_NOT_COVERED, f"L{level} is not covered by the open pack: no level claim is made for an order at L{level}")
    kept = tuple(k for k in ladder if k <= level)
    if not kept:
        raise LadderError(CONFIG_INVALID, f"the ladder has no cut at or below the order's level L{level}")
    return kept


#: The open pack's stop config: a file in this tree, pinned by sha256, loaded by open_pack_stop_config. It is a separate file from XLNC's
#: stop config of record (its values differ only in min_distinct_judges 1 and certified_levels [10, 11]; for publication some names and label strings were reworded; see data/stop_config/).
OPEN_PACK_STOP_CONFIG_PARTS = ("data", "stop_config", "open_pack_r1.json")
OPEN_PACK_STOP_CONFIG_SHA256 = "de8385f9e13f34767b5c8a02b5f50ac231f13da908b3c0cf47a8b8010050d297"
OPEN_PACK_STOP_CONFIG_CHANGED = "OPEN_PACK_STOP_CONFIG_CHANGED"


def open_pack_stop_config(mode: str = SQ.MODE_FULL, *, path: Any = None) -> SQ.OneSidedStopConfig:
    """The stop config of the open pack, loaded from disk (never built in memory). path defaults to the file in this tree. The file's
    sha256 must equal OPEN_PACK_STOP_CONFIG_SHA256, else LadderError OPEN_PACK_STOP_CONFIG_CHANGED. mode is "fast" or "full"."""
    from pathlib import Path
    import hashlib
    p = Path(path) if path is not None else Path(__file__).resolve().parents[2].joinpath(*OPEN_PACK_STOP_CONFIG_PARTS)
    if hashlib.sha256(p.read_bytes()).hexdigest() != OPEN_PACK_STOP_CONFIG_SHA256:
        raise LadderError(OPEN_PACK_STOP_CONFIG_CHANGED, "the open pack's stop config file differs from the pinned sha256")
    return SQ.load_stop_config(p, mode)


def run_between(ladder: Sequence[int], cuts: Any, stop_cfg: Optional[SQ.OneSidedStopConfig], *, level: int,
                next_item: Callable[[int, Sequence[OpenRead]], Optional[str]],
                read_one: Callable[[str], OpenRead], estimator: Callable[[int, Sequence[OpenRead]], Any],
                z95: Optional[float] = None,
                estimator_at_cut: Optional[Callable[[int, Sequence[OpenRead]], Any]] = None) -> dict:
    """The open-edition driver: read, estimate, decide, until the stop. No spend, failover or live judge; the read
    source, estimator and item order are handed in. The read cap is stop_cfg.max_reads. REFUSES while the panel offset hold is on.
    The ladder is clipped to the cuts at or below the order's level and at or below L11 (claim_ladder): an L10 order returns an L10 result
    at most, an L11 order an L11 result at most, and an L12 order is refused.
    Each cut L_k is scored by estimator(k, reads), once per cut; ``estimator_at_cut`` overrides that call when given.
    stop_cfg None loads the open pack's own stop config from disk (open_pack_stop_config, Full mode): this is the line that selects it.
    When fewer than 2 distinct judges were read at the stop, the output carries stop_sentence (the sealed in-scope, out-of-scope or
    no-scored-read sentence, chosen by one_judge_stop_sentence from the judge id, the level, the stop mode, the config in use and the stop
    reason: only a stop by the stopping test after at least 4 scored reads, or at the read cap, can be in scope) and
    stop_status: IN_SIMULATION_STUDY_SCOPE inside the study's scope, UNCERTIFIED_ONE_JUDGE_STOP outside it (a run with no scored read
    included); with exactly one distinct judge it also carries one_judge: the L4d range line
    (theta +/- 2 x SE_test, no coverage figure) and the severity note. All wording goes through candidate_text."""
    stop_cfg_given = stop_cfg
    if stop_cfg is None:
        stop_cfg = open_pack_stop_config(SQ.MODE_FULL)
    ladder = tuple(ladder)
    check_ladder(True, ladder, STANDARD_LEVELS)       # the open edition's ladder is L10 to L12 only
    require_cuts(cuts, ladder)
    ladder = claim_ladder(ladder, level)       # an order claims no level above its own, and none above L11
    require_results_released()
    reads: list = []
    rec: Optional[dict] = None
    while True:
        item = next_item(level, reads)
        if item is None:
            n, dj = SQ.scoreable_counts(reads)
            d = SQ.StopDecision(SQ.NOT_DECIDED_YET, ITEMS_EXHAUSTED, None, float(stop_cfg.boundary_z), stop_cfg.mode, n,
                                stop_cfg.label_at(level, dj))
            if rec is not None:
                rec["next_level_status"] = NEXT_NOT_DECIDED
            break
        reads.append(read_one(item))
        est = estimator(level, reads)
        score_cut = estimator if estimator_at_cut is None else estimator_at_cut
        at_cut = lambda k, _r=tuple(reads): score_cut(k, list(_r))
        d, rec = decide_ladder(ladder, cuts, reads, stop_cfg, est, z95, estimate_at=at_cut)
        if d.stopped:
            break
    out = {"decision": public_decision_view(d.to_dict()), "ladder": public_ladder_view(rec), "reads": len(reads)}
    _scoreable, distinct = SQ.scoreable_counts(reads)
    if reads and distinct < 2:
        shipped_full = stop_config_is_shipped_full(stop_cfg_given)
        out["stop_sentence"] = one_judge_stop_sentence(reads, level, stop_cfg.mode, shipped_full=shipped_full, reason=d.reason)
        if stop_in_study_scope(reads, level, stop_cfg.mode, shipped_full=shipped_full, reason=d.reason):
            out["stop_status"] = ONE_JUDGE_STOP_STATUS_IN_SCOPE
        else:
            out["stop_status"] = ONE_JUDGE_STOP_STATUS      # outside the study's scope, and for a run with no scored read
    if reads and distinct == 1:
        line = range_line(MODE_HYPOTHESIS, est.theta, est.se_test, float(cuts.se(level)), float(cuts.lower(level)), PAIR_NO_ROW,
                          stop_path_from_engine(d.to_dict().get("reason"), stop_cfg.max_reads), n_judges=1)
        out["one_judge"] = {"line": line["line"], "text": line["text"], "range": range_numbers(line["line"], est.theta, est.se_test),
                            "severity_note": candidate_text(ONE_JUDGE_SEVERITY_NOTE)}
    return out


#: Condition C4 of the Mode 1 multi-cut stop certificate (CERT.md section 6): the internal z-rule fields. They stay in the
#: internal record of decide_ladder and never leave in the public output of run_between.
INTERNAL_PER_CUT_KEYS = ("raw_claim", "z_claim_on_reads_in_hand")
#: Condition C4 as this code applies it, in a wider scope than the z-rule fields above: in the public output no key
#: other than highest_cleared_level and claim carries a level verdict word, and no key carries a z-rule result.
#: Dropped from the public copy: claim_rule (names NOT_REACHED and the z rule), next_level_status (the next level's walk
#: status, which can be the NOT_SHOWN wording); and each per_level row drops ``outcome`` (the walk's stop outcome at that cut).
INTERNAL_LADDER_KEYS = ("claim_rule", "next_level_status")
INTERNAL_PER_LEVEL_KEYS = ("outcome",)
#: The decision dict (decision.to_dict()) drops its stop outcome and wording from the public copy.
INTERNAL_DECISION_KEYS = ("outcome", "wording")


def public_ladder_view(rec: Optional[dict]) -> Optional[dict]:
    """A copy of a ladder record for the public output, without the internal fields: each per_cut row without
    ``raw_claim`` and ``z_claim_on_reads_in_hand``; each per_level row without ``outcome``; and without ``claim_rule`` and
    ``next_level_status``. highest_cleared_level and the walk-gated ``claim`` are unchanged. The input is not changed."""
    if rec is None:
        return None
    out = {k: v for k, v in rec.items() if k not in INTERNAL_LADDER_KEYS}
    out["per_cut"] = [{k: v for k, v in row.items() if k not in INTERNAL_PER_CUT_KEYS} for row in rec["per_cut"]]
    if "per_level" in rec:
        out["per_level"] = [{k: v for k, v in row.items() if k not in INTERNAL_PER_LEVEL_KEYS} for row in rec["per_level"]]
    return out


def public_decision_view(decision: dict) -> dict:
    """A copy of the decision dict for the public output, without ``outcome`` and ``wording``. Not changed input."""
    return {k: v for k, v in decision.items() if k not in INTERNAL_DECISION_KEYS}


__all__ = ["HYPOTHESIS", "LadderError", "check_ladder", "require_cuts", "require_results_released", "combined_se", "zone_of",
           "classify_cut", "apply_order_guard", "gate_claim", "CLAIM_ABOVE", "CLAIM_NOT_SHOWN", "CLAIM_OPEN", "CLAIM_NOT_REACHED",
           "OpenRead", "decide_ladder", "run_between", "range_interval", "range_interval_k2", "range_line", "RANGE_K", "NEXT_NOT_DECIDED", "SHOWN_LEVELS", "EXPLORATORY_LEVELS",
           "STANDARD_LEVELS", "HOLD_FIX_LANDED", "MODE1_HELD", "CUT_SE_CERT_REQUIRED", "OPEN_PACK_TOP_CLAIM_LEVEL", "CLAIM_LEVEL_NOT_COVERED", "claim_ladder"]


# ---------------------------------------------------------------------------------------------------------------
# Range label additions: the internal range log, pair and stop-path mapping,
# range numbers by line, and the stop fields of the buyer payload. Nothing here prints by itself and no serializer exists yet.

#: The internal range log: the internal code SE_TEST_NOT_POSITIVE goes to this in-process log only.
#: It is never buyer text. Each entry is {"code", "se_test"}. A caller that keeps run records may copy or clear it.
INTERNAL_RANGE_LOG: list = []

#: The buyer-page sentence printed in place of the score and the standard error when no score is usable.
NO_SCORE_SENTENCE = "No score could be computed from the reads taken."

#: Pair mapping. The pair is the unordered set of the two judge ids that produced the final estimate,
#: as served. Ids are engine ids from the route file of the judge pool.
PAIR_JUDGE_SETS = {
    frozenset(("mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash")): PAIR_DEPLOY,
}
# This release lists the Deploy pair only. The cert_l11 and cert_l12 rows have no judge ids here, so no served pair maps to them; tests that
# exercise those rows patch this table in memory with made-up ids.

#: Stop-path names. Only STOP_RULE_STOPPING_TEST and STOP_RULE_READ_LIMIT are covered.
STOP_PATH_READ_LIMIT_OTHER = "read_limit_other"
STOP_PATH_SE_BACKSTOP = "se_backstop"
STOP_PATH_PRECISION_TARGET = "precision_target"
STOP_PATH_DOLLAR_LIMIT = "dollar_limit"
STOP_PATH_POOL_EXHAUSTION = "pool_exhaustion"
STOP_PATH_FAILOVER_OTHER_PAIR = "failover_other_pair"
STOP_PATH_HALT = "halt"
READ_LIMIT_COVERED_MAX_READS = 40
_ENGINE_DOLLAR_LIMITS = ("COST_STOP_REACHED", "COST_STOP_MEASUREMENT", "COST_STOP_RUN", "COST_STOP_KEY", "STOPPED_AT_COST_LIMIT")
_ENGINE_HALTS = ("LANE_UNAVAILABLE", "ITEMS_EXHAUSTED", "TRANSPORT_ERROR", "HOLD_NO_ELIGIBLE_JUDGE",
                 "BACKSTOP_SE_TEST_INVALID", "ORDER_PAUSED_ONE_SEAT")


def _log_internal(result: dict, se_test: Any) -> dict:
    for code in result.get("internal_codes", ()):
        INTERNAL_RANGE_LOG.append({"code": code, "se_test": se_test})
    return result


def pair_id_from_judges(served_judge_ids: Any, asked_judge_ids: Any = None) -> Optional[str]:
    """The pair id for `range_line` from the judge ids that produced the final estimate, as served.
    Returns None when the panel cannot be identified (no ids, or an unusable id): L4e. Exactly one distinct id gives no_row (L4d):
    no coverage row exists for a one-judge panel. An exact set match of two
    distinct ids picks deploy, cert_l11 or cert_l12. Three or more distinct ids, and any other set, give no_row (L4d).
    When ``asked_judge_ids`` is given and the served set differs from it (a remap, or a deprecated model answered by
    another model), the result is no_row."""
    if served_judge_ids is None or isinstance(served_judge_ids, (str, bytes)):
        return None
    try:
        served = list(served_judge_ids)
    except TypeError:
        return None
    if not served or any(not (isinstance(j, str) and j) for j in served):
        return None
    distinct = frozenset(served)
    if len(distinct) == 1:
        return PAIR_NO_ROW         # one distinct judge served: no coverage row exists for a one-judge panel (L4d)
    if asked_judge_ids is not None:
        try:
            asked = frozenset(asked_judge_ids)
        except TypeError:
            return PAIR_NO_ROW
        if asked != distinct:
            return PAIR_NO_ROW
    if len(distinct) > 2:
        return PAIR_NO_ROW
    return PAIR_JUDGE_SETS.get(distinct, PAIR_NO_ROW)


def stop_path_from_engine(reason: Any, max_reads: Any = None, *, failover_to_other_pair: bool = False) -> Optional[str]:
    """The stop-path name for `range_line` from the engine end signal.
    REASON_ONE_SIDED -> stopping_test. REASON_READ_CAP -> read_limit_40 only when max_reads == 40, else read_limit_other.
    A failover after which the judges on the final estimate differ from the starting pair -> failover_other_pair, which
    takes priority over the final reason. None or "" -> None (not recorded: L4e). Every other recorded end is not covered."""
    if failover_to_other_pair is True:
        return STOP_PATH_FAILOVER_OTHER_PAIR
    if reason is None or reason == "":
        return None
    if not isinstance(reason, str):
        return STOP_PATH_HALT
    if reason == SQ.REASON_ONE_SIDED:
        return STOP_RULE_STOPPING_TEST
    if reason == SQ.REASON_READ_CAP:
        if isinstance(max_reads, int) and not isinstance(max_reads, bool) and max_reads == READ_LIMIT_COVERED_MAX_READS:
            return STOP_RULE_READ_LIMIT
        return STOP_PATH_READ_LIMIT_OTHER
    if reason == SQ.REASON_SE_BACKSTOP:
        return STOP_PATH_SE_BACKSTOP
    if reason == "SE_TARGET_MET":
        return STOP_PATH_PRECISION_TARGET
    if reason in _ENGINE_DOLLAR_LIMITS:
        return STOP_PATH_DOLLAR_LIMIT
    if reason == "POOL_EXHAUSTED":
        return STOP_PATH_POOL_EXHAUSTION
    if reason in _ENGINE_HALTS:
        return STOP_PATH_HALT
    return STOP_PATH_HALT


def range_numbers(line: str, theta: Optional[float], se_test: Optional[float], label: Optional[str] = None) -> Optional[dict]:
    """The numbers printed with a range line. L4a, L4b and L4c: `range_interval` (k = 2.3 with the 0.715 allowance).
    L4d: `range_interval_k2` (k = 2 on SE_test), never a copy of the internal record range. L4e: None (no range prints)."""
    if line == LINE_L4D:
        return range_interval_k2(theta, se_test)
    if line in (LINE_L4A, LINE_L4B, LINE_L4C):
        return range_interval(theta, se_test, label if label is not None else RANGE_LABEL)
    return None


def page_score_fields(theta: Any, se_test: Any) -> dict:
    """This corrects an earlier rule: when the score is not finite, or SE_test is not finite, or SE_test is zero
    or less, the page prints NO_SCORE_SENTENCE in place of the score and the standard error, and the score is not
    printed alone. Otherwise the score and the standard error print. Returns {"score", "se", "sentence"}."""
    usable = _finite_number(theta) and _finite_number(se_test) and se_test > 0
    if not usable:
        return {"score": None, "se": None, "sentence": NO_SCORE_SENTENCE}
    return {"score": float(theta), "se": float(se_test), "sentence": None}


# ---- the stop fields of the buyer payload (the STOP REASON part of the buyer-page format spec) ----
STOP_SENTENCE_PRECISION = "Stopped because: the standard error reached the precision target (<SE_TEST> at or below <SE_TARGET> logit)."
STOP_SENTENCE_DOLLAR = "Stopped because: the dollar budget was reached (US$<USD_USED> of US$<USD_LIMIT>)."
STOP_SENTENCE_TOKEN_BUDGET = "Stopped because: the token budget was reached (<TOKENS_USED> of <TOKEN_LIMIT> tokens)."
STOP_SENTENCE_READ_LIMIT = "Stopped because: the read limit was reached (<N_READS> of <READ_LIMIT> reads)."
STOP_SENTENCE_TIME = "Stopped because: the time limit was reached (<ELAPSED> of <TIME_LIMIT>)."
STOP_SENTENCE_OWN_COST_LIMIT = "This run stopped at our cost limit after <N_READS> reads by <N_JUDGES> judges."
STOP_SENTENCE_STOPPING_TEST = "Stopped because: the stopping test reached a decision at the target"
BUYER_STOP_FIELDS = ("mode", "target", "stop_reason_sentence", "constraint_name", "constraint_value", "amount_used",
                     "usd_used", "tokens_used", "n_reads", "n_judges", "elapsed")
_SENTENCE_PATHS = (STOP_PATH_PRECISION_TARGET, STOP_PATH_DOLLAR_LIMIT, "token_limit", STOP_RULE_READ_LIMIT,
                   STOP_PATH_READ_LIMIT_OTHER, "time_limit", STOP_RULE_STOPPING_TEST)


#: NUMBER FORMAT HOOK (a serializer item). No formatter is applied here: values print as
#: given. The serializer must format them: dollars with 2 decimals, read and token counts as whole numbers, SE values as
#: the page prints them elsewhere (0.30, 0.715), elapsed as recorded. Replace the body of this hook there.
def format_stop_value(kind: str, value: Any) -> Any:
    """kind is one of dollar, count, se, elapsed, other. Returns value unchanged (hook only)."""
    return value


def _num_text(x: Any, kind: str = "other") -> Optional[str]:
    if isinstance(x, bool) or x is None:
        return None
    x = format_stop_value(kind, x)
    if isinstance(x, (int, float)):
        return repr(x) if isinstance(x, float) else str(x)
    if isinstance(x, str) and x:
        return x
    return None


def buyer_stop_fields(mode: Any, stop_path: Any, *, target: Any = None, buyer_limits: Optional[Mapping[str, Any]] = None,
                      run_limits: Optional[Mapping[str, Any]] = None,
                      se_test: Any = None, se_target: Any = None, usd_used: Any = None, tokens_used: Any = None,
                      n_reads: Any = None, n_judges: Any = None, elapsed: Any = None) -> dict:
    """The stop fields of the buyer payload, named as the lower-case placeholders of the format spec:
    mode, target, stop_reason_sentence, constraint_name, constraint_value, amount_used, usd_used, tokens_used, n_reads,
    n_judges, elapsed; plus the internal-only stop_path, which feeds `range_line` and never prints.
    ``buyer_limits`` holds only limits the buyer set, keyed dollar_limit, token_limit, read_limit, time_limit: a limit the
    buyer did not set is not printed as a limit. ``run_limits`` holds the limit value the run actually
    had for each limit, keyed the same way (the system limit when the buyer set none); it fills the stop sentence.
    amount_used is the amount used of the limit the run stopped at, at the end; for the precision target it is the final
    SE_test; for the stopping test it stays empty. Returns {"fields", "internal": {"stop_path"},
    "refused", "why"}. refused True means the row is not served (a stop reason that cannot be filled is refused)."""
    limits = dict(buyer_limits or {})
    actual = dict(run_limits or {})
    f = {"mode": None, "target": None, "stop_reason_sentence": None, "constraint_name": None, "constraint_value": None,
         "amount_used": None, "usd_used": None, "tokens_used": tokens_used, "n_reads": n_reads, "n_judges": n_judges,
         "elapsed": elapsed}
    # usd_used stays empty (None) until a buyer-metered source exists; the usd_used argument is never read.
    # dollar_limit in buyer_limits is ignored until the engine cost-stop path separates our cost from a buyer dollar budget.
    limits.pop("dollar_limit", None)
    # The Resources used line carries no dollar figure.
    resources = {"tokens_used": tokens_used, "n_reads": n_reads, "n_judges": n_judges, "elapsed": elapsed}
    out = {"fields": f, "internal": {"stop_path": stop_path}, "resources": resources, "refused": False, "why": None,
           }

    def refuse(why: str) -> dict:
        out["refused"] = True
        out["why"] = why
        return out

    if mode == MODE_HYPOTHESIS:
        if target is None or target == "":
            return refuse("hypothesis-test mode without a target")
        f["mode"], f["target"] = MODE_HYPOTHESIS, target
    elif mode == MODE_MEASUREMENT:
        f["mode"] = MODE_MEASUREMENT          # target stays None in measurement mode
    else:
        return refuse("mode not recorded")
    if not (isinstance(stop_path, str) and stop_path) or stop_path == STOP_PATH_UNRECORDED:
        return refuse("stop path not recorded")
    if stop_path not in _SENTENCE_PATHS:
        return refuse("no buyer sentence exists for this end")
    if stop_path == STOP_RULE_STOPPING_TEST:
        if mode != MODE_HYPOTHESIS:
            return refuse("stopping test in measurement mode is inconsistent")
        f["stop_reason_sentence"] = STOP_SENTENCE_STOPPING_TEST
        return out

    def fill(template: str, pairs: dict) -> Optional[str]:
        s = template
        for k, v in pairs.items():
            t = _num_text(v[1], v[0]) if isinstance(v, tuple) else _num_text(v)
            if t is None:
                return None
            s = s.replace(k, t)
        return s

    limit_value = None
    if stop_path == STOP_PATH_PRECISION_TARGET:
        s = fill(STOP_SENTENCE_PRECISION, {"<SE_TEST>": ("se", se_test), "<SE_TARGET>": ("se", se_target)})
        name, key, used = "precision target", None, se_test
    elif stop_path == STOP_PATH_DOLLAR_LIMIT:
        # Our own cost limit ended the run: STOP_SENTENCE_OWN_COST_LIMIT, word for word. No dollar figure prints.
        s = fill(STOP_SENTENCE_OWN_COST_LIMIT, {"<N_READS>": ("count", n_reads), "<N_JUDGES>": ("count", n_judges)})
        if s is None:
            return refuse("n_reads or n_judges is missing for the cost-limit sentence")
        f["stop_reason_sentence"] = s
        return out
    elif stop_path == "token_limit":
        limit_value = limits["token_limit"] if "token_limit" in limits else actual.get("token_limit")
        s = fill(STOP_SENTENCE_TOKEN_BUDGET, {"<TOKENS_USED>": ("count", tokens_used), "<TOKEN_LIMIT>": ("count", limit_value)})
        name, key, used = "token budget", "token_limit", tokens_used
    elif stop_path in (STOP_RULE_READ_LIMIT, STOP_PATH_READ_LIMIT_OTHER):
        limit_value = limits["read_limit"] if "read_limit" in limits else actual.get("read_limit")
        s = fill(STOP_SENTENCE_READ_LIMIT, {"<N_READS>": ("count", n_reads), "<READ_LIMIT>": ("count", limit_value)})
        name, key, used = "read limit", "read_limit", n_reads
    else:
        limit_value = limits["time_limit"] if "time_limit" in limits else actual.get("time_limit")
        s = fill(STOP_SENTENCE_TIME, {"<ELAPSED>": ("elapsed", elapsed), "<TIME_LIMIT>": ("elapsed", limit_value)})
        name, key, used = "time limit", "time_limit", elapsed
    if key is not None and _num_text(limit_value) is None:
        return refuse("the limit value the run had is not known")
    if s is None:
        return refuse("a value of the stop sentence is missing")
    f["stop_reason_sentence"] = s
    if stop_path == STOP_PATH_PRECISION_TARGET:
        f["amount_used"] = se_test      # the final SE_test; the precision target is a goal, not a limit
    if key is not None and key in limits:      # Limit set and Used print only when the buyer set that limit
        f["constraint_name"], f["constraint_value"], f["amount_used"] = name, limits[key], used
    return out
