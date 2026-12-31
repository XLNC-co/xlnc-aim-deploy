"""The packs command: list, show, verify, diff, ingest, update, replay and status of the calibration packs.

Usage (local files only; no network, no key, no clock, nothing spent):
  python3 -B -m aim.deploy.tools.packs list
  python3 -B -m aim.deploy.tools.packs show PACK_ID
  python3 -B -m aim.deploy.tools.packs verify [PACK_ID | --all]
  python3 -B -m aim.deploy.tools.packs diff PACK_A PACK_B
  python3 -B -m aim.deploy.tools.packs replay [PACK_ID | --all]
  python3 -B -m aim.deploy.tools.packs ingest FOLDER [--make-default]
  python3 -B -m aim.deploy.tools.packs update --prior PACK_ID --pack-id NEW_ID --label LABEL --created YYYY-MM-DD
      [--new-estimates FILE] [--a0 X] [--retire IDENTITY@ISO_INSTANT]... [--deprecate IDENTITY]... [--reason TEXT]
      [--out FOLDER]
  python3 -B -m aim.deploy.tools.packs status PACK_ID active|superseded|withdrawn
Every command also takes --root FOLDER, the repository to work in (default: this one). Output is one JSON document on
standard output. Exit status: 0 when the command did what it says and every check passed, 4 when a check failed or a
pack or file was refused (the document says which), 64 for refused arguments (nothing read, nothing on standard output).
verify also compares packs/INDEX.json with the release anchor (aim/deploy/pack_anchor.py) and fails when it differs, as
it does in a tree where you added a pack or changed a status; "packs" still says whether each pack is consistent.
update writes a candidate folder and changes nothing else; ingest is the one command that adds a pack to
packs/INDEX.json, and it puts every file back when a check after its write fails.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

EXIT_OK, EXIT_CHECK, EXIT_ARGS = 0, 4, 64
COMMANDS = ("list", "show", "verify", "diff", "replay", "ingest", "update", "status")
_UPDATE_VALUES = ("--prior", "--pack-id", "--label", "--created", "--new-estimates", "--a0", "--reason", "--out")
_UPDATE_LISTS = ("--retire", "--deprecate")


def _refuse(msg: str) -> int:
    sys.stderr.write("packs refused (SC-ARGS): %s. Exit 64; nothing was read.\n" % msg)
    return EXIT_ARGS


def _write(doc) -> None:
    sys.stdout.write(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=True) + "\n")


def _age_for(pack_id, root=None, notice=False):
    from aim.deploy.calibration_age import calibration_age, emit_notice
    age = calibration_age(pack_id, repo_root=root)
    if notice:
        emit_notice(age)
    return age


def parse(argv):
    """(command, positional, options) or raises ValueError with the refusal message."""
    argv = list(argv)
    if not argv or argv[0] not in COMMANDS:
        raise ValueError("the first argument must be one of " + ", ".join(COMMANDS))
    command, rest = argv[0], argv[1:]
    extra = ("--public-key",) if command in ("verify", "ingest") else ()
    values = ("--root",) + extra + (_UPDATE_VALUES if command == "update" else ())
    lists = _UPDATE_LISTS if command == "update" else ()
    switches = {"verify": ("--all",), "replay": ("--all",), "ingest": ("--make-default",)}.get(command, ())
    pos, opts, i = [], {k: [] for k in lists}, 0
    while i < len(rest):
        a = rest[i]
        if a in switches:
            if a in opts:
                raise ValueError(a + " given twice")
            opts[a] = True
            i += 1
        elif a in values or a in lists:
            if i + 1 >= len(rest) or rest[i + 1] == "" or rest[i + 1].startswith("--"):
                raise ValueError(a + " needs exactly one value")
            if a in values:
                if a in opts:
                    raise ValueError(a + " given twice")
                opts[a] = rest[i + 1]
            else:
                opts[a].append(rest[i + 1])
            i += 2
        elif a.startswith("-"):
            raise ValueError("unknown argument %r (no --help; see the module docstring)" % a)
        else:
            pos.append(a)
            i += 1
    want = {"list": (0, 0), "show": (1, 1), "verify": (0, 1), "diff": (2, 2), "replay": (0, 1), "ingest": (1, 1),
            "update": (0, 0), "status": (2, 2)}[command]
    if not want[0] <= len(pos) <= want[1]:
        raise ValueError("%s takes %s" % (command, {"list": "no name", "show": "one pack id", "verify": "at most one pack id",
                                                     "diff": "two pack ids", "replay": "at most one pack id",
                                                     "ingest": "one folder", "update": "no name",
                                                     "status": "a pack id and a status"}[command]))
    if pos and opts.get("--all"):
        raise ValueError("--all cannot be combined with a pack id")
    if command == "update":
        for k in ("--prior", "--pack-id", "--label", "--created"):
            if k not in opts:
                raise ValueError("update needs " + k)
        if "--a0" in opts:
            try:
                opts["--a0"] = float(opts["--a0"])
            except ValueError:
                raise ValueError("--a0 must be a number above 0 and at most 1") from None
    return command, pos, opts


def _run(command, pos, opts) -> int:
    from aim.deploy import pack_anchor
    from aim.deploy import pack_index as PI
    from aim.deploy import pack_tools as PT
    from aim.deploy import seat_data as sd
    root = opts.get("--root")
    rootp = sd.repo_root() if root is None else __import__("pathlib").Path(root)
    if command == "list":
        index = PI.read_index(rootp)
        rows = []
        for e in index["packs"]:
            m, _sha = PI.read_manifest(rootp, e)
            rows.append({"pack_id": e["pack_id"], "kind": e["kind"], "status": e["status"],
                         "default": e["pack_id"] == index["default"], "release_label": m["release_label"],
                         "created": m["created"], "parent_pack_id": m["parent_pack_id"],
                         "update_method": m["update_method"], "manifest_sha256": e["manifest_sha256"],
                         "calibration_age": _age_for(e["pack_id"], rootp)})
        _write({"schema": "aim.deploy.seat_pack_list.v1", "default": index["default"], "packs": rows})
        return EXIT_OK
    if command == "show":
        index = PI.read_index(rootp)
        e = PI.index_entry(index, pos[0])
        m, sha = PI.read_manifest(rootp, e)
        doc = {"schema": "aim.deploy.seat_pack_show.v1", "index_entry": e, "manifest": m, "manifest_sha256": sha,
               "default": index["default"] == e["pack_id"]}
        if e["kind"] == "seat":
            data = sd.load_seat_data(rootp, pack_id=e["pack_id"])
            doc["calibration_version"] = data.calibration_version
            doc["seats_by_level"] = {str(lv): sum(1 for (_i, l) in data.seats if l == lv) for lv in data.levels}
        doc["calibration_age"] = _age_for(e["pack_id"], rootp, notice=True)
        _write(doc)
        return EXIT_OK
    if command == "verify":
        if opts.get("--public-key"):
            os.environ["XLNC_PACK_PUBLIC_KEY"] = opts["--public-key"]
        got = PT.verify(rootp, pos[0] if pos else None)
        statuses = {}
        ids = list(got) if pos or opts.get("--all") or not pos else list(got)
        from aim.deploy import pack_index as PI2
        try:
            index = PI2.read_index(rootp)
            want = [e["pack_id"] for e in index["packs"]] if not pos else pos
        except PI2.PackChainError:
            want = list(got)
        for pid in want:
            if pid == "index":
                continue
            try:
                statuses[pid] = PT.pack_commercial_status(rootp, pid)
            except Exception:
                statuses[pid] = {"status": None, "notice": None}
        anchor = pack_anchor.check(rootp)
        ok = anchor["anchor_match"] and not any(got.values())
        _write({"schema": "aim.deploy.seat_pack_verify.v1", "packs": got, "ok": ok, "index_anchor": anchor,
                "commercial_status": statuses})
        return EXIT_OK if ok else EXIT_CHECK
    if command == "replay":
        got = PT.replay(rootp, pos[0] if pos else None)
        _write({"schema": "aim.deploy.seat_pack_replay.v1", "packs": got, "ok": not any(got.values())})
        return EXIT_OK if not any(got.values()) else EXIT_CHECK
    if command == "diff":
        _write(PT.diff(rootp, pos[0], pos[1]))
        return EXIT_OK
    if command == "ingest":
        if opts.get("--public-key"):
            os.environ["XLNC_PACK_PUBLIC_KEY"] = opts["--public-key"]
        ingested = PT.ingest(rootp, pos[0], make_default=bool(opts.get("--make-default")))
        pack_id = ingested.get("pack_id") or Path(pos[0]).name
        try:
            status = PT.pack_commercial_status(rootp, pack_id)
        except Exception:
            status = None
        _write(dict(ingested, ok=True, commercial_status=status))
        return EXIT_OK
    if command == "status":
        _write(dict(PT.set_status(rootp, pos[0], pos[1]), ok=True))
        return EXIT_OK
    _write(dict(PT.build_update(rootp, prior=opts["--prior"], pack_id=opts["--pack-id"], label=opts["--label"],
                                created=opts["--created"], estimates_path=opts.get("--new-estimates"),
                                a0=opts.get("--a0", 1.0), retire=opts["--retire"], deprecate=opts["--deprecate"],
                                reason=opts.get("--reason", ""), out=opts.get("--out")), ok=True))
    return EXIT_OK


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        command, pos, opts = parse(argv)
    except ValueError as e:
        return _refuse(str(e))
    from aim.deploy import pack_index as PI
    from aim.deploy import pack_tools as PT
    from aim.deploy import seat_data as sd
    try:
        return _run(command, pos, opts)
    except PT.PackToolError as e:
        _write({"ok": False, "code": e.code, "message": e.text})
    except PI.PackChainError as e:
        _write({"ok": False, "code": e.code, "message": str(e.file)})
    except sd.SeatDataRefused as e:
        _write({"ok": False, "code": e.code, "message": e.message})
    return EXIT_CHECK


if __name__ == "__main__":
    sys.exit(main())
