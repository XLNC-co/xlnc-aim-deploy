# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""What a report was made from: its pack and how the pack was chosen, how the text was read, and the order of a
multi-item run. Nothing here is an input to a location or a standard error."""
import hashlib

from aim.deploy import local_packs as LP
from aim.deploy import run_record as RR
from aim.deploy.mhc_items import default_items_path
from aim.deploy.pack_select import PackSelectError, resolve

from .labels import LABELS

MULTI_ITEM_ORDER = "aim.deploy.multi_item_order.v1"
# The hashes of the seat data that a multi-item report repeats.
SEAT_HASHES = ("manifest_sha256", "table_sha256", "step_values_sha256")


def how_chosen(pack_id, from_page=False):
    """How the pack was chosen, in the words of a run record. The page always names the pack it shows; that is the
    selected or the default pack, unless another program has switched since."""
    if pack_id is None or not from_page:
        return RR.how_chosen(pack_id)
    try:
        active = LP.read_registry(LP.store_dir()).get("active_by_scale") or {}
        if pack_id in active.values():
            return RR.CHOSEN_SELECTED
        if not active.get(LP.DEFAULT_SCALE_ID) and resolve(None)[1] == pack_id:
            return RR.CHOSEN_DEFAULT
    except (LP.LocalPackError, PackSelectError):
        pass
    return RR.CHOSEN_NAMED


def pack_lines(report):
    pack = (report or {}).get("pack")
    if not pack:
        return []
    return [LABELS["pack_line"] % (pack["pack_id"], pack["how_chosen"] or "how it was chosen was not recorded")]


def bank_sha256(bank):
    """The sha256 of the item bank file. A v3 bank carries it; the legacy bank does not, so its file is read."""
    if bank.get("sha256") or bank.get("pair_correlations_v3") is not None:
        return bank.get("sha256")
    try:
        return hashlib.sha256(default_items_path().read_bytes()).hexdigest()
    except OSError:
        return None


def multi_item_order(level, job, data):
    """The order of a multi-item score. data is the seat data that scored it."""
    bank = job.item_bank
    return {
        "schema": MULTI_ITEM_ORDER,
        "level": int(level),
        "pack_id": getattr(data, "pack_id", job.pack_id),
        "manifest_sha256": getattr(data, "manifest_sha256", None),
        "bank_id": bank.get("bank_id"),
        "bank_sha256": bank_sha256(bank),
        "domain": bank.get("domain"),
        "ratings": [
            {
                "judge": raw.get("judge"),
                "item_id": raw.get("item_id"),
                "category": raw.get("category"),
                "text_idx": raw.get("text_idx", 0),
                "sample": int(raw.get("text_idx", 0) or 0) + 1,
            }
            for raw in job.item_reads
        ],
    }


def multi_item_fields(order, data):
    """The units, the calibration version and the data hashes, which the multi-item scorer document does not hold."""
    return {
        "units": "logits",
        "calibration_version": getattr(data, "calibration_version", None),
        "data_hashes": dict({key: getattr(data, key, None) for key in SEAT_HASHES},
                            item_bank_sha256=order["bank_sha256"]),
    }


def items_asked(job):
    """How many different items the judges were asked. 0 means that every read used the one overall prompt."""
    return len({row["item_id"] for row in list(job.item_reads) + list(job.iterations) if row.get("item_id")})


def scoring_lines(report):
    report = report or {}
    if "items_asked" not in report:
        return []
    if not report["items_asked"]:
        return [LABELS["read_overall"]]
    lines = [LABELS["read_by_item"] % (report["items_asked"], report.get("item_bank_id") or "not named")]
    if report.get("data_hashes"):
        lines.append("Units: %s" % report["units"])
        lines.append("Calibration version: %s" % report["calibration_version"])
        lines.extend("%s: %s" % pair for pair in report["data_hashes"].items())
    return lines
