"""Same-panel A/B comparison of two targets scored by the same seats at the same level.

Pure standard library. compare_document(order) never raises for a refusal.

Model. A seat location is theta_hat = theta + b + e, b = -sum_i w_i c_i the shared seat calibration error of the
panel, e the rating (engine) error. delta = theta_A - theta_B. The seat part of delta is -sum_i (w_A,i - w_B,i) c_i,
which is exactly 0 when the weights match and otherwise has variance

    sum_i (w_A,i - w_B,i)^2 s_i^2 + sum_{i != j} (w_A,i - w_B,i)(w_A,j - w_B,j) rho_ij s_i s_j

with rho_ij = rho_cal of the level between two estimated seats and 0 for a pair with a FIXED_ROW seat.

- weights_policy default "propagate_difference": the residual seat term above is added when weights differ.
  "strict_weights" is an explicit opt-in that refuses WEIGHTS_MISMATCH when any weight differs.
- engine term: the corrected engine variance of each text by default (repeat-call rho_w and judge
  residual rho_b), recomputed from the result's judges (information, n_ratings, family_group). "independence"
  is an explicit opt-in that uses the result's se_engine.
- ratings_are of each text (repeat_calls or distinct_items, as in a seat order) sets rho_w. It comes from the run
  record, when the text is given as one, or from the comparison order. A seat_result.v1 does not say it, so with no
  value repeat calls are assumed and the output says so.
- rho_cal is a table typed into the order or passed by the caller; otherwise the rho_cal_by_level field of the pack
  that resolve_pack finds for the calibration_version of the results. rho_cal_source says which: caller or pack.
  No value for the level -> RHO_CAL_MISSING, never 0.
- disclosure cites the measured judge-by-text dependence rho_e.
"""
from __future__ import annotations

import json
import math
from typing import Callable, Mapping, Optional

from aim.deploy import rho_cal_se as rc
from aim.deploy import run_record as rr

ORDER_SCHEMA = "aim.deploy.same_panel_comparison_order.v1"
RESULT_SCHEMA = "aim.deploy.same_panel_comparison.v1"
Z95 = 1.959963984540054
WEIGHT_TOL = 1e-9
EXIT_REFUSED = 3

# Local-dependence parameters of the seat scorer (seat_scoring.py).
RHO_W_REPEAT_CALLS = 0.974
RHO_B_CROSS_FAMILY = {8: 0.251, 9: 0.326, 10: 0.146, 11: 0.061, 12: 0.337}
RHO_B_SAME_FAMILY = 0.295

REPEAT_CALLS, DISTINCT_ITEMS = "repeat_calls", "distinct_items"
ASSUMED = "assumed"

WEIGHTS_PROPAGATE = "propagate_difference"
WEIGHTS_STRICT = "strict_weights"
ENGINE_CORRECTED = "pr2_corrected"
ENGINE_INDEPENDENCE = "independence"

REFUSALS = {
    "ORDER_MALFORMED": "COMPARE_ORDER_MALFORMED: the comparison order is not a valid %s document." % ORDER_SCHEMA,
    "RESULT_NOT_SCORED": "RESULT_NOT_SCORED: a result in the comparison is a refusal or is not scored.",
    "LEVEL_MISMATCH": "LEVEL_MISMATCH: A and B were not scored at the same level.",
    "RELEASE_MISMATCH": "RELEASE_MISMATCH: A and B were not scored under the same calibration release.",
    "PANEL_SEATS_MISMATCH": "PANEL_SEATS_MISMATCH: A and B were not scored by the same set of seats.",
    "SEAT_VALUES_MISMATCH": "SEAT_VALUES_MISMATCH: a seat has a different seat SE, role or family group in A and B.",
    "WEIGHTS_MISMATCH": "WEIGHTS_MISMATCH: a seat has a different weight in A and B (strict_weights was asked).",
    "ENGINE_INPUT_MISSING": "ENGINE_INPUT_MISSING: a result lacks the judge information needed for the corrected engine standard error.",
    "RHO_CAL_MISSING": "RHO_CAL_MISSING: no rho_cal is recorded for this level, and the residual seat term needs it.",
    "PACK_NOT_AVAILABLE": "PACK_NOT_AVAILABLE: the calibration pack of these results is not installed here, or it cannot "
                          "be read. Install that pack, or state a rho_cal table in the comparison order.",
    "RATINGS_ARE_MISMATCH": "RATINGS_ARE_MISMATCH: the comparison order and a run record state different ratings_are. "
                            "Score the ratings again with the right declaration.",
    "RECORD_CHANGED": "RECORD_CHANGED: record_sha256 of a run record does not match; the record was changed after it "
                      "was written.",
}

