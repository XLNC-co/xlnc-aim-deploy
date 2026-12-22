"""Opt-in live judge calls with a caller-supplied Venice key. Default is offline: without --live and without
--dry-run this command refuses and makes zero network calls.

Usage:
  python3 -B -m aim.deploy.tools.live_judge --live --level L --judges a,b --text FILE
      [--prompt FILE] [--reads N] [--out ORDER.json] [--pack PACK_ID] [--score] [--max-calls N] [--surfaces FILE]
  python3 -B -m aim.deploy.tools.live_judge --dry-run --level L --judges a,b --text FILE [--prompt FILE] [...]
  python3 -B -m aim.deploy.tools.live_judge --help

The key is read from VENICE_API_KEY. It is never written to disk, logged, or placed in the order file.
Without --prompt, the built-in Model of Hierarchical Complexity (MHC) scale prompt is used.
--prompt FILE overrides that default and accepts both JSON prompt schemas.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from aim.deploy.live.rating import (
    LEVELS,
    build_order,
    dumps_order,
    list_level_identities,
    load_pack_manifest,
    load_prompt,
    load_routes,
    load_surfaces,
    model_id_for,
    rate_one,
)
from aim.deploy.live.venice import LiveError, redact_key

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_ARGS = 64
EXIT_UNEXPECTED = 70
KEY_NAME = "VENICE_API_KEY"
VALUE_FLAGS = (
    "--level", "--judges", "--text", "--items", "--prompt", "--reads", "--out", "--pack",
    "--max-calls", "--surfaces",
)
SWITCHES = ("--live", "--dry-run", "--score", "--help")


def _refuse(msg: str, key: str = "") -> int:
    sys.stderr.write(redact_key("live_judge refused: " + msg + "\n", key))
    return EXIT_REFUSED


def _args(msg: str) -> int:
    sys.stderr.write("live_judge refused: " + msg + ". Exit 64; nothing was called.\n")
    return EXIT_ARGS


def parse(argv):
    got, i = {}, 0
    while i < len(argv):
        flag = argv[i]
        if flag not in VALUE_FLAGS + SWITCHES:
            return None, "unknown argument"
        if flag in got:
            return None, flag + " given twice"
        if flag in SWITCHES:
            got[flag] = True
            i += 1
            continue
        if i + 1 >= len(argv) or argv[i + 1].startswith("--") or argv[i + 1] == "":
            return None, flag + " needs exactly one value"
        got[flag] = argv[i + 1]
        i += 2
    return got, None


def _level(text: str):
    raw = text[1:] if text[:1] in ("L", "l") else text
    if raw not in [str(n) for n in LEVELS]:
        return None
    return int(raw)


def _reads(text: str):
    if not text.isdigit():
        return None
    n = int(text)
    if n < 1:
        return None
    return n


def _positive_int(text: str):
    if not text.isdigit():
        return None
    return int(text)


def _load_texts(got) -> list:
    if "--text" in got and "--items" in got:
        raise LiveError("ARGS", "give --text or --items, not both")
    if "--text" in got:
        path = Path(got["--text"])
        return [path.read_text(encoding="utf-8")]
    if "--items" not in got:
        raise LiveError("ARGS", "missing --text or --items")
    path = Path(got["--items"])
    raw = path.read_text(encoding="utf-8")
    try:
        doc = json.loads(raw)
    except ValueError:
        lines = [line for line in raw.splitlines() if line.strip()]
        if not lines:
            raise LiveError("ARGS", "the items file is empty")
        return lines
    if isinstance(doc, list) and all(isinstance(x, str) for x in doc):
        if not doc:
            raise LiveError("ARGS", "the items file is empty")
        return doc
    if isinstance(doc, dict) and isinstance(doc.get("items"), list) and all(isinstance(x, str) for x in doc["items"]):
        if not doc["items"]:
            raise LiveError("ARGS", "the items file is empty")
        return list(doc["items"])
    raise LiveError("ARGS", "the items file is not a list of texts")


def _help() -> str:
    return "\n".join((
        "Opt-in live judge calls. Without --live and without --dry-run this command refuses and makes no network call.",
        "python3 -B -m aim.deploy.tools.live_judge --live --level 10 --judges JUDGE --text TEXT.txt --out ORDER.json",
        "--dry-run validates the inputs, pack and surfaces, builds the requests, and prints the exact call count with zero network calls.",
        "--max-calls N refuses before any request when the planned call count is above N.",
        "--out writes only aim.deploy.seat_order.v1 (schema, level, ratings of identity and category).",
        "--score prints the calibrated seat score of that order.",
        "The key is read from VENICE_API_KEY. Live calls are opt-in BYOK. Default offline scoring remains $0.",
        "Without --prompt, the built-in Model of Hierarchical Complexity (MHC) scale prompt is used.",
        "--prompt FILE overrides the default. JSON may use system/user or system_prompt/user_template.",
    )) + "\n"


def plan_calls(n_items: int, n_judges: int, reads: int) -> int:
    return n_items * n_judges * reads


def _run(argv) -> int:
    got, err = parse(argv)
    if err:
        return _args(err)
    if got.get("--help"):
        if len(got) != 1:
            return _args("--help takes no other argument")
        sys.stdout.write(_help())
        return EXIT_OK
    live = bool(got.get("--live"))
    dry = bool(got.get("--dry-run"))
    if not live and not dry:
        return _refuse("live calls are off. Pass --live to call judges, or --dry-run to plan with no network.")
    if "--level" not in got:
        return _args("missing --level")
    level = _level(got["--level"])
    if level is None:
        return _args("--level must be one of 8, 9, 10, 11, 12")
    if "--judges" not in got:
        return _args("missing --judges")
    judges = [j for j in got["--judges"].split(",") if j]
    if not judges:
        return _args("--judges needs at least one identity")
    reads = 1
    if "--reads" in got:
        reads = _reads(got["--reads"])
        if reads is None:
            return _args("--reads must be a whole number of at least 1")
    max_calls = None
    if "--max-calls" in got:
        max_calls = _positive_int(got["--max-calls"])
        if max_calls is None:
            return _args("--max-calls must be a whole number")
    try:
        texts = _load_texts(got)
        sys_prompt, user_template = load_prompt(got.get("--prompt"))
        pack_id, manifest, _index = load_pack_manifest(got.get("--pack"))
        routes = load_routes(manifest)
        surfaces = load_surfaces(got.get("--surfaces"), manifest)
        known = set(list_level_identities(level, pack_id))
    except LiveError as exc:
        return _refuse(exc.message)
    except (OSError, ValueError, UnicodeDecodeError):
        return _refuse("an input file could not be read")
    missing = [j for j in judges if known and j not in known]
    if missing:
        return _refuse("a named judge is not a seat of this level")
    n_calls = plan_calls(len(texts), len(judges), reads)
    if max_calls is not None and n_calls > max_calls:
        return _refuse("planned calls %d exceed --max-calls %d" % (n_calls, max_calls))
    if dry:
        sys.stdout.write("dry-run: %d calls, 0 network calls, pack %s, level %d\n" % (n_calls, pack_id, level))
        return EXIT_OK
    key = os.environ.get(KEY_NAME) or ""
    if not key:
        return _refuse("no key is set in VENICE_API_KEY")
    ratings = []
    try:
        for text in texts:
            for identity in judges:
                model = model_id_for(identity, routes)
                for _ in range(reads):
                    got_one = rate_one(
                        identity=identity, model=model, text=text, sys_prompt=sys_prompt,
                        user_template=user_template, key=key, surfaces=surfaces,
                    )
                    ratings.append({"identity": identity, "category": got_one["category"]})
    except LiveError as exc:
        return _refuse(exc.message, key)
    order = build_order(level, ratings)
    blob = dumps_order(order)
    if "--out" in got:
        Path(got["--out"]).write_text(blob, encoding="utf-8")
    else:
        sys.stdout.write(blob)
    if got.get("--score"):
        from aim.deploy import seat_data as sd
        from aim.deploy import seat_scoring
        data = None
        if got.get("--pack"):
            try:
                data = sd.load_seat_data(pack_id=got["--pack"])
            except TypeError:
                data = sd.load_seat_data()
            except sd.SeatDataRefused as exc:
                doc = seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
                sys.stdout.write(seat_scoring.dumps_document(doc))
                return seat_scoring.exit_status_of(doc)
        doc = seat_scoring.score_order_document(blob, data=data)
        sys.stdout.write(seat_scoring.dumps_document(doc))
        return seat_scoring.exit_status_of(doc)
    return EXIT_OK


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        return _run(argv)
    except Exception as exc:
        sys.stderr.write(type(exc).__name__ + "\n")
        return EXIT_UNEXPECTED


if __name__ == "__main__":
    sys.exit(main())
