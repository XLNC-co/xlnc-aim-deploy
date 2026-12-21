"""The numbers of the section "Simulation: the model checked against itself" of docs/CERTAINTY.md.

Synthetic locations only. For each scored seat and each true location -3, -2, -1, 0, 1, 2 and 3, 2000 draws of four
ratings are made from the model with that seat's thresholds, with numpy.random.default_rng(20261219), and each draw is
scored with the seat by aim.deploy.seat_scoring.score_order. Per level: the bias and the root mean square error of the
location over the draws that are scored, and the share of draws the scorer refuses. The stress run does the same, but
each draw is made with a severity drawn from a normal distribution whose mean is the seat severity and whose standard
deviation is the seat standard error; it is still scored with the seat. No coverage figure is computed.

The ratings of one draw are sent to the scorer in ascending order, and the result for each distinct sorted draw is
kept, so a draw that is repeated is scored once.

Run from the repository root: python3 -B tools/certainty/self_check_simulation.py
"""

from __future__ import annotations

import math
import sys

import common

LOCATIONS = (-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0)
DRAWS = 2000
RATINGS = 4


def scored_seats():
    """The scored seats in level order and then rank order."""
    seats = common.data().seats
    return [seats[(r["identity"], r["order"])] for r in common.seatable() if r["severity_se_logit"] is not None]


def draw_categories(rng, engine, thresholds, thetas):
    """One draw of RATINGS categories for each value of thetas, from the model with the given thresholds."""
    import numpy as np
    probs = engine._pcm_category_probs(np.asarray(thetas, dtype=float), np.asarray(thresholds, dtype=float))
    cum = np.cumsum(probs, axis=1)
    u = rng.random((len(thetas), RATINGS))
    cats = (u[:, :, None] > cum[:, None, :]).sum(axis=2)
    return np.minimum(cats, probs.shape[1] - 1)


class Scores:
    """The scorer's result for each distinct sorted draw of one seat."""

    def __init__(self, seat):
        self.seat = seat
        self.kept = {}

    def location(self, draw):
        key = tuple(sorted(int(k) for k in draw))
        if key not in self.kept:
            out = common.score(self.seat.level, [(self.seat.identity, k) for k in key])
            if not out["scored"] and out["code"] not in common.NO_ESTIMATE:
                raise common.SetupError("unexpected refusal " + out["code"])
            self.kept[key] = out["result"].location if out["scored"] else None
        return self.kept[key]


def run_draws(seats, generating, stress: bool, scores=None) -> dict:
    """Per level: (sum of errors, sum of squared errors, scored draws, refused draws, cells). generating maps a seat
    to the thresholds that make its ratings; the ratings are always scored with the seat."""
    import numpy as np
    from aim.deploy.engine_loader import pinned_engine
    engine = pinned_engine()
    rng = np.random.default_rng(common.SEED)
    scores = {} if scores is None else scores
    out = {}
    for seat in seats:
        kept = scores.setdefault((seat.identity, seat.level), Scores(seat))
        errors, refused = [], 0
        for true in LOCATIONS:
            if stress:
                shift = rng.normal(0.0, seat.severity_se, size=DRAWS)
                thetas = true - shift
            else:
                thetas = np.full(DRAWS, true)
            for draw in draw_categories(rng, engine, generating(seat), thetas):
                location = kept.location(draw)
                if location is None:
                    refused += 1
                else:
                    errors.append(location - true)
        level = out.setdefault(seat.level, {"errors": [], "refused": 0, "cells": 0})
        level["errors"].extend(errors)
        level["refused"] += refused
        level["cells"] += 1
    return out


def summary(per_level: dict, prefix: str) -> dict:
    numbers = {}
    for level in common.seat_data.LEVELS:
        if level not in per_level:
            continue
        errors, refused, cells = per_level[level]["errors"], per_level[level]["refused"], per_level[level]["cells"]
        draws = len(errors) + refused
        if not prefix:
            numbers["cells_L%d" % level] = cells
            numbers["draws_L%d" % level] = draws
        numbers[prefix + "bias_L%d" % level] = math.fsum(errors) / len(errors)
        numbers[prefix + "rmse_L%d" % level] = math.sqrt(math.fsum(e * e for e in errors) / len(errors))
        numbers[prefix + "refused_share_L%d" % level] = refused / draws
    return numbers


def compute() -> dict:
    seats = scored_seats()
    scores = {}
    numbers = {"locations": len(LOCATIONS), "draws_per_location": DRAWS, "ratings_per_draw": RATINGS}
    numbers.update(summary(run_draws(seats, lambda s: s.thresholds(), False, scores), ""))
    numbers.update(summary(run_draws(seats, lambda s: s.thresholds(), True, scores), "stress_"))
    numbers["rows"] = []
    return numbers


if __name__ == "__main__":
    sys.exit(common.run("self_check_simulation", compute, needs_numpy=True))