RHO_E_SOURCE = "measured judge-pair residual correlation, Dec 22, 2026"
DISCLOSURES = (
    "A and B use the same seats, level and calibration release. When every seat has the same weight in A and B, the "
    "shared seat severity error cancels exactly in the difference. When weights differ, the residual seat-error "
    "difference is added (weights policy propagate_difference, the default) unless strict_weights is asked.",
    "The engine part of each text is the corrected engine standard error by default, which accounts for "
    "repeat calls of one prompt and residual dependence between judges.",
    "Texts are treated as independent of each other; this is not measured.",
    "Judge-by-text dependence is measured: pooled rho_e = 0.643, 95% CI [0.502, 0.752]; the Mode 1 "
    "stop rule stays uncertified. Cross-family judge-pair dependence: mean -0.116, 95% CI [-0.294, 0.072]. Source: "
    + RHO_E_SOURCE + ".",
    "Judge-by-text effects do not cancel between two different targets unless they are the same for both.",
    rc.SAME_FAMILY_DISCLOSURE,
    "This comparison makes no level claim and is not a credential.",
)


class CompareRefused(ValueError):
    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(REFUSALS[code] + (" " + detail if detail else ""))


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def rho_b_for(level: int, family_a: str, family_b: str) -> float:
    cross = RHO_B_CROSS_FAMILY[level]
    if family_a == family_b:
        return max(RHO_B_SAME_FAMILY, cross)
    return cross


def corrected_engine_variance(level: int, judges: list, ratings_are: str = REPEAT_CALLS) -> float:
    """Corrected engine variance of the seat scorer, from a result's judges."""
    rho_w = 0.0 if ratings_are == DISTINCT_ITEMS else RHO_W_REPEAT_CALLS
    info, counts, fam = {}, {}, {}
    for j in judges:
        if not _num(j.get("information")) or j["information"] <= 0 or type(j.get("n_ratings")) is not int or j["n_ratings"] < 1:
            raise CompareRefused("ENGINE_INPUT_MISSING", str(j.get("identity")))
        info[j["identity"]] = float(j["information"])
        counts[j["identity"]] = j["n_ratings"]
        fam[j["identity"]] = j.get("family_group", "")
    ids = list(info)
    total = sum(info[i] for i in ids)
    var = 0.0
    for i in ids:
        var += info[i] * (1.0 + (counts[i] - 1) * rho_w)
    for a_i, i in enumerate(ids):
        for j in ids[a_i + 1:]:
            var += 2.0 * rho_b_for(level, fam[i], fam[j]) * math.sqrt(counts[i] * info[i]) * math.sqrt(counts[j] * info[j])
    return var / (total * total)


def _panel_of(result: Mapping, side: str) -> dict:
    if not isinstance(result, Mapping) or result.get("scored") is not True or result.get("refusal") is not None:
        raise CompareRefused("RESULT_NOT_SCORED", side)
    for key in ("location", "se_engine", "level_named_by_caller", "calibration_version"):
        if key not in result:
            raise CompareRefused("ORDER_MALFORMED", "%s lacks %s" % (side, key))
    if not _num(result["location"]) or not _num(result["se_engine"]) or result["se_engine"] < 0:
        raise CompareRefused("ORDER_MALFORMED", "%s location or se_engine" % side)
    judges = result.get("judges")
    if not isinstance(judges, list) or not judges:
        raise CompareRefused("ORDER_MALFORMED", "%s judges" % side)
    panel = {}
    for j in judges:
        try:
            panel[j["identity"]] = {"identity": j["identity"], "weight": float(j["weight"]),
                                    "seat_se": float(j["seat_se"]), "role": j.get("role", ""),
                                    "family_group": j.get("family_group", ""),
                                    "information": j.get("information"), "n_ratings": j.get("n_ratings")}
        except (KeyError, TypeError, ValueError):
            raise CompareRefused("ORDER_MALFORMED", "%s judge entry" % side)
    try:
        rc.check_judges(list(panel.values()))
    except rc.SeatInputInvalid as e:
        raise CompareRefused("ORDER_MALFORMED", "%s: %s" % (side, e))
    return panel


