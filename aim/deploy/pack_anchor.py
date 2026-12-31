# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The release anchor: the sha256 of the packs/INDEX.json that this release shipped, held outside packs/.

packs/INDEX.json fixes every manifest and each manifest fixes its files, but nothing inside packs/ fixes the index:
an edit of a pack that also corrects the manifest and the index agrees with itself. `packs verify`, the doctor and the
run record compare the index with this value. A new release of the packs changes INDEX_SHA256 and the pin in
tests/test_pack_index.py together. In a tree where you added a pack or changed a pack's status, the index is no longer
the released one and does not match.

The anchor shows a change to the packs. It is not a signature: a person who can edit this file can change it too.
Compare it with the value in a copy of the release that you got another way.
"""
from __future__ import annotations

from pathlib import Path

from aim.deploy.pack_index import INDEX_FILE, sha256_bytes

INDEX_SHA256 = "f29a3aaf37dbcf5421bcf34fd3b8dd8744e527e85ce6878b4948db2b70ca478d"


def check(root) -> dict:
    """{index_sha256, anchor_sha256, anchor_match, line} of the index under root. index_sha256 is None when the file
    cannot be read, and that is no match."""
    try:
        found = sha256_bytes((Path(root) / INDEX_FILE).read_bytes())
    except OSError:
        found = None
    match = found == INDEX_SHA256
    if found is None:
        line = "%s could not be read, so it DOES NOT MATCH the release anchor %s" % (INDEX_FILE, INDEX_SHA256)
    elif match:
        line = "%s sha256 %s: matches the release anchor" % (INDEX_FILE, found)
    else:
        line = "%s sha256 %s: DOES NOT MATCH the release anchor %s" % (INDEX_FILE, found, INDEX_SHA256)
    return {"index_sha256": found, "anchor_sha256": INDEX_SHA256, "anchor_match": match, "line": line}
