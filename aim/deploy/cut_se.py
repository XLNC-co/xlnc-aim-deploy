"""AIM Deploy Mode 1: the cut SE file and its certification gate. Pure, no network, no model, no key, no DB.

The ladder tests each cut with the combined SE, sqrt(SE_test^2 + se_cut^2). The se_cut values come ONLY from the cut SE file
`data/cut_se_cert_r2.json`, and only when that file names the certification it was built from, by id and by full
sha256. There is no fallback to any other cut SE and no default value. A missing file, a missing or different certification
id, a different sha, or any value or label that differs from the certification refuses with a typed CutSeRefused.

What the certification says (r2 addendum; the refit limit is worded as in the record of the Dec 11 rerun on a Mac) is PACK_WORDING below,
quoted byte for byte from the sealed certification text. The cut SEs are of three kinds:
  L10 and L11 cuts: TENTATIVE. L12 cut: EXPLORATORY. These three enter the ladder test.
  L8, L9 and L13 cuts: display beside the location only. The file carries their cut values, their status words and, flagged
  display_only, the cut SE that the pack shows for them (display_cut_se). It is not a cut SE the ladder can use: se(k) is None
  there, the ladder refuses those levels, and no claim uses it. Every key in the file is checked: an unknown key refuses.
A band takes the weaker of its two bounding cuts: the L10 band is TENTATIVE, the L11 and L12 bands are EXPLORATORY. A claim at
a level carries its band label on the claim itself. TENTATIVE and EXPLORATORY are never final and are never called a pin.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from aim.deploy import cuts_source as CS

SCHEMA = "aim.deploy.cut_se.v1"
DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "cut_se_cert_r2.json"

# The certification this file is built from (r2 addendum). Ids and full sha256 values.
CERT_ID = "item10_cut_se_cert_r2_2026-12-10"
CERT_SHA256 = "f3bba4800582dbf0ddda14093e1b66dda2c66cb9d9b388221eb6baa60e044422"           # SHA256SUMS of the r2 folder
CERT_R1_SHA256 = "98547fc9c458c51a7919a310896b1201cc3d74bda1af049715a3b0d2e58a3d85"        # SHA256SUMS of the r1 folder
REAL_CUTS_SHA256 = "9688a39b33eb51f6a3d2fd2161080c4078ab85e0c231f37339d31f3b74b61b3b"      # the cut file the SEs belong to
FRAME_SHA256 = "775ed8c5f659817e7aab3bc87f0d578ea2cc1e6f29f0cf20f965c78109a6401f"          # the Oct 25 calibration file (C6)
RECORD_FIT_SHA256 = "23a2ee14fdd93a6e1db7aea269f5c384de9ea9a8050a9ced612daae6b8adce56"     # the record fit rows (C6)

STATUS_TENTATIVE = "TENTATIVE"
STATUS_EXPLORATORY = "EXPLORATORY"
LADDER_LEVELS = (10, 11, 12)           # cut SE present, tested
DISPLAY_LEVELS = (8, 9, 13)            # display only: the cut SE is shown beside the cut, never used, no claim

# order -> (boundary, cut value as in the cut file, cut SE as in the certification, status that ships)
LADDER_ROWS = {
    10: ("9|10", -1.33885829110746, 0.5879, STATUS_TENTATIVE),
    11: ("10|11", -0.642123378365257, 0.4595, STATUS_TENTATIVE),
    12: ("11|12", 0.359633012707497, 0.3087, STATUS_EXPLORATORY),
}
DISPLAY_ROWS = {                       # same shape as LADDER_ROWS; the cut SE here is display only
    8: ("7|8", -2.33159005515219, 0.4822, STATUS_EXPLORATORY),
    9: ("8|9", -1.65368823056762, 0.6288, STATUS_TENTATIVE),
    13: ("12|13", 1.80897145818697, 0.2831, STATUS_EXPLORATORY),
}
DISPLAY_NOTE = ("L8, L9 and L13 are shown beside the location only. Their cut SE is display only: the ladder does not use it "
                "and no claim may use it.")
TOP_KEYS = frozenset(("schema", "cert", "scope_label", "pack_wording", "c2t_sentence", "ladder", "display_only",
                      "display_only_note"))
CERT_KEYS = frozenset(("id", "sha256", "r1_sha256", "real_cuts_sha256", "frame_sha256", "record_fit_sha256", "note"))
LADDER_ROW_KEYS = frozenset(("boundary", "cut", "cut_se", "status"))
DISPLAY_ROW_KEYS = frozenset(("boundary", "cut", "display_cut_se", "display_only", "status"))
SCOPE_LABEL = ("Exploratory linked calibration input set; cuts at L10 to L12; makes level claims at L10 and L11 only; "
               "L12 is not covered; not a credential; the renewal verdict of record (NO VERDICT) stands.")
PACK_WORDING = "Cut SEs reproduced from sealed draws by Research; refits rerun on Dec 11 and byte-identical. Not a credential."
C2T_SENTENCE = ("Cut SEs reproduced from sealed draws by Research; refits rerun on Dec 11 and byte-identical. Cut SE: combined SE of the cut (text "
                "bootstrap plus panel-composition jackknife), most likely conservative for the combined SE of (theta - cut); "
                "its size is imprecise. Mostly from one judge on the Oct 25 calibration panel. That judge is not in this "
                "release's judge pool, and its data is part of these numbers. Not a credential.")

CUT_SE_FILE_MISSING = "CUT_SE_FILE_MISSING"
CUT_SE_FILE_SHAPE = "CUT_SE_FILE_SHAPE"
CUT_SE_CERT_ID_MISSING = "CUT_SE_CERT_ID_MISSING"
CUT_SE_CERT_ID_MISMATCH = "CUT_SE_CERT_ID_MISMATCH"
CUT_SE_CERT_SHA_MISMATCH = "CUT_SE_CERT_SHA_MISMATCH"
CUT_SE_VALUE_MISMATCH = "CUT_SE_VALUE_MISMATCH"
CUT_SE_LABEL_MISMATCH = "CUT_SE_LABEL_MISMATCH"
CUT_SE_DISPLAY_ONLY_CLAIM = "CUT_SE_DISPLAY_ONLY_CLAIM"
CUT_SE_UNKNOWN_KEY = "CUT_SE_UNKNOWN_KEY"


class CutSeRefused(ValueError):
    """The cut SE file failed the certification gate. Typed, and never answered with another cut SE."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class PublicCuts(CS.CertifiedCuts):
    """CertifiedCuts built from the cut SE file. `cut_se` holds L10, L11 and L12 only; `se(k)` is None at L8, L9 and L13.
    `display_se` holds the display-only cut SE of L8, L9 and L13, shown beside the cut and never used by the ladder.
    `cut_se_cert` carries the certification id and sha256 values that the ladder gate checks."""
    cut_se_cert: Optional[Mapping[str, str]] = None
    display_se: Optional[Mapping[int, float]] = None

    def se(self, k: int) -> Optional[float]:
        if self.cut_se is None or k not in self.cut_se:
            return None
        return float(self.cut_se[k])

    def display_cut_se(self, k: int) -> Optional[float]:
        """The display-only cut SE at L8, L9 or L13 (None elsewhere). Never a claim input."""
        if self.display_se is None or k not in self.display_se:
            return None
        return float(self.display_se[k])

    def export_rows(self) -> list:
        rows = CS.CertifiedCuts.export_rows(self)
        for r in rows:
            r["display_cut_se"] = self.display_cut_se(r["order"])
            r["display_only"] = r["order"] in DISPLAY_LEVELS
        return rows