def _texts(side_doc, side: str) -> list:
    texts = side_doc["texts"] if isinstance(side_doc, Mapping) and "texts" in side_doc else [side_doc]
    if not isinstance(texts, list) or not texts:
        raise CompareRefused("ORDER_MALFORMED", "%s has no texts" % side)
    return texts


def _stated_ratings_are(order: Mapping) -> dict:
    """The optional ratings_are of the comparison order: {"a": value, "b": value}, either side may be absent."""
    stated = order.get("ratings_are", {})
    if not isinstance(stated, Mapping) or not set(stated) <= {"a", "b"} \
            or any(v not in (REPEAT_CALLS, DISTINCT_ITEMS) for v in stated.values()):
        raise CompareRefused("ORDER_MALFORMED", 'ratings_are must be an object with "a", "b" or both, each '
                             "%s or %s." % (REPEAT_CALLS, DISTINCT_ITEMS))
    return dict(stated)


def _open_text(text, side: str, stated: Optional[str]) -> tuple:
    """(result, {"value", "source"} of its ratings_are, ratings_source or None) of one text: a result, a run record, or
    the {"ratings_source", "seat_result"} object that the Seat Scorer page of the local app copies and saves.

    A record that did not declare ratings_are was scored as repeat calls, so its value counts as assumed."""
    value, source, ratings_source = None, None, None
    if isinstance(text, Mapping) and text.get("schema") == rr.SCHEMA:
        if text.get(rr.DIGEST_KEY) != rr.record_digest(text):
            raise CompareRefused("RECORD_CHANGED", side)
        value, ratings_source = text.get("ratings_are"), text.get("ratings_source")
        source = "record" if text.get("ratings_are_declared") is True else ASSUMED
        if ratings_source not in rr.RATINGS_SOURCES:
            raise CompareRefused("ORDER_MALFORMED", "%s record ratings_source" % side)
        text = text.get("result")
    elif isinstance(text, Mapping) and "seat_result" in text:
        ratings_source, text = text.get("ratings_source"), text["seat_result"]
        if ratings_source not in rr.RATINGS_SOURCES:
            raise CompareRefused("ORDER_MALFORMED", "%s ratings_source beside seat_result" % side)
    elif isinstance(text, Mapping) and "ratings_are" in text:
        value, source = text["ratings_are"], "result"
    if value is not None and value not in (REPEAT_CALLS, DISTINCT_ITEMS):
        raise CompareRefused("ORDER_MALFORMED", "%s ratings_are" % side)
    if stated is not None:
        if value is not None and value != stated:
            raise CompareRefused("RATINGS_ARE_MISMATCH", side)
        if source in (None, ASSUMED):
            value, source = stated, "order"
    if value is None:
        value, source = REPEAT_CALLS, ASSUMED
    return text, {"value": value, "source": source}, ratings_source


def _ratings_are_note(kinds: Mapping) -> str:
    words = []
    for side in ("a", "b"):
        said = []
        for kind in kinds[side]:
            name = kind["value"].replace("_", " ")
            said.append("assumed " + name if kind["source"] == ASSUMED else "%s (%s)" % (name, kind["source"]))
        words.append("%s: %s." % (side.upper(), ", ".join(dict.fromkeys(said))))
    return "Several ratings by one judge are taken as: " + " ".join(words)


def _release_keys(result: Mapping) -> tuple:
    return (result.get("calibration_version"), result.get("pack_id"), result.get("table_sha256"))


