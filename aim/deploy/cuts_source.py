"""AIM Deploy: the MHC cut points for all levels (cut set of 2026-11-04). Reads local files only; no network.

The certified cut loader (rules K1-K8 of the cut-loader spec, listed below). It REPLACES the
earlier CUTS_SOURCE_PENDING behavior (an earlier version of the cut-loader spec): a cut file is loaded only when it is the one file the
cut cert names, and anything else refuses with a typed CertifiedCutsRefused. There is NO fallback to mock cuts.

  K1  load_certified_cuts reads the pins file (CUTS_CERT_PINS.json, sha-pinned in SOURCES.json) and loads the cut file
      ONLY when its sha256 == CUT_FILE_SHA256 (9688a39b...). The three cert files are pinned by sha256 (prefixes
      6da0b48c, 84d52056, 7c049d66 today): a prefix-only pin is accepted as config and refuses to load
      (CUT_CERT_PIN_NOT_FULL) until the full files arrive and their full sha256 is written in the pins file.
  K2  Each cut carries its status and basis (CUT_STATUS_BASIS) and the cert's C6 scope label, WORD FOR WORD: a required
      pins field that must occur verbatim in a pinned cert file. Absent, it refuses (CUT_C6_SCOPE_LABEL_MISSING); no
      paraphrase is written here.
  K5  Cut SEs are the file's values as given. No 0.19 link SE is added (the link term belongs to judge severity cells,
      never to cuts).
  K6  lower_cuts keys are cast to int and must be exactly 8..13; values finite and strictly increasing.
  K8  The frame sha (pins file_fields.frame, a dotted path; frame_of_record.sha256 in the final_v2 cut file) must equal
      CUT_FRAME_SHA256 (775ed8c5..., full length).
  final_v2 field map: lower_cuts at deploy_levelcuts.lower_cuts (string keys, cast to int), cut SEs at cuts[].se_cut,
      the per-cut rows at cuts (boundary, value_logit, status, status_source; each row must match the pinned status
      table and the lower cut exactly, CUT_ROW_MISMATCH), the C6 label at frame_cert.c6_scope_label_verbatim. The cert
      SUMS file lists RAW_RESPONSE.json, which was not shipped; the loader never requires it.
  K7  CertifiedCuts is a class of its own, never LevelCuts (the mock-cut class of the full AIM code, not part of this release).
      Exports (CertifiedCuts.export_rows) show the status and basis words only, never credential language.

PendingCuts is now only the span-only sentinel (span_only_cuts(), status CERTIFIED_CUTS_NOT_LOADED): a selector built
without certified cuts can still select by span, and every theta-to-level mapping
refuses with the typed CutsPending. A pending real_cuts.json is NOT certified, so loading it refuses. This release's
pending status value is CUTS_SOURCE_PENDING: a cut file that is not the certified file and carries that status refuses
as CUTS_PENDING_NOT_CERTIFIED, and one that carries any other status, or none, refuses as CUT_FILE_SHA_MISMATCH.

Pure apart from reading the named files; no network, model, key or DB.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

CUTS_SOURCE_PENDING = "CUTS_SOURCE_PENDING"       # this release's pending status value; any other status refuses as CUT_FILE_SHA_MISMATCH
CERTIFIED_CUTS_NOT_LOADED = "CERTIFIED_CUTS_NOT_LOADED"             # the span-only sentinel's status
CUTS_SCHEMA = "aim.deploy.real_cuts.v1"
PINS_SCHEMA = "aim.deploy.cuts_cert_pins.v1"
PINS_FILE = "CUTS_CERT_PINS.json"
CUT_ORDERS = (8, 9, 10, 11, 12, 13)
CUT_FILE_SHA256 = "9688a39b33eb51f6a3d2fd2161080c4078ab85e0c231f37339d31f3b74b61b3b"        # K1
CUT_CERT_SHA256_PREFIXES = ("6da0b48c", "84d52056", "7c049d66")                              # K1
CUT_FRAME_SHA256_PREFIX = "775ed8c5"                                                         # K8
# K8 at full precision: the frame of record the cut file names (frame_of_record.sha256 in the cut file, which the cut
# cert names by sha 9688a39b...). final_v2 swap, 2026-11-04.
CUT_FRAME_SHA256 = "775ed8c5f659817e7aab3bc87f0d578ea2cc1e6f29f0cf20f965c78109a6401f"
# The cut file's field names (final_v2 swap): dotted paths into the file. "rows[].field" maps the per-cut rows to
# {lower_cut_of_order: field}. Written to CUTS_CERT_PINS.json file_fields by the builder.
CUT_ROWS_ORDER_KEY = "lower_cut_of_order"
FRAME_CERT_BASIS = "frame cert 2f357356"
OWN_BASIS = "own evidence"
# K2, as the cut-loader spec relays the cut certificate. Key = the order whose lower cut it is.
CUT_STATUS_BASIS = {
    8: ("7|8", "EXPLORATORY", OWN_BASIS),
    9: ("8|9", "TENTATIVE", OWN_BASIS),
    10: ("9|10", "TENTATIVE", OWN_BASIS),
    11: ("10|11", "TENTATIVE", FRAME_CERT_BASIS),
    12: ("11|12", "EXPLORATORY", FRAME_CERT_BASIS),
    13: ("12|13", "EXPLORATORY", OWN_BASIS),
}
CUT_STATUSES = ("EXPLORATORY", "TENTATIVE")
EXPORT_NO_CREDENTIAL_RULE = ("K7: exports carry each cut's status and basis words only; no export states a credential "
                             "from a cut's status.")
BANNED_EXPORT_WORDS = ("credential", "certified")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class CutsPending(ValueError):
    """A theta interval or point was mapped to MHC levels without certified cuts (span-only sentinel)."""

    def __init__(self, code: str = CERTIFIED_CUTS_NOT_LOADED, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


class CertifiedCutsRefused(ValueError):
    """K1/K2/K6: a cut file, a cert pin or the C6 label failed; typed, and never answered with mock cuts."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


