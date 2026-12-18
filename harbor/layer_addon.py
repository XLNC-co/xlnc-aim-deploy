#!/usr/bin/env python3
"""Layer the Harbor add-on onto a release tree, into a NEW folder. Standard library only.

    python3 harbor/layer_addon.py --base <release tree> --out <new folder>

Used to put the Harbor add-on onto the release tree once that tree is finished. It runs only in the add-on's
development checkout (a git checkout that carries harbor/ADDON_EXCLUDE.txt); a layered tree is already the result,
so there it refuses with LAYER_NOT_DEV_CHECKOUT.

What it does, in order (it stops at the first refusal and leaves nothing half-written in --out):
  1. refuses (LAYER_DIRTY_TREE) unless every shipped file is committed: no tracked file under a shipped path (and
     neither README.md nor harbor/ADDON_EXCLUDE.txt) may have staged or unstaged changes, and no untracked file that
     git does not ignore may sit under a shipped path. What is layered is then exactly a committed state;
  2. reads --base and never writes to it: every file's sha256, before and after (refuses symlinks;
     .git/ is skipped);
  3. lists the add-on: every file git tracks (git ls-files --cached), minus the files named in
     harbor/ADDON_EXCLUDE.txt (which names itself), under aim_harbor/, harbor/, tests_harbor/, docs/screenshots/,
     plus bin/aim-deploy and .gitignore;
  4. refuses (LAYER_CONFLICT) if the base already has any of those paths, or a README section titled
     "## AIM Deploy on Harbor"; nothing in the base is ever overwritten;
  5. copies the base to --out (which must not exist), adds the add-on files byte for byte, and appends the add-on's
     README section (this repository's README.md from "## AIM Deploy on Harbor" to the end) to the base README;
  5b. ships ONE severity table: if the base has the same published table (same sha256) at ui/severity_table/, the
     add-on's copy is left out and the add-on reads the release's; a different table there is refused
     (LAYER_TABLE_DIFFERS);
  6. writes harbor/LAYER_MANIFEST.json in --out: the base listing and each add-on file's sha256, the sha256 of each
     listing (its "<sha256>  <path>" lines sorted by path), the README before/after shas, and the published severity
     table sha. The manifest names no commit, no folder of the build machine and no absolute path.
It makes no network call, no git write, no push.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SECTION = "## AIM Deploy on Harbor"
PREFIXES = ("aim_harbor/", "harbor/", "tests_harbor/", "docs/screenshots/")
SINGLES = ("bin/aim-deploy", ".gitignore")
# Not layered as files of their own, but they decide what ships, so they must be committed too.
SHIPPING_INPUTS = ("README.md", "harbor/ADDON_EXCLUDE.txt")
MANIFEST = "harbor/LAYER_MANIFEST.json"
# One table copy only: when the release ships the same published severity table (same sha256) under ui/severity_table/,
# the add-on's own copy is not layered and aim_harbor/severity_table.py reads the release's copy.
OWN_TABLE_DIR = "aim_harbor/severity_table/"
RELEASE_TABLE = "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json"
RELEASE_NOTE = "ui/severity_table/TABLE_NOTE.txt"


class LayerError(RuntimeError):
    pass


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def tree_listing(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if rel == ".git" or rel.startswith(".git/"):
            continue
        if p.is_symlink():
            raise LayerError(f"LAYER_BASE_SYMLINK: {rel} is a symlink; the base must be plain files")
        if p.is_file():
            out[rel] = sha(p)
    return out


def listing_sha(listing: dict) -> str:
    return hashlib.sha256("".join(f"{h}  {k}\n" for k, h in sorted(listing.items())).encode()).hexdigest()


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout


def excludes() -> list:
    p = REPO / "harbor" / "ADDON_EXCLUDE.txt"     # development checkout only; the list excludes itself from shipping
    if not p.is_file():
        raise LayerError("LAYER_NOT_DEV_CHECKOUT: harbor/ADDON_EXCLUDE.txt is missing; layer from the add-on's "
                         "development checkout")
    txt = p.read_text()
    return [ln.strip() for ln in txt.splitlines() if ln.strip() and not ln.startswith("#")]


def _excluded(f: str, ex: list) -> bool:
    return any(f == e or (e.endswith("/") and f.startswith(e)) for e in ex)


def _shipped_path(f: str, ex: list) -> bool:
    return (f.startswith(PREFIXES) or f in SINGLES) and not _excluded(f, ex)


def addon_files() -> list:
    """Every file git tracks under the shipped paths, minus the exclude list. Untracked files are never layered."""
    ex = excludes()
    out = _git("ls-files", "--cached", "-z").split("\0")
    return sorted(f for f in out if f and _shipped_path(f, ex) and (REPO / f).is_file())


def uncommitted() -> list:
    """Shipped paths (and the two shipping inputs) whose working-tree state is not the committed state: staged or
    unstaged changes to tracked files, deleted tracked files, and untracked files that git does not ignore.
    -> sorted list of "<status> <path>"."""
    ex = excludes()
    # --no-optional-locks: a read-only status that does not refresh the index file
    parts = _git("--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0")
    bad, i = [], 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        st, path = entry[:2], entry[3:]
        names = [path]
        if "R" in st or "C" in st:          # a rename or copy carries its source path as the next entry
            names.append(parts[i])
            i += 1
        if any(_shipped_path(p, ex) or p in SHIPPING_INPUTS for p in names):
            bad.append(f"{st.strip()} {path}")
    return sorted(bad)


def readme_section() -> str:
    text = (REPO / "README.md").read_text(encoding="utf-8")
    i = text.find("\n" + SECTION + "\n")
    if i < 0:
        raise LayerError(f"LAYER_NO_SECTION: this repository's README.md has no '{SECTION}' section")
    return text[i + 1:]


def layer(base: Path, out: Path) -> dict:
    base, out = base.resolve(), out.resolve()
    dirty = uncommitted()
    if dirty:
        raise LayerError("LAYER_DIRTY_TREE: commit or remove these first, so that what is layered is a committed "
                         "state: " + ", ".join(dirty[:20]) + (" ..." if len(dirty) > 20 else "") +
                         "; nothing was written")
    if not (base / "README.md").is_file() or not (base / "aim" / "deploy").is_dir():
        raise LayerError(f"LAYER_BASE_NOT_RELEASE: {base} has no README.md or aim/deploy/")
    if out.exists():
        raise LayerError(f"LAYER_OUT_EXISTS: {out} already exists; choose a new folder")
    if out == base or base in out.parents or out in base.parents:
        raise LayerError("LAYER_OUT_OVERLAPS_BASE: --out must be outside --base")
    before = tree_listing(base)
    files = addon_files()
    own_tbl = sha(REPO / OWN_TABLE_DIR / "PUBLISHED_SEVERITY_TABLE_r3.json")
    own_note = sha(REPO / OWN_TABLE_DIR / "TABLE_NOTE.txt")
    if before.get(RELEASE_TABLE) == own_tbl and before.get(RELEASE_NOTE) == own_note:
        table_copy = {"used": RELEASE_TABLE, "addon_copy_layered": False}
        files = [f for f in files if not f.startswith(OWN_TABLE_DIR)]
    elif RELEASE_TABLE in before:
        raise LayerError(f"LAYER_TABLE_DIFFERS: the base's {RELEASE_TABLE} or {RELEASE_NOTE} is not the published table "
                         "the add-on scores with; two different tables would ship; nothing was written")
    else:
        table_copy = {"used": OWN_TABLE_DIR + "PUBLISHED_SEVERITY_TABLE_r3.json", "addon_copy_layered": True}
    clash = sorted(f for f in files if f in before)
    rd = (base / "README.md").read_text(encoding="utf-8")
    if ("\n" + SECTION + "\n") in ("\n" + rd):
        clash.append(f"README.md section '{SECTION}'")
    if MANIFEST in before:
        clash.append(MANIFEST)
    if clash:
        raise LayerError("LAYER_CONFLICT: the base already has " + ", ".join(clash) + "; nothing was written")
    section = readme_section()
    tmp = out.with_name(out.name + ".partial")
    if tmp.exists():
        raise LayerError(f"LAYER_OUT_EXISTS: {tmp} already exists")
    try:
        shutil.copytree(base, tmp, symlinks=False, ignore=shutil.ignore_patterns(".git"))
        for f in files:
            dst = tmp / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / f, dst)
        new_readme = rd + ("" if rd.endswith("\n") else "\n") + "\n" + section
        (tmp / "README.md").write_text(new_readme, encoding="utf-8")
        from_table = REPO / "aim_harbor" / "severity_table" / "PUBLISHED_SEVERITY_TABLE_r3.json"
        addon = {f: sha(REPO / f) for f in files}
        manifest = {
            "schema": "xlnc.aim_deploy.harbor_addon_layer.v1",
            "base_listing_sha256": listing_sha(before),
            "base_files": before,
            "addon_listing_sha256": listing_sha(addon),
            "addon_files": addon,
            "readme": {"base_sha256": before["README.md"], "section_sha256": hashlib.sha256(section.encode()).hexdigest(),
                       "layered_sha256": sha(tmp / "README.md")},
            "published_severity_table_sha256": sha(from_table),
            "severity_table_copy": table_copy,
            "note": "Base files are unchanged except README.md, which gains the add-on section at its end.",
        }
        (tmp / MANIFEST).write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        if tree_listing(base) != before:
            raise LayerError("LAYER_BASE_CHANGED: the base changed during layering; discard the output")
        for f, h in before.items():
            if f != "README.md" and sha(tmp / f) != h:
                raise LayerError(f"LAYER_COPY_MISMATCH: {f}")
        for f, h in addon.items():
            if sha(tmp / f) != h:
                raise LayerError(f"LAYER_COPY_MISMATCH: {f}")
        if uncommitted():
            raise LayerError("LAYER_DIRTY_TREE: the add-on changed during layering; discard the output")
        tmp.rename(out)
    except BaseException:
        # leave the partial folder for inspection (delete nothing); it is named *.partial and never used
        raise
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Layer the Harbor add-on onto a release tree, into a new folder.")
    ap.add_argument("--base", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    try:
        m = layer(a.base, a.out)
    except LayerError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(f"layered {len(m['addon_files'])} add-on files onto {len(m['base_files'])} base files -> {a.out}")
    print(f"base listing sha256 {m['base_listing_sha256']}; add-on listing sha256 {m['addon_listing_sha256']}; "
          f"README {m['readme']['base_sha256'][:16]} -> {m['readme']['layered_sha256'][:16]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