def compare(order: Mapping, rho_cal: Optional[Mapping] = None, resolve_pack: Optional[Callable] = None) -> dict:
    """resolve_pack(calibration_version) gives {"pack_id", "rho_cal"} of the installed pack the results were scored
    with, or None. Without a typed rho_cal table, None is refused."""
    if not isinstance(order, Mapping) or order.get("schema") != ORDER_SCHEMA or "a" not in order or "b" not in order:
        raise CompareRefused("ORDER_MALFORMED")
    policy = order.get("weights_policy", WEIGHTS_PROPAGATE)
    if policy not in (WEIGHTS_PROPAGATE, WEIGHTS_STRICT):
        raise CompareRefused("ORDER_MALFORMED", "weights_policy")
    engine_mode = order.get("engine_se", ENGINE_CORRECTED)
    if engine_mode not in (ENGINE_CORRECTED, ENGINE_INDEPENDENCE):
        raise CompareRefused("ORDER_MALFORMED", "engine_se")
    if rho_cal is None:
        rho_cal = order.get("rho_cal")
    rho_source = None if rho_cal is None else "caller"
    stated = _stated_ratings_are(order)
    a_open = [_open_text(t, "A", stated.get("a")) for t in _texts(order["a"], "A")]
    b_open = [_open_text(t, "B", stated.get("b")) for t in _texts(order["b"], "B")]
    a_texts, b_texts = [t for t, _k, _s in a_open], [t for t, _k, _s in b_open]
    kinds = {"a": [k for _t, k, _s in a_open], "b": [k for _t, k, _s in b_open]}
    sources = {s for _t, _k, s in a_open + b_open}
    panels = [("A", t, _panel_of(t, "A")) for t in a_texts] + [("B", t, _panel_of(t, "B")) for t in b_texts]
    ref_side, ref_t, ref = panels[0]
    ref_ids = set(ref)
    weights_differ = []
    for side, t, panel in panels[1:]:
        if t["level_named_by_caller"] != ref_t["level_named_by_caller"]:
            raise CompareRefused("LEVEL_MISMATCH", "%s level %s vs %s" % (side, ref_t["level_named_by_caller"], t["level_named_by_caller"]))
        if _release_keys(t) != _release_keys(ref_t):
            raise CompareRefused("RELEASE_MISMATCH", side)
        if set(panel) != ref_ids:
            raise CompareRefused("PANEL_SEATS_MISMATCH", side)
        for i in ref_ids:
            for key in ("seat_se", "role", "family_group"):
                if panel[i][key] != ref[i][key]:
                    raise CompareRefused("SEAT_VALUES_MISMATCH", "%s %s" % (side, i))
        for i in ref_ids:
            if abs(panel[i]["weight"] - ref[i]["weight"]) > WEIGHT_TOL:
                weights_differ.append(side)
                break
    if weights_differ and policy == WEIGHTS_STRICT:
        raise CompareRefused("WEIGHTS_MISMATCH", "differs in: " + ", ".join(sorted(set(weights_differ))))
    level = ref_t["level_named_by_caller"]
    pack_id = ref_t.get("pack_id")
    if resolve_pack is not None:
        pack = resolve_pack(ref_t["calibration_version"])
        if pack is not None:
            pack_id = pack["pack_id"]
            if rho_source is None:
                rho_cal, rho_source = pack["rho_cal"], "pack"
        elif rho_source is None:
            raise CompareRefused("PACK_NOT_AVAILABLE", "calibration_version %s" % ref_t["calibration_version"])

    pa = [p for s, _t, p in panels if s == "A"]
    pb = [p for s, _t, p in panels if s == "B"]
    wa = {i: math.fsum(p[i]["weight"] for p in pa) / len(pa) for i in ref_ids}
    wb = {i: math.fsum(p[i]["weight"] for p in pb) / len(pb) for i in ref_ids}
    m_a, m_b = len(a_texts), len(b_texts)
    loc_a = math.fsum(t["location"] for t in a_texts) / m_a
    loc_b = math.fsum(t["location"] for t in b_texts) / m_b

    def engine_var(texts, side):
        if engine_mode == ENGINE_INDEPENDENCE:
            return math.fsum(t["se_engine"] ** 2 for t in texts) / (len(texts) ** 2)
        return math.fsum(corrected_engine_variance(level, t["judges"], k["value"])
                         for t, k in zip(texts, kinds[side])) / (len(texts) ** 2)

    var_a, var_b = engine_var(a_texts, "a"), engine_var(b_texts, "b")
    ids = sorted(ref_ids)
    residual = 0.0
    rho_used = None
    if weights_differ:
        diff = [dict(ref[i], weight=wa[i] - wb[i]) for i in ids]
        try:
            residual = rc.quadratic_form(diff, level, rho_cal)
            if rc.needs_rho_cal(diff):
                rho_used = rc.rho_cal_for(rho_cal, level)
        except rc.RhoCalMissing:
            raise CompareRefused("RHO_CAL_MISSING", "level %s" % level)
        residual = max(residual, 0.0)
    var = var_a + var_b + residual
    se = math.sqrt(var)
    delta = loc_a - loc_b
    if rr.SOURCE_MOCK in sources:
        ratings_source = rr.SOURCE_MOCK
    else:
        ratings_source = sources.pop() if len(sources) == 1 else None
    return {
        **({"banner": rr.MOCK_BANNER} if ratings_source == rr.SOURCE_MOCK else {}),
        "schema": RESULT_SCHEMA,
        "compared": True,
        "refusal": None,
        "level_named_by_caller": level,
        "calibration_version": ref_t.get("calibration_version"),
        "pack_id": pack_id,
        "table_sha256": ref_t.get("table_sha256"),
        "panel": [{"identity": i, "weight_a": wa[i], "weight_b": wb[i], "seat_se": ref[i]["seat_se"],
                   "role": ref[i]["role"], "family_group": ref[i]["family_group"]} for i in ids],
        "n_texts_a": m_a,
        "n_texts_b": m_b,
        "location_a": loc_a,
        "location_b": loc_b,
        "delta": delta,
        "se_delta": se,
        "engine_se_mode": engine_mode,
        "ratings_are": kinds,
        "ratings_are_note": _ratings_are_note(kinds),
        "ratings_source": ratings_source,
        "se_engine_mean_a": math.sqrt(var_a),
        "se_engine_mean_b": math.sqrt(var_b),
        "ci95_low": delta - Z95 * se,
        "ci95_high": delta + Z95 * se,
        "seat_term_cancelled": not weights_differ,
        "seat_residual_variance": residual,
        "weights_policy": policy,
        "rho_cal_used": rho_used,
        "rho_cal_source": None if rho_used is None else rho_source,
        "rho_e_measured": {"pooled": 0.643, "ci95": [0.502, 0.752], "mode1_stop_rule": "UNCERTIFIED",
                           "cross_family_pair_mean": -0.116, "cross_family_pair_ci95": [-0.294, 0.072],
                           "source": RHO_E_SOURCE},
        "units": ref_t.get("units", "logit"),
        "disclosures": list(DISCLOSURES),
    }