CutsSourceInvalid = CertifiedCutsRefused       # earlier name, kept for callers that caught it


@dataclass(frozen=True)
class PendingCuts:
    """The span-only sentinel: no certified cuts are loaded. Every mapping call refuses (CutsPending)."""
    status: str = CERTIFIED_CUTS_NOT_LOADED
    lower_cuts: Mapping = None
    note: str = ""
    file_sha256: Optional[str] = None

    def _refuse(self, what: str):
        raise CutsPending(self.status, f"{what}: no certified cuts are loaded (cuts_source.load_certified_cuts); "
                                       f"select by span instead (span-based judge selection)")

    def order_of(self, x: float) -> int:
        self._refuse("order_of")

    def lower(self, k: int):
        self._refuse("lower")

    def upper(self, k: int):
        self._refuse("upper")


def span_only_cuts() -> PendingCuts:
    return PendingCuts(lower_cuts={k: None for k in CUT_ORDERS},
                       note="span-only: no certified cut file loaded; theta-to-level mapping refuses")


def refuse_if_pending(cuts, what: str) -> None:
    """Raise CutsPending when `cuts` is the span-only sentinel."""
    if isinstance(cuts, PendingCuts):
        cuts._refuse(what)


@dataclass(frozen=True)
class CertifiedCuts:
    """The cut set the cut cert names (K1-K8). Distinct from LevelCuts (mock cuts only, not in this release; K7). Same band rule as
    LevelCuts (the boundary rule): band k is [cut_k, cut_k+1), L7 open below, L13 open above."""
    lower_cuts: Mapping[int, float]
    cut_se: Optional[Mapping[int, float]]
    status_basis: Mapping[int, tuple]
    c6_scope_label: str
    file_sha256: str
    cert_sha256: tuple
    frame_sha256: Optional[str] = None
    status_source: Optional[Mapping[int, str]] = None   # the cut file's per-cut status_source, verbatim


    def _sorted(self):
        ks = sorted(self.lower_cuts)
        return ks, [float(self.lower_cuts[k]) for k in ks]

    def lower(self, k: int) -> Optional[float]:
        return None if k == 7 else float(self.lower_cuts[k])

    def upper(self, k: int) -> Optional[float]:
        return None if k == 13 else float(self.lower_cuts[k + 1])

    def order_of(self, x: float) -> int:
        _, vals = self._sorted()
        return 7 + bisect.bisect_right(vals, x)

    def se(self, k: int) -> Optional[float]:
        """K5: the file's cut SE for order k, as given (no 0.19 link term)."""
        return None if self.cut_se is None else float(self.cut_se[k])

    def status(self, k: int) -> str:
        return self.status_basis[k][1]

    def basis(self, k: int) -> str:
        return self.status_basis[k][2]

    def export_rows(self) -> list:
        """K7: one row per cut: order, boundary, lower_cut, cut_se, status, basis, scope_label (the cert's C6 words,
        verbatim). Never credential language."""
        return [{"order": k, "boundary": self.status_basis[k][0], "lower_cut": float(self.lower_cuts[k]),
                 "cut_se": self.se(k), "status": self.status(k), "basis": self.basis(k),
                 "status_source": None if self.status_source is None else self.status_source[k],
                 "scope_label": self.c6_scope_label} for k in sorted(self.lower_cuts)]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _int_keys(m, what: str) -> dict:
    """K6: keys cast to int; exactly 8..13."""
    if not isinstance(m, Mapping):
        raise CertifiedCutsRefused("CUT_KEYS", f"{what} must be an object keyed by order")
    out = {}
    for k, v in m.items():
        try:
            ik = int(k)
        except (TypeError, ValueError):
            raise CertifiedCutsRefused("CUT_KEYS", f"{what} key {k!r} is not an int order") from None
        if isinstance(k, bool) or str(ik) != str(k).strip() or ik in out:
            raise CertifiedCutsRefused("CUT_KEYS", f"{what} key {k!r} is not a plain int order")
        out[ik] = v
    if sorted(out) != list(CUT_ORDERS):
        raise CertifiedCutsRefused("CUT_KEYS", f"{what} must give exactly orders {list(CUT_ORDERS)}, got {sorted(out)}")
    return out