def cert_binding() -> dict:
    return {"cert_id": CERT_ID, "cert_sha256": CERT_SHA256, "cert_r1_sha256": CERT_R1_SHA256,
            "real_cuts_sha256": REAL_CUTS_SHA256}


def cert_binding_ok(cuts: Any) -> bool:
    """True only for cuts that came through load_cut_se: they carry exactly the certification id and sha256 values."""
    b = getattr(cuts, "cut_se_cert", None)
    return isinstance(b, Mapping) and dict(b) == cert_binding()


def cuts_not_certified(cuts: Any) -> Optional[str]:
    """The same gate as the file check, run on a cuts object that is already in memory. Returns None when `cuts` is exactly what
    load_cut_se returns, else the reason. It checks the type, the binding, every cut, cut SE and status of L8 to L13 against the
    certified constants, and that no display-only level has a usable cut SE. A hand-built object, a copy with one value changed
    and a copy with the right binding but a different cut SE are all refused."""
    if not isinstance(cuts, PublicCuts):
        return "the cuts are not the object cut_se.load_cut_se returns"
    if not cert_binding_ok(cuts):
        return "the cuts do not carry the certification id and sha256 values of the cut SE file"
    try:
        if sorted(cuts.lower_cuts) != sorted(CS.CUT_ORDERS) or sorted(cuts.cut_se or {}) != sorted(LADDER_LEVELS):
            return "the cut orders or the cut SE levels are not the certified ones"
        if sorted(cuts.display_se or {}) != sorted(DISPLAY_LEVELS):
            return "the display-only levels are not the certified ones"
        for k, (_b, cut, se, status) in LADDER_ROWS.items():
            if float(cuts.lower_cuts[k]) != cut or cuts.se(k) != se or cuts.status(k) != status:
                return f"the L{k} cut, cut SE or status differs from the certification"
        for k, (_b, cut, se, status) in DISPLAY_ROWS.items():
            if (float(cuts.lower_cuts[k]) != cut or cuts.se(k) is not None or cuts.display_cut_se(k) != se
                    or cuts.status(k) != status):
                return f"the L{k} cut, display cut SE or status differs from the certification"
        if cuts.c6_scope_label != SCOPE_LABEL:
            return "the scope label differs from the certification"
    except (KeyError, TypeError, ValueError):
        return "the cuts are malformed"
    return None


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _need(cond: bool, code: str, detail: str) -> None:
    if not cond:
        raise CutSeRefused(code, detail)


