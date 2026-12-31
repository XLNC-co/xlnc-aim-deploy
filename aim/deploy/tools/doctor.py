# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline local diagnostics for AIM Deploy.

Usage (local files and environment only; no network, no telemetry):
  python3 -B -m aim.deploy.tools.doctor
  python3 -B -m aim.deploy.tools.doctor --json

Prints a sanitized Markdown block ready to paste into a bug report, or one JSON
document with --json. Judge provider keys are reported only as set or not set.
This command never prints, logs, or returns a key value, prefix, or secret.
An unsigned pack is COMMUNITY / UNSIGNED. It is not a credential.
"""
from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path

from aim.deploy.local_packs import APP_VERSION, list_packs
from aim.deploy.pack_index import PackChainError, read_index, read_manifest
from aim.deploy.pack_signature import PackSignatureError, pack_status

EXIT_OK, EXIT_ARGS = 0, 64
SCHEMA = "aim.deploy.doctor.v1"
KEY_NAMES = (
    "VENICE_API_KEY",
    "OPENROUTER_API_KEY",
    "OPENAI_API_KEY",
    "XAI_API_KEY",
    "AIM_CUSTOM_API_KEY",
)
READY_FILES = (
    "data/seat_orders/order_l8.json",
    "data/seat_orders/order_l9.json",
    "data/seat_orders/order_l10.json",
    "data/seat_orders/order_l11.json",
    "data/seat_orders/order_l12.json",
)
UNSIGNED_LABEL = "COMMUNITY / UNSIGNED"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _redact_paths(text, environ=None) -> str:
    out = str(text or "")
    env = os.environ if environ is None else environ
    home = str(env.get("HOME") or "")
    if not home:
        try:
            home = str(Path.home())
        except Exception:
            home = ""
    if home and home not in ("/", ""):
        out = out.replace(home, "~")
    return out


def _commit(root: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    text = (out.stdout or b"").decode("ascii", "replace").strip()
    if out.returncode == 0 and len(text) == 40 and all(c in "0123456789abcdef" for c in text):
        return text
    return "unknown"


def _numpy_version() -> str:
    try:
        import numpy
    except Exception:
        return "missing"
    version = getattr(numpy, "__version__", None)
    return str(version) if version else "present"


def _key_status(environ, name: str) -> str:
    value = environ.get(name)
    if isinstance(value, str) and value.strip():
        return "set"
    return "not set"


def _json_loadable(path: Path) -> bool:
    try:
        json.loads(path.read_text(encoding="utf-8"))
        return True
    except (OSError, UnicodeError, ValueError):
        return False


def _pack_json_ok(pack_dir: Path) -> bool:
    manifest = pack_dir / "MANIFEST.json"
    if not manifest.is_file() or not _json_loadable(manifest):
        return False
    pack_json = pack_dir / "PACK.json"
    if pack_json.is_file() and not _json_loadable(pack_json):
        return False
    return True


def _signature_row(pack_dir: Path, manifest) -> dict:
    try:
        status = pack_status(pack_dir, manifest)
    except PackSignatureError:
        return {
            "signature": "invalid",
            "signed": False,
            "status_label": "SIGNATURE INVALID",
        }
    signed = bool(status.get("signed"))
    label = str(status.get("status") or (UNSIGNED_LABEL if not signed else "SIGNED / CURRENT"))
    if not signed:
        label = UNSIGNED_LABEL
    return {
        "signature": "signed" if signed else "unsigned",
        "signed": signed,
        "status_label": label,
    }


def _shipped_packs(root: Path) -> list:
    rows = []
    try:
        index = read_index(root)
    except (PackChainError, OSError, ValueError):
        return rows
    for entry in index.get("packs") or []:
        pack_id = entry.get("pack_id")
        if not isinstance(pack_id, str) or not pack_id:
            continue
        pack_dir = root.joinpath("packs", pack_id)
        json_ok = _pack_json_ok(pack_dir)
        manifest = None
        if json_ok:
            try:
                manifest, _sha = read_manifest(root, entry)
            except (PackChainError, OSError, ValueError, KeyError):
                json_ok = False
        sig = _signature_row(pack_dir, manifest) if json_ok else {
            "signature": "invalid",
            "signed": False,
            "status_label": "UNREADABLE",
        }
        rows.append({
            "pack_id": pack_id,
            "source": "shipped",
            "kind": entry.get("kind"),
            "default": pack_id == index.get("default"),
            "json_loadable": json_ok,
            "signature": sig["signature"],
            "signed": sig["signed"],
            "status_label": sig["status_label"],
        })
    return rows


def _local_packs(root: Path, environ) -> list:
    rows = []
    store = environ.get("AIM_PACKS_DIR") if environ is not None else None
    try:
        listing = list_packs(store=Path(store) if store else None, repo_root=root)
    except Exception:
        return rows
    for item in listing.get("packs") or []:
        if item.get("source") != "local":
            continue
        pack_id = item.get("pack_id")
        trust = item.get("trust")
        signed = trust in ("SIGNED", "XLNC_SIGNED")
        label = item.get("status_label") or (UNSIGNED_LABEL if not signed else "SIGNED / CURRENT")
        if not signed:
            label = UNSIGNED_LABEL
        rows.append({
            "pack_id": pack_id,
            "source": "local",
            "kind": "local",
            "default": False,
            "json_loadable": True,
            "signature": "signed" if signed else "unsigned",
            "signed": signed,
            "status_label": label,
        })
    return rows


def collect(*, environ=None, repo_root=None) -> dict:
    """Return a sanitized diagnostics document. Key values are never included."""
    env = os.environ if environ is None else environ
    root = Path(repo_root) if repo_root is not None else globals()["repo_root"]()
    files = []
    try:
        read_index(root)
        index_ok = True
    except (PackChainError, OSError, ValueError):
        index_ok = False
    files.append({"path": "pack index", "present": index_ok})
    for rel in READY_FILES:
        files.append({"path": rel, "present": (root / rel).is_file()})
    scorer = env.get("AIM_UI_SCORER_PYTHON")
    packs = _shipped_packs(root) + _local_packs(root, env)
    doc = {
        "schema": SCHEMA,
        "environment": {
            "os": "%s %s" % (platform.system() or "unknown", platform.release() or ""),
            "python": sys.version.split()[0],
            "numpy": _numpy_version(),
            "aim_deploy_version": APP_VERSION,
            "commit": _commit(root),
        },
        "packs": packs,
        "keys": [{"name": name, "status": _key_status(env, name)} for name in KEY_NAMES],
        "files": files,
        "scorer_python": "set" if isinstance(scorer, str) and scorer.strip() else "not set",
        "notes": [
            "This block is local only. AIM Deploy adds no telemetry.",
            "Judge provider keys are reported as set or not set. Key values are never included.",
            "An unsigned pack is COMMUNITY / UNSIGNED. It is not a credential.",
            "A seat result is a location and a range. It is not a pass or fail grade.",
        ],
    }
    return json.loads(_redact_paths(json.dumps(doc, ensure_ascii=True), env))


def format_text(doc: dict) -> str:
    env = doc.get("environment") or {}
    lines = [
        "AIM Deploy diagnostics",
        "",
        "Environment",
        "OS: %s" % (env.get("os") or "unknown"),
        "Python: %s" % (env.get("python") or "unknown"),
        "numpy: %s" % (env.get("numpy") or "unknown"),
        "AIM Deploy version: %s" % (env.get("aim_deploy_version") or "unknown"),
        "Commit: %s" % (env.get("commit") or "unknown"),
        "AIM_UI_SCORER_PYTHON: %s" % (doc.get("scorer_python") or "not set"),
        "",
        "Packs",
    ]
    packs = doc.get("packs") or []
    if not packs:
        lines.append("No packs were listed.")
    for row in packs:
        default = " default" if row.get("default") else ""
        load = "JSON loadable" if row.get("json_loadable") else "JSON not loadable"
        lines.append(
            "%s (%s%s): %s; %s; signature %s"
            % (
                row.get("pack_id") or "unknown",
                row.get("source") or "unknown",
                default,
                load,
                row.get("status_label") or "unknown",
                row.get("signature") or "unknown",
            )
        )
    lines.extend(["", "Judge provider keys"])
    for row in doc.get("keys") or []:
        lines.append("%s: %s" % (row.get("name"), row.get("status")))
    lines.extend(["", "Local files"])
    for row in doc.get("files") or []:
        lines.append("%s: %s" % (row.get("path"), "present" if row.get("present") else "missing"))
    lines.extend(["", "Notes"])
    for note in doc.get("notes") or []:
        lines.append("- %s" % note)
    lines.append("")
    return "\n".join(lines)


def _refuse(msg: str) -> int:
    sys.stderr.write("doctor refused: %s. Exit 64; nothing was read.\n" % msg)
    return EXIT_ARGS


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    as_json = False
    for arg in args:
        if arg == "--json":
            if as_json:
                return _refuse("--json given twice")
            as_json = True
        elif arg in ("-h", "--help"):
            sys.stdout.write(__doc__)
            return EXIT_OK
        else:
            return _refuse("unknown argument")
    doc = collect()
    if as_json:
        sys.stdout.write(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=True) + "\n")
    else:
        sys.stdout.write(format_text(doc))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
