# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Customer-facing wording: labels and refusal sentences.
Refusals are the UI's own words. The release's raw refusal text is never shown."""

LEVEL_HELD = "Level test isn't available in this release. The score and its standard error are shown."
L12_NOT_COVERED = "L12 isn't covered by this open pack."

LABELS = {
    "trial": "Trial calibration. Unsigned and tentative. Not for decisions.",
    "coverage": "This open pack makes level claims at L10 and L11 only. L12 is not covered.",
    "l12_state": "L12: not measured.",
    "plug_in": "Users plug in their own judge calls and a severity for each judge.",
    "picker": "The judge picker is included in the open-source code; it seats only judges whose provider is hosted.",
    "stop_status": "No stopping test was run. The adaptive loop is off in release 1.",
    "se_note": "This is the plain standard error, not the standard error the stopping test uses.",
    "level_claim_status": "Level claim: held in release 1.",
    "example_severity": "EXAMPLE SEVERITY: each severity is a value you typed. It is not a calibrated value.",
    "one_judge": "A result from repeated reads by one judge is not presented as a precision claim.",
    "stub": "Early preview, not a scoring product yet. Mock judges and a placeholder score. Nothing on this page is a measurement.",
    "reachable": "Judges whose provider is reachable with your key",
    "provider_note_mock": "This stub uses a mock provider. Nothing is sent anywhere.",
    "provider_note_live": "Your text goes to the provider you chose, using your key.",
    "sample_label": "sample, not a calibration text",
    "key_screen_note": "The key is held in memory for this session only. It is never saved to disk and never shown again.",
    "scoring_placeholder": "PLACEHOLDER SCORE: plain mean of the 0 to 8 categories. This is a placeholder, not a result and not a measurement.",
    "severity_sign": "Positive means a harsh judge. The scorer takes the negative of this value; this preview's placeholder score does not use severities.",
}

REFUSALS = {
    "NO_KEY": "Set a key first. It is checked only for presence and is never shown.",
    "KEY_INVALID": "That doesn't look like a key. Check it and try again.",
    "ENV_NAME_INVALID": "That isn't a usable variable name. Use capital letters, digits and underscores, ending in KEY.",
    "ENV_NOT_SET": "No key was found in that variable.",
    "JUDGE_NOT_IN_PACK": "That judge isn't part of this open pack.",
    "JUDGE_NOT_REACHABLE": "That judge's provider isn't reachable with your key right now.",
    "LISTING_FAILED": "The list of reachable judges couldn't be read. Nothing was run. Try again in a moment.",
    "LEVEL_UNKNOWN": "Pick L10 or L11.",
    "L12_NOT_COVERED": L12_NOT_COVERED,
    "LEVEL_HELD": LEVEL_HELD,
    "SEVERITY_MISSING": "Enter a severity for the judge before you run.",
    "SEVERITY_NOT_NUMBER": "The severity must be a plain number.",
    "TEXT_EMPTY": "Add a text to rate.",
    "TEXT_TOO_LONG": "That text is too long for this app. Shorten it and try again.",
    "READS_NOT_NUMBER": "The number of reads must be a whole number.",
    "BAD_REQUEST": "That request couldn't be read.",
    "FORBIDDEN": "This page only answers to the address it was opened from.",
    "NOT_FOUND": "Nothing here.",
    "JOB_NOT_FOUND": "That run wasn't found.",
    "LIVE_NOT_BUILT": "Live provider calls are not built in this stub.",
    "RUN_FAILED": "The run stopped before it finished.",
    "INTERNAL": "Something went wrong. Nothing was sent.",
}