def refusal_document(e: CompareRefused) -> dict:
    return {"schema": RESULT_SCHEMA, "compared": False, "refusal": {"code": e.code, "message": str(e),
            "exit_status": EXIT_REFUSED}, "delta": None, "se_delta": None}


def compare_document(order, rho_cal: Optional[Mapping] = None, resolve_pack: Optional[Callable] = None) -> dict:
    try:
        if isinstance(order, (str, bytes)):
            order = json.loads(order)
        return compare(order, rho_cal, resolve_pack)
    except CompareRefused as e:
        return refusal_document(e)
    except (ValueError, TypeError):
        return refusal_document(CompareRefused("ORDER_MALFORMED"))


def text_lines(doc: Mapping) -> list:
    """The text format of the CLI: the comparison line, the policies used, then every disclosure."""
    if not doc.get("compared"):
        return [doc["refusal"]["message"]]
    lines = ["A minus B: %+.3f logits, standard error %.3f, 95%% CI [%+.3f, %+.3f]; %d text(s) of A, %d of B."
             % (doc["delta"], doc["se_delta"], doc["ci95_low"], doc["ci95_high"], doc["n_texts_a"], doc["n_texts_b"]),
             "Engine standard error: %s. Weights policy: %s. Shared seat error cancelled: %s."
             % (doc["engine_se_mode"], doc["weights_policy"], "yes" if doc["seat_term_cancelled"] else "no"),
             "rho_cal: not needed." if doc["rho_cal_used"] is None else
             "rho_cal: %.3f, rho_cal_source: %s." % (doc["rho_cal_used"], doc["rho_cal_source"]),
             "Calibration pack: %s." % (doc["pack_id"] or "not found here"),
             doc["ratings_are_note"]]
    if "banner" in doc:
        lines.insert(0, doc["banner"])
    return lines + list(doc["disclosures"])