def resolve_field(obj, path: Optional[str]):
    """The value at a dotted path in the cut file ("a.b.c"); "rows[].field" maps the list at "rows" to
    {row[CUT_ROWS_ORDER_KEY]: row[field]} (string keys, so _int_keys casts them as it does lower_cuts). A missing step
    gives None (the caller refuses)."""
    if path is None:
        return None
    cur = obj
    head, sep, tail = path.partition("[].")
    for part in head.split("."):
        if not isinstance(cur, Mapping) or part not in cur:
            return None
        cur = cur[part]
    if not sep:
        return cur
    if not isinstance(cur, list) or not all(isinstance(r, Mapping) for r in cur):
        return None
    out = {}
    for r in cur:
        if CUT_ROWS_ORDER_KEY not in r or tail not in r:
            return None
        out[str(r[CUT_ROWS_ORDER_KEY])] = r[tail]
    return out


def parse_cut_values(obj, *, cut_se_field: Optional[str] = None, lower_cuts_field: str = "lower_cuts") -> tuple:
    """K6/K5: (lower_cuts {int: float}, cut_se {int: float} or None) from the cut file object. Refuses: CUT_KEYS,
    CUT_NOT_FINITE, CUT_NOT_INCREASING, CUT_SE_INVALID. Values are taken as given, at full precision. Field names are
    dotted paths (resolve_field)."""
    if not isinstance(obj, Mapping):
        raise CertifiedCutsRefused("CUT_FILE_SHAPE", type(obj).__name__)
    lc = _int_keys(resolve_field(obj, lower_cuts_field), lower_cuts_field)
    for k, v in lc.items():
        if not _num(v):
            raise CertifiedCutsRefused("CUT_NOT_FINITE", f"lower_cuts[{k}] = {v!r}")
    vals = [float(lc[k]) for k in CUT_ORDERS]
    if any(b <= a for a, b in zip(vals, vals[1:])):
        raise CertifiedCutsRefused("CUT_NOT_INCREASING", f"{vals}")
    se = None
    if cut_se_field is not None:
        se = _int_keys(resolve_field(obj, cut_se_field), cut_se_field)
        for k, v in se.items():
            if not _num(v) or v < 0:
                raise CertifiedCutsRefused("CUT_SE_INVALID", f"{cut_se_field}[{k}] = {v!r}")
        se = {k: float(v) for k, v in se.items()}
    return {k: float(lc[k]) for k in CUT_ORDERS}, se


