# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline local-pack commands: list, verify, install, select, remove, store.

  python3 -B -m aim.deploy.tools.local_packs list [--json]
  python3 -B -m aim.deploy.tools.local_packs verify <file|dir> [--allow-unsigned] [--json]
  python3 -B -m aim.deploy.tools.local_packs install <file|dir> [--allow-unsigned] [--replace] [--json]
  python3 -B -m aim.deploy.tools.local_packs select <pack_id> [--scale mhc]
  python3 -B -m aim.deploy.tools.local_packs select --shipped-default [--scale mhc]
  python3 -B -m aim.deploy.tools.local_packs remove <pack_id>
  python3 -B -m aim.deploy.tools.local_packs store

install never replaces a different build with the same pack id unless --replace is given, and never replaces a signed
pack with an unsigned one. A replaced build is no longer selected.
Each change of the selected pack adds one line (UTC time, source, old and new pack id) to selection_history.jsonl in
the store folder.
verify and install print JSON. Without --json, text that the pack supplies about itself follows the words "pack says:".

Exit status: 0 ok, 4 refused, 64 bad arguments. Local files only. No network.
"""
from __future__ import annotations

import json
import sys

EXIT_OK, EXIT_REFUSED, EXIT_ARGS = 0, 4, 64
COMMANDS = ("list", "verify", "install", "select", "remove", "store")


def _refuse(msg: str) -> int:
    sys.stderr.write("local_packs refused (SC-ARGS): %s. Exit 64; nothing was read.\n" % msg)
    return EXIT_ARGS


def _write(doc) -> None:
    sys.stdout.write(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=True) + "\n")


def parse(argv):
    argv = list(argv)
    if not argv or argv[0] not in COMMANDS:
        raise ValueError("the first argument must be one of " + ", ".join(COMMANDS))
    command, rest = argv[0], argv[1:]
    switches = {
        "list": ("--json",),
        "verify": ("--allow-unsigned", "--json"),
        "install": ("--allow-unsigned", "--replace", "--json"),
        "select": ("--shipped-default",),
        "remove": (),
        "store": (),
    }[command]
    values = ("--scale",) if command == "select" else ()
    pos, opts, i = [], {}, 0
    while i < len(rest):
        a = rest[i]
        if a in switches:
            if a in opts:
                raise ValueError(a + " given twice")
            opts[a] = True
            i += 1
        elif a in values:
            if i + 1 >= len(rest) or rest[i + 1] == "" or rest[i + 1].startswith("--"):
                raise ValueError(a + " needs exactly one value")
            if a in opts:
                raise ValueError(a + " given twice")
            opts[a] = rest[i + 1]
            i += 2
        elif a.startswith("-"):
            raise ValueError("unknown argument %r" % a)
        else:
            pos.append(a)
            i += 1
    if command in ("list", "store") and pos:
        raise ValueError("%s takes no path" % command)
    if command in ("verify", "install") and len(pos) != 1:
        raise ValueError("%s takes one file or directory" % command)
    if command == "remove" and len(pos) != 1:
        raise ValueError("remove takes one pack id")
    if command == "select":
        shipped = bool(opts.get("--shipped-default"))
        if shipped and pos:
            raise ValueError("select --shipped-default takes no pack id")
        if not shipped and len(pos) != 1:
            raise ValueError("select takes one pack id, or --shipped-default")
    return command, pos, opts


def _print_human_list(doc: dict) -> None:
    sys.stdout.write("store: %s\n" % doc["store"])
    sys.stdout.write("shipped default: %s\n" % doc["default_shipped"])
    for pack in doc["packs"]:
        sys.stdout.write("%s  %s  %s  %s  active=%s\n" % (
            pack["pack_id"], pack["source"], pack["status_label"], pack["scale_id"], pack["active"]))
        if pack.get("ok") is False:
            sys.stdout.write("  %s. Remove this pack and install it again.\n" % ", ".join(pack["problems"]))


def _pack_says(doc: dict) -> dict:
    said = {key: "pack says: %s" % doc[key] for key in ("release_label", "scale_name", "publisher") if doc.get(key)}
    return dict(doc, **said)


def _run(command, pos, opts) -> int:
    from aim.deploy import local_packs as LP
    as_json = bool(opts.get("--json"))
    allow_unsigned = bool(opts.get("--allow-unsigned"))
    try:
        if command == "store":
            path = str(LP.store_dir())
            if as_json:
                _write({"ok": True, "store": path})
            else:
                sys.stdout.write(path + "\n")
            return EXIT_OK
        if command == "list":
            doc = LP.list_packs()
            from aim.deploy.calibration_age import calibration_age, emit_notice
            packs = []
            for pack in doc.get("packs") or []:
                row = dict(pack)
                age = calibration_age(row.get("pack_id"))
                row["calibration_age"] = age
                packs.append(row)
            doc = dict(doc, packs=packs)
            if as_json:
                _write(doc)
            else:
                _print_human_list(doc)
            return EXIT_OK
        if command == "verify":
            doc = LP.verify_bundle(pos[0], allow_unsigned=allow_unsigned)
            _write(doc if as_json else _pack_says(doc))
            return EXIT_OK if doc.get("ok") else EXIT_REFUSED
        if command == "install":
            doc = LP.install_bundle(pos[0], allow_unsigned=allow_unsigned, replace=bool(opts.get("--replace")),
                                    selection_source="cli")
            _write(doc if as_json else _pack_says(doc))
            return EXIT_OK
        if command == "select":
            scale = opts.get("--scale") or "mhc"
            pack_id = None if opts.get("--shipped-default") else pos[0]
            doc = LP.select_pack(scale, pack_id, selection_source="cli")
            _write(doc)
            return EXIT_OK
        if command == "remove":
            doc = LP.remove_pack(pos[0], selection_source="cli")
            _write(doc)
            return EXIT_OK
    except LP.LocalPackError as exc:
        _write({"ok": False, "code": exc.code, "message": exc.message})
        return EXIT_REFUSED
    return EXIT_REFUSED


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        command, pos, opts = parse(argv)
    except ValueError as exc:
        return _refuse(str(exc))
    return _run(command, pos, opts)


if __name__ == "__main__":
    sys.exit(main())
