"""Message table of the seat scorer and the reach command (release 2, early preview).

One module holds every text of the base that is neither a block line nor a refusal: the one warning of a result, the
three texts of the dry run and the texts of the reach document. Refusal messages and their remedies are in the one
refusal table, aim.deploy.seat_data.REFUSALS. This module imports the standard library only and nothing of this
repository, so any caller can import it, with or without numpy.

A field of a template is a number, an instant of the published table in UTC form, or an identity string that comes
from the table; no text of a caller is ever a field.
"""

from __future__ import annotations

import string
import types

WARNING_PREFIX = "Warning: "
REMEDY_PREFIX = "What to do: "

WARNING_IDS = ("NOT_PICKABLE_AFTER", "SEAT_DEPRECATED")
CHECK_IDS = ("CHECK_ALL", "CHECK_SOME", "CHECK_NOTE")
REACH_ROW_IDS = ("ROW_REACH", "ROW_NO_LIST", "ROW_KEY_NOT_SET", "ROW_NOT_NEEDED", "ROW_NO_JUDGE_OF_LEVEL")
REACH_JUDGE_IDS = ("JUDGE_REACHED", "JUDGE_REACHED_UNTIL", "JUDGE_NO_ROW", "JUDGE_KEY_NOT_SET", "JUDGE_NOT_PICKABLE",
                   "JUDGE_NO_SEAT_SE", "JUDGE_UNREACHABLE_PROVIDER", "JUDGE_NO_PERFORMER", "JUDGE_RETIRED",
                   "JUDGE_SKIPPED_OTHER")
REACH_LINE_IDS = ("CALLS_OFF", "USED_FIRST", "FIRST_IN_ORDER_NOT_REACHED", "NO_JUDGE_REACHABLE", "NO_ROWS",
                  "KEY_FOOTER")

MESSAGES = types.MappingProxyType({
    "NOT_PICKABLE_AFTER": (
        "{identity} is not pickable from {not_pickable_after_utc} in the published table. "
        "Ratings you already hold from it are scored here at any date."),
    "SEAT_DEPRECATED": (
        "{identity} at L{level} is deprecated in calibration pack {pack}. Its ratings are still scored, and a later "
        "pack may retire it."),
    "CHECK_ALL": "Ratings read: {n_ratings}. All of them pass the scorer's checks for L{level}.",
    "CHECK_SOME": (
        "Ratings read: {n_ratings}. Pass the scorer's checks for L{level}: {n_passing}. "
        "Do not pass: {n_failing}, at these positions in the order: {positions}."),
    "CHECK_NOTE": "This check scores nothing. An order that passes it can still be refused when it is scored.",
    "ROW_REACH": (
        "Row {row}: a key is set. Of the judges of L{level} its list names ({n_listed}), {n_reached} would be "
        "reached through this row at the time given."),
    "ROW_NO_LIST": (
        "Row {row}: no list yet. Give this row a list of judges or a saved listing to see what its key would reach."),
    "ROW_KEY_NOT_SET": (
        "Row {row}: no key is set under the variable name this row gives. None of the judges of L{level} its list "
        "names ({n_listed}) would be reached through this row."),
    "ROW_NOT_NEEDED": (
        "Row {row}: a key is set, but no judge of L{level} would be reached through this row at the time given. "
        "Each judge its list names is not pickable at that time, has no seat standard error, is already counted "
        "for an earlier row, or cannot be seated with the pack and the routes file in use."),
    "ROW_NO_JUDGE_OF_LEVEL": "Row {row}: its list names no judge of L{level}.",
    "JUDGE_REACHED": "Would be reached through row {row}.",
    "JUDGE_REACHED_UNTIL": "Would be reached through row {row}. It is not pickable from {not_pickable_after_utc} on.",
    "JUDGE_NO_ROW": "No row lists it, so it would not be reached.",
    "JUDGE_KEY_NOT_SET": "Row {row} lists it, and no key is set for that row, so it would not be reached.",
    "JUDGE_NOT_PICKABLE": (
        "Not pickable from {not_pickable_after_utc} in the published table, so it would be skipped for new reads at "
        "the time given. Ratings you already hold from it still score."),
    "JUDGE_NO_SEAT_SE": (
        "It has no seat standard error, so the scorer would refuse its ratings. It would be skipped."),
    "JUDGE_UNREACHABLE_PROVIDER": (
        "The pack names a provider for it that this build does not support, so it would be skipped."),
    "JUDGE_NO_PERFORMER": "The routes file has no entry for it, so it would be skipped.",
    "JUDGE_RETIRED": "It is marked as retired in this seating, so it would be skipped.",
    "JUDGE_SKIPPED_OTHER": "It would be skipped. The picker's word for the reason is {word}.",
    "CALLS_OFF": (
        "This release makes no live judge call. This command sends nothing anywhere and reads no key: it is told "
        "only whether a variable is set."),
    "USED_FIRST": (
        "With these rows, {identity} would be used first at L{level}. It is number {rank} of {n_judges} in the "
        "MCpk order."),
    "FIRST_IN_ORDER_NOT_REACHED": (
        "The first judge in the MCpk order at L{level} is {first_identity}. It would not be reached with these rows "
        "at the time given, so {identity} would be used first. That judge is number {rank} of {n_judges} in the "
        "MCpk order."),
    "NO_JUDGE_REACHABLE": (
        "No judge of L{level} would be reached with these rows at the time given. Ratings you already hold can "
        "still be scored, and that needs no key."),
    "NO_ROWS": (
        "No rows were given, so no judge would be reached. This command assumes nothing about what a key would "
        "reach: give it a rows file with a list for each key."),
    "KEY_FOOTER": (
        "A variable that is set counts as a key that is present. This command does not read its value, so it "
        "cannot tell whether a service would accept the key."),
})


def render(message_id: str, **fields) -> str:
    """The text of one message, its named fields filled in. An unknown id or a missing field raises KeyError."""
    template = MESSAGES[message_id]
    for _, name, _, _ in string.Formatter().parse(template):
        if name is not None and name not in fields:
            raise KeyError(name)
    return template.format(**fields)


__all__ = ["WARNING_PREFIX", "REMEDY_PREFIX", "MESSAGES", "WARNING_IDS", "CHECK_IDS", "REACH_ROW_IDS",
           "REACH_JUDGE_IDS", "REACH_LINE_IDS", "render"]
