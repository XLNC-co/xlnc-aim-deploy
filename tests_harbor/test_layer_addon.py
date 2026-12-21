"""harbor/layer_addon.py: the Harbor add-on layered onto a release tree, into a new folder. $0, no Docker, no key.

The real base (the release tree) is not read here; this rehearses on this repository's own development copy of the
release base (the base files committed at HEAD, BASE_PATHS, with README.md cut just before the add-on section),
exported read-only with `git archive` and pinned by the sha256 of its file listing. The dirty-tree refusals run on a
throwaway local clone, never on this checkout.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys

import pytest

from aim_harbor import paths
from test_addon_manifest import check_tree, in_development_checkout, shipped_files   # tests_harbor/ is on sys.path

REPO = paths.REPO_ROOT
sys.path.insert(0, str(REPO / "harbor"))
import layer_addon as L  # noqa: E402

pytestmark = pytest.mark.skipif(not in_development_checkout(),
                                reason="development checkout only: needs this repository's history and excluded files")

# The release base by content: sha256 of its "<sha256>  <path>" listing (125 files), the same hash the manifest records
# as base_listing_sha256 when the add-on is layered onto the release base. A development copy that drifts from the
# release base fails here instead of passing silently.
RELEASE_BASE_LISTING_SHA256 = "298a7200abe1cd072bf4265d348b54d61d0cbcf6826514d5a4a65ddb4107bd24"
BASE_PATHS = ("LICENSE", "NOTICE", "TRADEMARK.md", "requirements.txt", "README.md", "aim", "data", "docs/CERTAINTY.md",
              "packs", "tests", "tools", "ui")
MANIFEST_KEYS = {"schema", "base_listing_sha256", "base_files", "addon_listing_sha256", "addon_files", "readme",
                 "published_severity_table_sha256", "severity_table_copy", "note"}


@pytest.fixture
def base(tmp_path):
    root = tmp_path / "base"
    root.mkdir()
    arc = subprocess.run(["git", "archive", "--format=tar", "HEAD", "--", *BASE_PATHS], cwd=REPO, capture_output=True,
                         check=True)
    subprocess.run(["tar", "-x", "-C", str(root)], input=arc.stdout, check=True)
    readme = root / "README.md"                       # the base README: this README up to the add-on section
    text = readme.read_text(encoding="utf-8")
    readme.write_text(text[:text.index("\n" + L.SECTION + "\n")], encoding="utf-8")
    assert L.listing_sha(L.tree_listing(root)) == RELEASE_BASE_LISTING_SHA256
    return root


def _listing(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _no_commit_and_no_path(text: str, *folders) -> None:
    """The manifest text names no commit of this repository (full id or a 12-hex prefix), holds no 40-hex id at all,
    and holds no absolute path, home folder or build folder."""
    assert not re.search(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", text)
    commits = subprocess.run(["git", "rev-list", "--all"], cwd=REPO, capture_output=True, text=True,
                             check=True).stdout.split()
    assert commits and not [c for c in commits if c[:12] in text]
    assert '"/' not in text and "/Users/" not in text and "/home/" not in text and "~/" not in text
    for f in folders:
        assert str(f) not in text and str(f.resolve()) not in text, f
    assert REPO.name not in text and "commit" not in text and "base_path" not in text


def test_layered_tree_is_the_base_plus_the_addon_and_passes_its_tests(base, tmp_path):
    before = _listing(base)
    out = tmp_path / "layered"
    m = L.layer(base, out)
    assert _listing(base) == before                                   # the base is never written
    got = _listing(out)
    for f, h in before.items():                                       # every base file kept; only README gains
        assert f in got and (got[f] == h or f == "README.md"), f
    rd_base, rd_out = (base / "README.md").read_text(), (out / "README.md").read_text()
    assert rd_out.startswith(rd_base) and rd_out[len(rd_base):].lstrip("\n").startswith(L.SECTION)
    assert rd_out == (REPO / "README.md").read_text()                 # same README as this branch, by construction
    added = set(got) - set(before)
    assert added == set(m["addon_files"]) | {L.MANIFEST}
    assert added - {L.MANIFEST} <= set(shipped_files())
    man = json.loads((out / L.MANIFEST).read_text())
    assert set(man) == MANIFEST_KEYS
    assert man["base_files"] == before and man["base_listing_sha256"] == L.listing_sha(before)
    assert man["base_listing_sha256"] == RELEASE_BASE_LISTING_SHA256
    assert man["addon_listing_sha256"] == L.listing_sha(man["addon_files"])
    assert man["published_severity_table_sha256"].startswith("1976bc0d")
    assert all(got[f] == h for f, h in man["addon_files"].items())
    _no_commit_and_no_path((out / L.MANIFEST).read_text(), REPO, base, tmp_path)
    for e in L.excludes():                                            # development-only files are not layered
        assert not (out / e.rstrip("/")).exists(), e
    # In the layered tree: the release's own unittests, then the add-on's imports and fast tests.
    r = subprocess.run([str(REPO / ".venv" / "bin" / "python"), "-B", "-m", "unittest", "discover", "-s", "tests"],
                       cwd=out, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-3000:]
    check_tree(out, tmp_path, skip={"tests_harbor/test_addon_manifest.py", "tests_harbor/test_layer_addon.py"})


def test_refuses_a_base_that_already_has_an_addon_path(base, tmp_path):
    (base / "harbor").mkdir()
    (base / "harbor" / "MODULE.md").write_text("x")
    with pytest.raises(L.LayerError, match="LAYER_CONFLICT: .*harbor/MODULE.md"):
        L.layer(base, tmp_path / "out")
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.partial").exists()


def test_refuses_a_base_readme_that_already_has_the_section(base, tmp_path):
    with (base / "README.md").open("a") as fh:
        fh.write("\n" + L.SECTION + "\n\nold\n")
    with pytest.raises(L.LayerError, match="LAYER_CONFLICT: .*README.md section"):
        L.layer(base, tmp_path / "out")


def test_refuses_an_existing_out_folder_and_a_non_release_base(base, tmp_path):
    (tmp_path / "out").mkdir()
    with pytest.raises(L.LayerError, match="LAYER_OUT_EXISTS"):
        L.layer(base, tmp_path / "out")
    with pytest.raises(L.LayerError, match="LAYER_BASE_NOT_RELEASE"):
        L.layer(tmp_path / "out", tmp_path / "out2")


def _release_table(base, tamper=False):
    """The release tree ships the published table as ui/severity_table/; write the add-on's bytes there (the same
    bytes, or a tampered copy)."""
    d = base / "ui" / "severity_table"
    d.mkdir(parents=True, exist_ok=True)
    src = REPO / "aim_harbor" / "severity_table"
    raw = (src / "PUBLISHED_SEVERITY_TABLE_r3.json").read_bytes()
    (d / "PUBLISHED_SEVERITY_TABLE.json").write_bytes(raw.replace(b"-1.337696615044813", b"-1.0") if tamper else raw)
    (d / "TABLE_NOTE.txt").write_bytes((src / "TABLE_NOTE.txt").read_bytes())


def test_one_table_copy_when_the_release_ships_the_same_published_table(base, tmp_path):
    _release_table(base)
    out = tmp_path / "layered"
    m = L.layer(base, out)
    assert m["severity_table_copy"] == {"used": L.RELEASE_TABLE, "addon_copy_layered": False}
    assert not (out / "aim_harbor" / "severity_table").exists()                   # one copy: the release's
    tables = [p for p in out.rglob("*.json")
              if hashlib.sha256(p.read_bytes()).hexdigest() == m["published_severity_table_sha256"]]
    assert [p.relative_to(out).as_posix() for p in tables] == [L.RELEASE_TABLE]
    probe = ("from aim_harbor import severity_table as ST; print(ST.TABLE_FILE.relative_to(ST._RELEASE_DIR.parents[1]));"
             "print(ST.severities_for(['mistral-small-3-2-24b-instruct'], 'L10'))")
    r = subprocess.run([str(REPO / ".venv" / "bin" / "python"), "-B", "-c", probe], cwd=out, capture_output=True,
                       text=True, env={"PYTHONPATH": str(out), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[0] == L.RELEASE_TABLE
    check_tree(out, tmp_path, skip={"tests_harbor/test_addon_manifest.py", "tests_harbor/test_layer_addon.py"})


def test_refuses_a_release_table_that_differs(base, tmp_path):
    _release_table(base, tamper=True)
    with pytest.raises(L.LayerError, match="LAYER_TABLE_DIFFERS"):
        L.layer(base, tmp_path / "out")
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.partial").exists()


def test_the_addon_copy_is_layered_when_the_release_ships_no_table(base, tmp_path):
    shutil.rmtree(base / "ui" / "severity_table")
    m = L.layer(base, tmp_path / "layered")
    assert m["severity_table_copy"] == {"used": L.OWN_TABLE_DIR + "PUBLISHED_SEVERITY_TABLE_r3.json",
                                        "addon_copy_layered": True}
    assert (tmp_path / "layered" / L.OWN_TABLE_DIR / "PUBLISHED_SEVERITY_TABLE_r3.json").is_file()


# ------------------------------------------------------------------------------------- only a committed state is layered
@pytest.fixture
def clone(tmp_path, monkeypatch):
    """A throwaway local clone of this repository at its HEAD (no network), with layer_addon pointed at it."""
    c = tmp_path / "clone"
    subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", str(REPO), str(c)], check=True, capture_output=True)
    monkeypatch.setattr(L, "REPO", c)
    assert L.uncommitted() == []
    return c


def _git(c, *args):
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args], cwd=c, check=True,
                   capture_output=True)


def test_a_committed_clone_layers_and_its_manifest_names_no_commit_or_path(clone, base, tmp_path):
    out = tmp_path / "layered"
    m = L.layer(base, out)
    text = (out / L.MANIFEST).read_text()
    assert set(json.loads(text)) == MANIFEST_KEYS
    assert m["addon_listing_sha256"] == L.listing_sha(m["addon_files"])
    _no_commit_and_no_path(text, REPO, clone, base, tmp_path)


def test_refuses_uncommitted_changes_to_a_shipped_file(clone, base, tmp_path):
    f = clone / "aim_harbor" / "paths.py"
    f.write_text(f.read_text() + "# changed\n")
    with pytest.raises(L.LayerError, match=r"LAYER_DIRTY_TREE: .*M aim_harbor/paths\.py"):
        L.layer(base, tmp_path / "out")
    _git(clone, "add", "aim_harbor/paths.py")                          # staged but not committed: still refused
    with pytest.raises(L.LayerError, match=r"LAYER_DIRTY_TREE: .*aim_harbor/paths\.py"):
        L.layer(base, tmp_path / "out")
    _git(clone, "reset", "--hard", "--quiet")
    (clone / "harbor" / "MODULE.md").unlink()                          # a deleted shipped file
    with pytest.raises(L.LayerError, match=r"LAYER_DIRTY_TREE: .*D harbor/MODULE\.md"):
        L.layer(base, tmp_path / "out")
    _git(clone, "reset", "--hard", "--quiet")
    with (clone / "README.md").open("a") as fh:                        # the README section ships too
        fh.write("\nmore\n")
    with pytest.raises(L.LayerError, match=r"LAYER_DIRTY_TREE: .*M README\.md"):
        L.layer(base, tmp_path / "out")
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.partial").exists()


def test_refuses_an_untracked_file_under_a_shipped_path(clone, base, tmp_path):
    (clone / "aim_harbor" / "stray_untracked.py").write_text("x = 1\n")
    (clone / "docs" / "screenshots" / "stray.png").write_bytes(b"\x89PNG")
    with pytest.raises(L.LayerError, match=r"LAYER_DIRTY_TREE: .*\?\? aim_harbor/stray_untracked\.py"):
        L.layer(base, tmp_path / "out")
    assert not (tmp_path / "out").exists() and not (tmp_path / "out.partial").exists()
    (clone / "aim_harbor" / "stray_untracked.py").unlink()
    (clone / "docs" / "screenshots" / "stray.png").unlink()
    # an ignored file is neither refused nor layered; a change to a development-only (excluded) file does not ship
    (clone / "aim_harbor" / "__pycache__").mkdir()
    (clone / "aim_harbor" / "__pycache__" / "x.cpython-312.pyc").write_bytes(b"\0")
    dev_only = clone / L.excludes()[0]
    dev_only.write_text(dev_only.read_text() + "# changed\n")
    m = L.layer(base, tmp_path / "out")
    assert not [f for f in m["addon_files"] if "__pycache__" in f or f == L.excludes()[0]]
    assert not (tmp_path / "out" / "aim_harbor" / "__pycache__").exists()
