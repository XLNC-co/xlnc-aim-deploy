# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Calibrated-panel resolution from the active pack table. Standard library only.

Numbers are copied from the pack when present. Missing fields stay None. Mock runs
never copy calibrated numbers.
"""
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from .judges import JUDGE_INFO, OPEN_JUDGES

PANEL_FIELDS = ("identity", "label", "provider", "family_group", "mcpk", "rank", "severity", "seat_se")


def empty_meta(identity, *, live=False, label=None, provider=None):
    info = JUDGE_INFO.get(identity) or {}
    return {
        "identity": identity,
        "label": label if label is not None else info.get("label") or identity,
        "provider": provider if provider is not None else ("hosted" if live else "mock"),
        "family_group": None,
        "mcpk": None,
        "rank": None,
        "severity": None,
        "seat_se": None,
    }


def _level_number(level):
    if isinstance(level, int):
        return level
    text = str(level)
    if text[:1] in ("L", "l"):
        text = text[1:]
    return int(text)


def _pack_table(pack_id=None):
    from aim.deploy.live.rating import load_pack_manifest, load_routes
    from aim.deploy import pack_index as pi
    from aim.deploy.pack_select import resolve
    used_id, manifest, _index = load_pack_manifest(pack_id)
    root, _resolved = resolve(used_id)
    raw = pi.read_pack_file(root, manifest, "table")
    doc = json.loads(raw.decode("utf-8"))
    release_no = manifest["files"]["table"]["release_no"]
    release = next(r for r in doc["calibrations"]["releases"] if r.get("release_no") == release_no)
    routes = {}
    try:
        routes = load_routes(manifest)
    except Exception:
        routes = {}
    return used_id, list(release.get("rows") or []), routes


def _row_meta(row, routes, *, live):
    ident = row["identity"]
    route = routes.get(ident) if isinstance(routes, dict) else None
    provider = None
    if isinstance(route, dict) and isinstance(route.get("provider"), str) and route.get("provider"):
        provider = route["provider"]
    meta = empty_meta(ident, live=live, provider=provider if live else "mock")
    if not live:
        return meta
    meta["family_group"] = row.get("family_group") if isinstance(row.get("family_group"), str) else None
    mcpk = row.get("mcpk")
    meta["mcpk"] = mcpk if isinstance(mcpk, (int, float)) and not isinstance(mcpk, bool) else None
    rank = row.get("rank_after_hosting_cutoffs")
    meta["rank"] = rank if isinstance(rank, int) and not isinstance(rank, bool) else None
    sev = row.get("severity_logit")
    meta["severity"] = sev if isinstance(sev, (int, float)) and not isinstance(sev, bool) else None
    seat_se = row.get("severity_se_logit")
    meta["seat_se"] = seat_se if isinstance(seat_se, (int, float)) and not isinstance(seat_se, bool) else None
    return meta


def level_rows(level, pack_id=None):
    """Seatable pack rows for one level, or an empty list when the pack cannot be read."""
    try:
        _pack_id, rows, routes = _pack_table(pack_id)
    except Exception:
        return [], {}
    number = _level_number(level)
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        ident = row.get("identity")
        lv = row.get("order", row.get("level"))
        if isinstance(ident, str) and lv == number and row.get("seatable") is True:
            out.append(row)
    return out, routes


def calibrated_identities(level, pack_id=None):
    rows, _routes = level_rows(level, pack_id)
    return [row["identity"] for row in rows]


def metadata_for_identities(identities, level, *, live, pack_id=None):
    rows, routes = level_rows(level, pack_id) if live else ([], {})
    by_id = {row["identity"]: row for row in rows}
    out = []
    for ident in identities:
        row = by_id.get(ident)
        if live and row is not None:
            out.append(_row_meta(row, routes, live=True))
        else:
            out.append(empty_meta(ident, live=live))
    if live:
        out.sort(key=lambda m: (m["rank"] is None, m["rank"] if m["rank"] is not None else 10 ** 9, m["identity"]))
    return out


def resolve_calibrated_panel(level, pack_id=None):
    """Pickable scored seats, MCpk rank best first, one judge per family group."""
    rows, routes = level_rows(level, pack_id)
    pickable = []
    for row in rows:
        if row.get("rank_after_hosting_cutoffs") is None:
            continue
        if row.get("not_pickable_after_utc"):
            continue
        if row.get("seat_scoring") != "SCORED":
            continue
        if row.get("severity_se_logit") is None:
            continue
        pickable.append(row)
    pickable.sort(key=lambda r: (r["rank_after_hosting_cutoffs"], r["identity"]))
    panel = []
    seen = set()
    for row in pickable:
        family = row.get("family_group")
        if family in seen:
            continue
        seen.add(family)
        panel.append(_row_meta(row, routes, live=True))
    return panel


def pack_calibrated_summary(pack_id=None):
    """Pack-wide calibrated identity count and per-level staying/seatable counts.

    Reads the active pack table across L8-L12. Counts come from the table, never from
    hardcoded totals. staying is the count of seatable rows that still have a rank
    after hosting cutoffs. seatable is the count of seatable rows at that level.
    """
    from .seats import LEVEL_TEXTS
    levels = [int(n) for n in LEVEL_TEXTS]
    try:
        used_id, rows, _routes = _pack_table(pack_id)
    except Exception:
        used_id = pack_id if isinstance(pack_id, str) else ""
        rows = []
    identities = set()
    by_level = {}
    for number in levels:
        staying = 0
        seatable = 0
        for row in rows:
            if not isinstance(row, dict):
                continue
            ident = row.get("identity")
            lv = row.get("order", row.get("level"))
            if not (isinstance(ident, str) and lv == number and row.get("seatable") is True):
                continue
            seatable += 1
            identities.add(ident)
            if row.get("rank_after_hosting_cutoffs") is not None:
                staying += 1
        by_level["L%d" % number] = {"staying": staying, "seatable": seatable}
    distinct = len(identities)
    items = item_count_for_pack(used_id or pack_id)
    return {
        "pack_id": used_id,
        "calibrated_identities_total": distinct,
        "levels": levels,
        "by_level": by_level,
        "item_count": items,
        "distinct_judge_count": distinct,
        "max_usable_reads": (items * distinct) if distinct else 0,
    }


def _positive_int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value >= 1:
        return value
    return None


def _item_count_from_mapping(doc):
    if not isinstance(doc, dict):
        return None
    for key in ("item_count", "n_items", "items_count"):
        got = _positive_int(doc.get(key))
        if got is not None:
            return got
    items = doc.get("items")
    if isinstance(items, list) and items:
        return len(items)
    if isinstance(items, dict) and items:
        return len(items)
    bank = doc.get("item_bank")
    if isinstance(bank, list) and bank:
        return len(bank)
    if isinstance(bank, dict):
        nested = bank.get("items")
        if isinstance(nested, list) and nested:
            return len(nested)
        if isinstance(nested, dict) and nested:
            return len(nested)
        got = _positive_int(bank.get("item_count"))
        if got is not None:
            return got
    return None


def item_count_for_pack(pack_id=None):
    """Item-bank size for the active pack. Holistic / single-read packs default to 1."""
    try:
        from aim.deploy.passive_runtime_bank import select_runtime_bank
        bank = select_runtime_bank(pack_id=pack_id)
        bank_count = int(bank["item_count"]) if bank else 1
        if isinstance(bank_count, int) and bank_count > 1:
            return bank_count
    except Exception:
        pass
    try:
        from aim.deploy.pack_select import resolve
        from aim.deploy.live.rating import load_pack_manifest
        root, resolved = resolve(pack_id)
        _pid, manifest, _index = load_pack_manifest(resolved)
    except Exception:
        return 1
    found = _item_count_from_mapping(manifest if isinstance(manifest, dict) else None)
    if found is not None:
        return found
    pack_dir = Path(root) / "packs" / resolved
    if not pack_dir.is_dir():
        pack_dir = Path(root)
    for name in ("SCALE.json", "PACK.json", "MANIFEST.json"):
        path = pack_dir / name
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        found = _item_count_from_mapping(doc)
        if found is not None:
            return found
    return 1


def mock_allowed_identities(level, pack_id=None):
    allowed = set(OPEN_JUDGES)
    allowed.update(calibrated_identities(level, pack_id))
    return allowed


def _scored_seatable(row):
    if row.get("rank_after_hosting_cutoffs") is None:
        return False
    if row.get("not_pickable_after_utc"):
        return False
    if row.get("seat_scoring") != "SCORED":
        return False
    if row.get("severity_se_logit") is None:
        return False
    return True


def fallback_pool(level, *, already=None, ci_low=None, ci_high=None, pack_id=None, disabled=None):
    """Remaining seatable scored rows for the 95% CI levels, then other calibrated levels.

    Includes second members of a family. Order is rank_after_hosting_cutoffs (MCpk).
    Reads pack data only. Identities in ``disabled`` are left out before ranking.
    """
    taken = set(already or [])
    taken.update(disabled or ())
    try:
        _pack_id, rows, routes = _pack_table(pack_id)
    except Exception:
        return []
    covered = []
    if ci_low is not None and ci_high is not None:
        try:
            from .stages import levels_covering
            covered = [n for n in levels_covering(ci_low, ci_high)]
        except Exception:
            covered = []
    if not covered:
        covered = [_level_number(level)]
    covered_set = set(covered)
    from .seats import LEVEL_TEXTS
    other_levels = [int(n) for n in LEVEL_TEXTS if int(n) not in covered_set]

    def collect(levels):
        picked = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            ident = row.get("identity")
            lv = row.get("order", row.get("level"))
            if not (isinstance(ident, str) and lv in levels and row.get("seatable") is True):
                continue
            if ident in taken:
                continue
            if not _scored_seatable(row):
                continue
            picked.append(row)
        picked.sort(key=lambda r: (r["rank_after_hosting_cutoffs"], r["identity"]))
        return picked

    ordered = collect(set(covered)) + collect(set(other_levels))
    out = []
    seen = set()
    for row in ordered:
        ident = row["identity"]
        if ident in seen or ident in taken:
            continue
        seen.add(ident)
        meta = _row_meta(row, routes, live=True)
        meta["level"] = row.get("order", row.get("level"))
        out.append(meta)
    return out


def scored_seatable_identities(level, pack_id=None):
    """Exact identity strings that are scored and seatable at one level."""
    rows, _routes = level_rows(level, pack_id)
    out = []
    seen = set()
    for row in rows:
        ident = row.get("identity")
        if not isinstance(ident, str) or ident in seen or not _scored_seatable(row):
            continue
        seen.add(ident)
        out.append(ident)
    return out


def order_identities(identities, panel_meta):
    rank = {row["identity"]: row.get("rank") for row in panel_meta}
    return sorted(identities, key=lambda ident: (
        rank.get(ident) is None,
        rank.get(ident) if rank.get(ident) is not None else 10 ** 9,
        ident,
    ))


def normalize_disabled_judges(value):
    """Identity strings the caller asked to leave out of this run.

    None means nothing is disabled. A list of non-empty identity strings is
    accepted; duplicates are dropped. Anything else raises ValueError.
    """
    if value is None:
        return frozenset()
    if not isinstance(value, list):
        raise ValueError("disabled_judges")
    out = []
    seen = set()
    for item in value:
        if not isinstance(item, str) or not item or item.strip() != item:
            raise ValueError("disabled_judges")
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return frozenset(out)


def without_disabled(identities, disabled):
    blocked = set(disabled or ())
    return [ident for ident in identities if ident not in blocked]
