"""Print a calibration pack's judge pool and its launch seating as JSON. Local files only, no network, writes nothing.

Usage (from the repo root, each flag once, each with one value):
  python3 -m aim.deploy.tools.pool_seating --pack PATH --routes PATH --listing PATH --levels 10,11,12
      --run-end ISO_INSTANT [--seats N] [--drop MODEL_ID,MODEL_ID]
--pack is the calibration pack (it carries the pool order, the tie groups, the pairs whose dependence is unknown and the
seat rules). --routes names each judge's provider, model id and optional removes_at. --listing is a saved provider
listing ({"data": [{"id": ...}]}); --drop removes model ids from it. --run-end is the latest instant the run could still
read, with a zone. One judge is seated per level unless --seats says otherwise.
Any other argument (including --help / -h), a repeated flag, a missing value, an `=` form or a positional argument is
refused with exit 64, nothing on stdout, and nothing read.
Exit 0 with the seating; exit 3 with {"pause": "POOL_EXHAUSTED" | "POOL_INVALID", ...} when the rule pauses or refuses."""
from __future__ import annotations

import json
import sys

EXIT_SC_ARGS = 64
EXIT_PAUSED = 3
REQUIRED = ("--listing", "--levels", "--run-end")
FILE_FLAGS = ("--routes", "--pack")
OPTIONAL = ("--seats", "--drop") + FILE_FLAGS
DEFAULT_SEATS = 1


def _refuse(msg: str) -> int:
    sys.stderr.write(f"pool_seating refused (SC-ARGS): {msg}. Exit {EXIT_SC_ARGS}; nothing was read.\n")
    return EXIT_SC_ARGS


def parse(argv):
    """Returns (dict, None) or (None, refusal message)."""
    got, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a not in REQUIRED + OPTIONAL:
            return None, f"unknown argument {a!r} (no --help; see the module docstring)"
        if a in got:
            return None, f"{a} given twice"
        if i + 1 >= len(argv) or argv[i + 1].startswith("--") or argv[i + 1] == "":
            return None, f"{a} needs exactly one value"
        got[a] = argv[i + 1]
        i += 2
    missing = [r for r in REQUIRED if r not in got]
    if missing:
        return None, f"missing {missing}"
    have = [f for f in FILE_FLAGS if f in got]
    if len(have) != len(FILE_FLAGS):
        return None, f"give all of {list(FILE_FLAGS)}"
    try:
        levels = [int(x) for x in got["--levels"].split(",")]
    except ValueError:
        return None, "--levels must be comma-separated integers"
    if not levels or len(set(levels)) != len(levels) or any(k < 1 for k in levels):
        return None, "--levels must be distinct positive integers"
    got["--levels"] = sorted(levels)
    if "--seats" in got:
        if not got["--seats"].isdigit() or int(got["--seats"]) < 1:
            return None, "--seats must be an integer >= 1"
        got["--seats"] = int(got["--seats"])
    else:
        got["--seats"] = DEFAULT_SEATS
    from datetime import datetime
    try:
        if datetime.fromisoformat(got["--run-end"].replace("Z", "+00:00")).tzinfo is None:
            return None, "--run-end needs a zone"
    except ValueError:
        return None, "--run-end must be an ISO instant"
    got["--drop"] = [x for x in got.get("--drop", "").split(",") if x]
    return got, None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    got, err = parse(argv)
    if err:
        return _refuse(err)
    from aim.deploy import pool_picker as JP
    from aim.deploy import pool_pack as PP
    from aim.deploy import pool_wiring as PF
    pack = PP.load_pack(got["--pack"])
    routes = PF.load_routes(got["--routes"])
    rules = PP.rules_from_pack(pack)
    head = {"status": PF.STATUS, "rule_id": JP.POOL_RULE_ID,
            "levels": got["--levels"], "seats_per_order": got["--seats"], "dropped_model_ids": got["--drop"], "run_end": got["--run-end"]}
    not_offered = [k for k in got["--levels"] if k not in rules["offered_levels"]]
    if not_offered:
        seated = {str(k): [] for k in got["--levels"]}
        sys.stdout.write(json.dumps(dict(head, pause=PF.LEVEL_NOT_OFFERED,
                                         detail=f"{PF.LEVEL_NOT_OFFERED}: L{not_offered} not in offered_levels {rules['offered_levels']}",
                                         order_status=PF.order_status(seated, rules, run_end=got["--run-end"])),
                                    indent=1, sort_keys=True) + "\n")
        return EXIT_PAUSED
    try:
        design = PF.build_design(pack, got["--levels"], routes, seats=got["--seats"], rules=rules)
        seating = PF.launch(design, routes, PF.listing_from_file(got["--listing"], drop=got["--drop"]), rules=rules,
                            run_end=got["--run-end"])
    except JP.PoolError as exc:
        sys.stdout.write(json.dumps(dict(head, pause=exc.code, detail=exc.detail,
                                         order_status=PF.paused_order_status(got["--levels"], exc, rules,
                                                                             run_end=got["--run-end"])),
                                    indent=1, sort_keys=True) + "\n")
        return EXIT_PAUSED
    out = dict(head, nominal_planned=design["planned"], orders=PF.seating_report(design, seating))
    out["order_status"] = PF.order_status(seating["seated"], rules, seating=seating, run_end=got["--run-end"])
    out["priority_skipped"] = seating.get("priority_skipped", [])
    sys.stdout.write(json.dumps(out, indent=1, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
