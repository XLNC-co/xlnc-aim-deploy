#!/usr/bin/env python3
"""Answer-key grader for the AIM Deploy Harbor fixture tasks (stdlib only, no network, no model calls).

SOURCE OF TRUTH: aim_harbor/answer_key/grade.py. Every task copy at
harbor/datasets/answer-key-fixture/<task>/tests/grade.py must be byte-identical (checked by
tests_harbor/test_track_a_grader.py::test_task_copies_are_byte_identical).

Harbor runs tests/test.sh after the agent; test.sh runs this file. Harbor reads
/logs/verifier/reward.json (a flat object of finite numbers; harbor/verifier/verifier.py:299-310 and
:106-124 in harbor 0.28.0).

Output on success (exit 0), /logs/verifier/reward.json:
    {"reward": 1|0, "n_items": N, "n_correct": C, "item__<id>": 1|0, ...}
    reward is the pass flag: 1 only when every item is correct.

A missing, empty, unparseable or itemless answers file, or one that leaves any item unanswered (absent or null), is
an ERROR, not a 0: no reward file is written,
/logs/verifier/grade_error.json records the error type and message, and the exit code is 2. Harbor then
raises RewardFileNotFoundError for the trial (harbor/verifier/verifier.py:311-317), so the trial is an
error and never a scored 0.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

ITEM_PREFIX = "item__"
EXIT_ERROR = 2


class GradeError(Exception):
    def __init__(self, error_type: str, message: str) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.message = message


def _norm_label(value) -> str:
    return " ".join(str(value).split()).casefold()


def _as_integer(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value.is_integer() else None
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        try:
            f = float(text)
        except ValueError:
            return None
        return int(f) if math.isfinite(f) and f.is_integer() else None


def item_correct(spec: dict, given) -> int:
    """1 if the given answer matches the key under the item's declared comparison, else 0."""
    kind = spec.get("type", "label")
    expected = spec["answer"]
    if given is None:
        return 0
    if kind == "integer":
        g = _as_integer(given)
        return int(g is not None and g == int(expected))
    if kind == "exact":
        return int(isinstance(given, str) and given.strip() == str(expected))
    if kind == "label":
        return int(_norm_label(given) == _norm_label(expected))
    raise GradeError("AnswerKeyInvalid", f"unknown item type {kind!r} in the answer key")


def load_key(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        key = json.load(fh)
    items = key.get("items") if isinstance(key, dict) else None
    if not isinstance(items, dict) or not items:
        raise GradeError("AnswerKeyInvalid", "the answer key has no items")
    return key


def load_answers(path: str) -> dict:
    if not os.path.exists(path):
        raise GradeError("AnswersFileMissing", f"no answers file at {path}")
    with open(path, "rb") as fh:
        raw = fh.read()
    if not raw.strip():
        raise GradeError("AnswersFileEmpty", f"the answers file at {path} is empty")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise GradeError("AnswersFileUnparseable", f"the answers file at {path} is not valid JSON: {exc}")
    if isinstance(data, dict) and isinstance(data.get("answers"), dict):
        data = data["answers"]
    if not isinstance(data, dict):
        raise GradeError("AnswersFileInvalid", "the answers file must hold a JSON object of item answers")
    if not data:
        raise GradeError("AnswersFileEmpty", "the answers object holds no answers")
    return data


def grade(answers: dict, key: dict) -> dict:
    items = key["items"]
    known = [i for i in items if i in answers]
    if not known:
        raise GradeError("AnswersFileInvalid", "the answers file answers none of this task's items")
    # CONTRACT: a missing work product is an ERROR, not 0. An unanswered (absent or null) item is missing work product
    # for that item, so the whole trial errors rather than putting a 0 into pass@1 and the Rasch matrix.
    unanswered = sorted(i for i in items if answers.get(i) is None)
    if unanswered:
        raise GradeError("AnswersIncomplete", f"no answer for item(s) {', '.join(unanswered)}; an unanswered item is "
                                              f"an error, never a 0")
    rewards = {}
    for item_id in sorted(items):
        rewards[ITEM_PREFIX + item_id] = item_correct(items[item_id], answers.get(item_id))
    n_items = len(items)
    n_correct = sum(rewards.values())
    out = {"reward": int(n_correct == n_items), "n_items": n_items, "n_correct": n_correct}
    out.update(rewards)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--answers", default="/app/answers.json")
    ap.add_argument("--key", default="/tests/answer_key.json")
    ap.add_argument("--out", default="/logs/verifier")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    reward_path = os.path.join(args.out, "reward.json")
    error_path = os.path.join(args.out, "grade_error.json")
    try:
        key = load_key(args.key)
        result = grade(load_answers(args.answers), key)
    except GradeError as exc:
        with open(error_path, "w", encoding="utf-8") as fh:
            json.dump({"error_type": exc.error_type, "message": exc.message}, fh)
        print(f"ERROR {exc.error_type}: {exc.message}", file=sys.stderr)
        return EXIT_ERROR
    with open(reward_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, sort_keys=True)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