def check_cut_rows(obj, rows_field: str, lower_cuts: Mapping[int, float]) -> dict:
    """K2 against the file: every per-cut row (rows_field, e.g. "cuts") has order 8..13 once, the pinned boundary and
    status (CUT_STATUS_BASIS), and value_logit equal to the lower cut exactly. Returns {order: status_source}."""
    rows = resolve_field(obj, rows_field)
    if not isinstance(rows, list):
        raise CertifiedCutsRefused("CUT_ROW_MISMATCH", f"{rows_field} is not a list of cut rows")
    seen = {}
    for r in rows:
        k = r.get(CUT_ROWS_ORDER_KEY) if isinstance(r, Mapping) else None
        if isinstance(k, bool) or not isinstance(k, int) or k not in CUT_STATUS_BASIS or k in seen:
            raise CertifiedCutsRefused("CUT_ROW_MISMATCH", f"row order {k!r}")
        b, st, _ = CUT_STATUS_BASIS[k]
        if r.get("boundary") != b or r.get("status") != st or r.get("value_logit") != lower_cuts[k]:
            raise CertifiedCutsRefused("CUT_ROW_MISMATCH", f"order {k}: {r.get('boundary')!r} {r.get('status')!r} "
                                       f"{r.get('value_logit')!r} vs pinned {b} {st} {lower_cuts[k]!r}")
        src = r.get("status_source")
        if not isinstance(src, str) or not src.strip():
            raise CertifiedCutsRefused("CUT_ROW_MISMATCH", f"order {k}: status_source missing")
        seen[k] = src
    if sorted(seen) != list(CUT_ORDERS):
        raise CertifiedCutsRefused("CUT_ROW_MISMATCH", f"rows give orders {sorted(seen)}")
    return seen


def check_pins(pins: Mapping) -> None:
    """The pins file content (K1, K2): schema; the cut file sha is CUT_FILE_SHA256; the cert pins start with the three
    named prefixes; the status/basis table equals CUT_STATUS_BASIS. Prefix-only cert pins pass here (config is
    accepted now); load_certified_cuts refuses them."""
    if not isinstance(pins, Mapping) or pins.get("schema") != PINS_SCHEMA:
        raise CertifiedCutsRefused("PINS_SCHEMA", repr(pins.get("schema") if isinstance(pins, Mapping) else pins))
    if pins.get("cut_file_sha256") != CUT_FILE_SHA256:
        raise CertifiedCutsRefused("PINS_CUT_FILE_SHA", f"{pins.get('cut_file_sha256')!r} != {CUT_FILE_SHA256}")
    certs = pins.get("cert_files")
    if not isinstance(certs, list) or len(certs) != len(CUT_CERT_SHA256_PREFIXES):
        raise CertifiedCutsRefused("PINS_CERT_FILES", "three cert pins required")
    for want, c in zip(CUT_CERT_SHA256_PREFIXES, certs):
        h = c.get("sha256") if isinstance(c, Mapping) else None
        if not isinstance(h, str) or not h.startswith(want) or not re.fullmatch(r"[0-9a-f]{8,64}", h):
            raise CertifiedCutsRefused("PINS_CERT_PREFIX", f"{h!r} does not start with {want}")
    sb = _int_keys(pins.get("status_basis"), "status_basis")
    for k, v in sb.items():
        if not isinstance(v, Mapping) or (v.get("boundary"), v.get("status"), v.get("basis")) != CUT_STATUS_BASIS[k]:
            raise CertifiedCutsRefused("PINS_STATUS_BASIS", f"order {k}: {v!r} != {CUT_STATUS_BASIS[k]}")
    if pins.get("frame_sha256_prefix") != CUT_FRAME_SHA256_PREFIX:
        raise CertifiedCutsRefused("PINS_FRAME", repr(pins.get("frame_sha256_prefix")))