def _unknown(m: Any, allowed: frozenset, where: str) -> None:
    """Every key in the file is known: an extra key anywhere refuses, so nothing rides along unchecked."""
    if isinstance(m, Mapping):
        extra = sorted(str(k) for k in m if k not in allowed)
        _need(not extra, CUT_SE_UNKNOWN_KEY, f"{where}: unknown key {extra}")


def check_cut_se_object(obj: Any) -> None:
    """The certification gate on the parsed file. Order: shape, certification id, certification sha256 values, cut values and
    statuses, display-only rows (no cut SE), wording. Each failure is typed."""
    _need(isinstance(obj, Mapping) and obj.get("schema") == SCHEMA, CUT_SE_FILE_SHAPE, f"schema must be {SCHEMA}")
    _unknown(obj, TOP_KEYS, "the file")
    cert = obj.get("cert")
    _need(isinstance(cert, Mapping) and isinstance(cert.get("id"), str) and cert["id"].strip(), CUT_SE_CERT_ID_MISSING,
          "the cut SE file must name the certification it was built from")
    _need(cert["id"] == CERT_ID, CUT_SE_CERT_ID_MISMATCH, f"{cert['id']!r} is not {CERT_ID}")
    for key, want in (("sha256", CERT_SHA256), ("r1_sha256", CERT_R1_SHA256), ("real_cuts_sha256", REAL_CUTS_SHA256),
                      ("frame_sha256", FRAME_SHA256), ("record_fit_sha256", RECORD_FIT_SHA256)):
        _need(cert.get(key) == want, CUT_SE_CERT_SHA_MISMATCH, f"cert.{key} is {cert.get(key)!r}, want {want}")
    _unknown(cert, CERT_KEYS, "cert")
    ladder, disp = obj.get("ladder"), obj.get("display_only")
    _need(isinstance(ladder, Mapping) and sorted(ladder) == [str(k) for k in LADDER_LEVELS], CUT_SE_VALUE_MISMATCH,
          "ladder must give exactly L10, L11 and L12")
    for k, (boundary, cut, se, status) in LADDER_ROWS.items():
        r = ladder[str(k)]
        _need(isinstance(r, Mapping), CUT_SE_VALUE_MISMATCH, f"L{k} row")
        _unknown(r, LADDER_ROW_KEYS, f"ladder L{k}")
        _need(r.get("boundary") == boundary, CUT_SE_VALUE_MISMATCH, f"L{k} boundary")
        _need(_is_num(r.get("cut")) and r["cut"] == cut, CUT_SE_VALUE_MISMATCH, f"L{k} cut {r.get('cut')!r} != {cut!r}")
        _need(_is_num(r.get("cut_se")) and r["cut_se"] == se, CUT_SE_VALUE_MISMATCH, f"L{k} cut_se {r.get('cut_se')!r} != {se!r}")
        _need(r.get("status") == status, CUT_SE_LABEL_MISMATCH, f"L{k} status {r.get('status')!r} != {status}")
    _need(isinstance(disp, Mapping) and sorted(disp) == sorted(str(k) for k in DISPLAY_LEVELS), CUT_SE_VALUE_MISMATCH,
          "display_only must give exactly L8, L9 and L13")
    for k, (boundary, cut, se, status) in DISPLAY_ROWS.items():
        r = disp[str(k)]
        _need(isinstance(r, Mapping), CUT_SE_VALUE_MISMATCH, f"L{k} row")
        _need("cut_se" not in r and "se_cut" not in r, CUT_SE_DISPLAY_ONLY_CLAIM,
              f"L{k} is display only: its cut SE is display_cut_se, never cut_se")
        _unknown(r, DISPLAY_ROW_KEYS, f"display_only L{k}")
        _need(r.get("boundary") == boundary and _is_num(r.get("cut")) and r["cut"] == cut, CUT_SE_VALUE_MISMATCH, f"L{k} cut")
        _need(_is_num(r.get("display_cut_se")) and r["display_cut_se"] == se, CUT_SE_VALUE_MISMATCH,
              f"L{k} display_cut_se {r.get('display_cut_se')!r} != {se!r}")
        _need(r.get("display_only") is True, CUT_SE_DISPLAY_ONLY_CLAIM, f"L{k} must be flagged display_only true")
        _need(r.get("status") == status, CUT_SE_LABEL_MISMATCH, f"L{k} status {r.get('status')!r} != {status}")
    _need(obj.get("display_only_note") == DISPLAY_NOTE, CUT_SE_LABEL_MISMATCH, "display_only_note")
    _need(obj.get("c2t_sentence") == C2T_SENTENCE, CUT_SE_LABEL_MISMATCH, "c2t_sentence differs from the certification text")
    _need(obj.get("pack_wording") == PACK_WORDING, CUT_SE_LABEL_MISMATCH, "pack_wording differs from the certification text")
    _need(obj.get("scope_label") == SCOPE_LABEL, CUT_SE_LABEL_MISMATCH, "scope_label")