def load_certified_cuts(directory: Path, pins: Mapping) -> CertifiedCuts:
    """K1-K7, in this order, each a typed CertifiedCutsRefused and never a fallback:
      pins content (check_pins); cut file present (CUT_FILE_MISSING); a pending file (CUTS_PENDING_NOT_CERTIFIED) or
      any other sha (CUT_FILE_SHA_MISMATCH); every cert pin full length (CUT_CERT_PIN_NOT_FULL); every cert file present
      (CUT_CERT_MISSING) with that sha (CUT_CERT_SHA_MISMATCH); the C6 scope label present (CUT_C6_SCOPE_LABEL_MISSING)
      and verbatim in a cert file or equal to the cut file's named label field (CUT_C6_SCOPE_LABEL_NOT_IN_CERT); then
      the values (parse_cut_values at the pinned field paths), the per-cut rows against the pinned status table
      (check_cut_rows, CUT_ROW_MISMATCH) and, when the pins name a frame field, the frame sha equal to CUT_FRAME_SHA256
      at full length (CUT_FRAME). Only the three pinned cert files are read; the cert SUMS file's RAW_RESPONSE.json
      line is never required."""
    check_pins(pins)
    directory = Path(directory)
    path = directory / pins["cut_file"]
    if not path.is_file():
        raise CertifiedCutsRefused("CUT_FILE_MISSING", str(path.name))
    data = path.read_bytes()
    got = _sha(data)
    if got != CUT_FILE_SHA256:
        try:
            pending = json.loads(data.decode("utf-8")).get("status") == CUTS_SOURCE_PENDING
        except (ValueError, AttributeError, UnicodeDecodeError):
            pending = False
        if pending:
            raise CertifiedCutsRefused("CUTS_PENDING_NOT_CERTIFIED", f"{path.name} is {CUTS_SOURCE_PENDING}; "
                                       f"pending is not certified (want sha256 {CUT_FILE_SHA256})")
        raise CertifiedCutsRefused("CUT_FILE_SHA_MISMATCH", f"{path.name}: {got} != {CUT_FILE_SHA256}")
    cert_dir = directory / pins["cert_dir"]
    cert_texts, cert_shas = [], []
    for c in pins["cert_files"]:
        if not _HEX64.match(c["sha256"]):
            raise CertifiedCutsRefused("CUT_CERT_PIN_NOT_FULL", f"{c['sha256']!r}: write the full sha256 once the cert "
                                                               f"file is here")
        p = cert_dir / str(c.get("name") or "")
        if not c.get("name") or not p.is_file():
            raise CertifiedCutsRefused("CUT_CERT_MISSING", str(c.get("name")))
        b = p.read_bytes()
        if _sha(b) != c["sha256"]:
            raise CertifiedCutsRefused("CUT_CERT_SHA_MISMATCH", f"{c['name']}: {_sha(b)} != {c['sha256']}")
        cert_texts.append(b.decode("utf-8", errors="strict"))
        cert_shas.append(c["sha256"])
    obj = json.loads(data.decode("utf-8"))
    fields = pins.get("file_fields") or {}
    label = pins.get("c6_scope_label")
    if not isinstance(label, str) or not label.strip():
        raise CertifiedCutsRefused("CUT_C6_SCOPE_LABEL_MISSING", "copy the cert's C6 scope label word for word")
    # Verbatim in a pinned cert file, or equal to the label field of the cut file the cert names by sha (final_v2: the
    # cert files do not repeat the words; the cut file carries them at frame_cert.c6_scope_label_verbatim).
    in_cut_file = fields.get("c6_scope_label") and resolve_field(obj, fields["c6_scope_label"]) == label
    if not in_cut_file and not any(label in t for t in cert_texts):
        raise CertifiedCutsRefused("CUT_C6_SCOPE_LABEL_NOT_IN_CERT", "the label must occur verbatim in a pinned cert "
                                                                     "or equal the cut file's named label field")
    lc, se = parse_cut_values(obj, cut_se_field=fields.get("cut_se"),
                              lower_cuts_field=fields.get("lower_cuts") or "lower_cuts")
    sources = check_cut_rows(obj, fields["cut_rows"], lc) if fields.get("cut_rows") else None
    frame = None
    if fields.get("frame"):
        frame = resolve_field(obj, fields["frame"])
        if frame != CUT_FRAME_SHA256:
            raise CertifiedCutsRefused("CUT_FRAME", f"{frame!r} is not {CUT_FRAME_SHA256}")
    sb = {k: CUT_STATUS_BASIS[k] for k in CUT_ORDERS}
    return CertifiedCuts(lower_cuts=lc, cut_se=se, status_basis=sb, c6_scope_label=label, file_sha256=got,
                         cert_sha256=tuple(cert_shas), frame_sha256=frame, status_source=sources)


__all__ = ["CUTS_SOURCE_PENDING", "CERTIFIED_CUTS_NOT_LOADED", "CUTS_SCHEMA", "PINS_SCHEMA", "PINS_FILE",
           "CUT_ORDERS", "CUT_FILE_SHA256", "CUT_CERT_SHA256_PREFIXES", "CUT_FRAME_SHA256_PREFIX", "CUT_FRAME_SHA256",
           "CUT_STATUS_BASIS", "resolve_field", "check_cut_rows",
           "CutsPending", "CertifiedCutsRefused", "CutsSourceInvalid", "PendingCuts", "span_only_cuts",
           "refuse_if_pending", "CertifiedCuts", "parse_cut_values", "check_pins", "load_certified_cuts"]