def load_cut_se(path: Optional[Path] = None) -> PublicCuts:
    """Read the cut SE file, pass the certification gate, and return the cuts for the ladder. Refuses (CutSeRefused) on a
    missing file or any gate failure; there is no default and no fallback."""
    p = Path(path) if path is not None else DATA_FILE
    if not p.is_file():
        raise CutSeRefused(CUT_SE_FILE_MISSING, f"{p.name}: Mode 1 refuses until the cut SE file is present")
    try:
        obj = json.loads(p.read_bytes().decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise CutSeRefused(CUT_SE_FILE_SHAPE, f"{p.name} is not JSON: {e}") from None
    check_cut_se_object(obj)
    lower = {k: v[1] for k, v in LADDER_ROWS.items()}
    lower.update({k: v[1] for k, v in DISPLAY_ROWS.items()})
    lower = {k: float(lower[k]) for k in CS.CUT_ORDERS}
    sb = {k: CS.CUT_STATUS_BASIS[k] for k in CS.CUT_ORDERS}
    for k in LADDER_LEVELS:                 # the shipped statuses and the loader's status table must agree
        if sb[k][1] != LADDER_ROWS[k][3]:
            raise CutSeRefused(CUT_SE_LABEL_MISMATCH, f"L{k} status table")
    for k in DISPLAY_LEVELS:
        if sb[k][1] != DISPLAY_ROWS[k][3]:
            raise CutSeRefused(CUT_SE_LABEL_MISMATCH, f"L{k} status table")
    return PublicCuts(lower_cuts=lower, cut_se={k: float(LADDER_ROWS[k][2]) for k in LADDER_LEVELS}, status_basis=sb,
                      c6_scope_label=SCOPE_LABEL, file_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                      cert_sha256=(CERT_SHA256, CERT_R1_SHA256), frame_sha256=None, status_source=None,
                      cut_se_cert=cert_binding(), display_se={k: float(DISPLAY_ROWS[k][2]) for k in DISPLAY_LEVELS})


def band_label(cuts: Any, k: int) -> str:
    """The label a claim at level k carries: the weaker of its two bounding cuts (L_k and L_k+1). EXPLORATORY is weaker."""
    sts = [cuts.status(k)] + ([cuts.status(k + 1)] if k + 1 in CS.CUT_ORDERS else [])
    return STATUS_EXPLORATORY if STATUS_EXPLORATORY in sts else STATUS_TENTATIVE


def export_record(cuts: Any) -> dict:
    """The cut table as one output: the rows (cut, cut SE where there is one, status), the certification id and sha256
    values, and the C2-T sentence once."""
    return {"cut_se_note": C2T_SENTENCE, "cut_se_cert": getattr(cuts, "cut_se_cert", None), "rows": cuts.export_rows()}


def render_table(cuts: Any) -> str:
    """The cut table as text, with each status beside its cut and the C2-T sentence once."""
    lines = []
    for k in sorted(cuts.lower_cuts):
        se = cuts.se(k)
        dse = cuts.display_cut_se(k) if hasattr(cuts, "display_cut_se") else None
        shown = format(se, ".4f") if se is not None else (f"{dse:.4f} (display only)" if dse is not None else "none")
        lines.append(f"L{k} cut {cuts.lower(k):+.6f}  cut SE {shown}  status {cuts.status(k)}")
    lines.append(C2T_SENTENCE)
    return "\n".join(lines)


_PIN_WORD = re.compile(r"\bpins?\b|\bpinned\b|\bpinning\b", re.IGNORECASE)


def check_c2t(output: Any) -> list:
    """C2-T. `output` is one output (a record, an export record or text) that uses cut or cut SE values. Returns the list of
    problems; an empty list means it passes.
      (a) every cut SE shown has its status string beside it (in the same row);
      (b) the C2-T sentence is present exactly once;
      (c) the word pin is absent;
      (d) an ABOVE or NOT_SHOWN claim at L11 or L12 carries EXPLORATORY on the claim itself (L10 carries TENTATIVE)."""
    problems = []
    text = output if isinstance(output, str) else json.dumps(output, sort_keys=True, default=str)
    if isinstance(output, str):
        n = text.count(C2T_SENTENCE)
    else:
        n = json.dumps(output, ensure_ascii=False, sort_keys=True, default=str).count(C2T_SENTENCE.replace('"', '\\"'))
    if n != 1:
        problems.append(f"b: the C2-T sentence occurs {n} times, want 1")
    if _PIN_WORD.search(text):
        problems.append("c: the word pin appears")
    if isinstance(output, str):
        for k, row in {**LADDER_ROWS, **DISPLAY_ROWS}.items():
            m = re.search(rf"L{k} cut [^\n]*?cut SE ([0-9.]+)[^\n]*", output)
            if m and row[3] not in m.group(0):
                problems.append(f"a: L{k} cut SE without its status {row[3]}")
        return problems

    def walk(o):
        if isinstance(o, Mapping):
            yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                yield from walk(v)

    want_band = {10: STATUS_TENTATIVE, 11: STATUS_EXPLORATORY, 12: STATUS_EXPLORATORY}
    for row in walk(output):
        lvl = row.get("level", row.get("order"))
        if row.get("cut_se") is not None or row.get("display_cut_se") is not None:
            st = row.get("cut_status", row.get("status"))
            if (st not in (STATUS_TENTATIVE, STATUS_EXPLORATORY) or (lvl in LADDER_ROWS and st != LADDER_ROWS[lvl][3])
                    or (lvl in DISPLAY_ROWS and st != DISPLAY_ROWS[lvl][3])):
                problems.append(f"a: level {lvl} cut SE without its status")
        if lvl in DISPLAY_ROWS and (row.get("cut_se") is not None or ("display_cut_se" in row and row.get("display_only") is not True)):
            problems.append(f"a: level {lvl} is display only but carries a usable cut SE")
        if lvl in want_band and "claim" in row:
            if row.get("claim") in ("ABOVE", "NOT_SHOWN") and row.get("claim_label") != want_band[lvl]:
                problems.append(f"d: level {lvl} claim {row.get('claim')} without {want_band[lvl]} on the claim")
    hl = output.get("highest_cleared_level") if isinstance(output, Mapping) else None
    if hl in want_band and output.get("highest_cleared_label") != want_band[hl]:
        problems.append(f"d: highest cleared L{hl} without {want_band[hl]}")
    return problems


__all__ = ["cuts_not_certified", "CUT_SE_UNKNOWN_KEY", "DISPLAY_NOTE", "SCHEMA", "DATA_FILE", "CERT_ID", "CERT_SHA256", "CERT_R1_SHA256", "REAL_CUTS_SHA256", "LADDER_LEVELS",
           "DISPLAY_LEVELS", "LADDER_ROWS", "DISPLAY_ROWS", "PACK_WORDING", "C2T_SENTENCE", "CutSeRefused", "PublicCuts",
           "cert_binding", "cert_binding_ok", "check_cut_se_object", "load_cut_se", "band_label", "export_record",
           "render_table", "check_c2t"]
