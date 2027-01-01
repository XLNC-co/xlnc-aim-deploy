# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Customer-facing wording: labels and refusal sentences.
Refusals of the wizard are the UI's own words. The seat scorer panel shows the base's refusal messages as given."""

LEVEL_HELD = "Level test isn't available in this release. The score and its standard error are shown."
L12_NOT_COVERED = "L12 is not available for this selection."

# The two prefixes of the scorer's warning line and remedy line. This app cannot import the scorer, so it holds these
# two literals and nothing else of the scorer's message table; ui/tests/test_seats.py holds them equal to the scorer's.
WARNING_PREFIX = "Warning: "
REMEDY_PREFIX = "What to do: "

LABELS = {
    "trial": "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).",
    "unsigned_stamp": "COMMUNITY / UNSIGNED — Not an XLNC credential",
    "upgrade_line": "Current signed packs: xlnc.co/aim-deploy · matt@xlnc.co",
    "helper_multi_item": "Multi-item scale (recommended over a single item): scores outputs across several items, which narrows the range. Use the result as one input to a release decision, with its standard error. The bundled pack is COMMUNITY / UNSIGNED.",
    "helper_holistic": "Single-read holistic (fallback without a scale pack): Takes one overall read per output. Use for early prompt prototyping and rough checks before a dimension gates releases.",
    "l12_state": "L12: not measured.",
    "plug_in": "Users plug in their own judge calls and a severity for each judge.",
    "picker": "The judge picker is included in the open-source code; it seats only judges whose provider is hosted.",
    "stop_status": "No stopping test was run. The adaptive loop is off in this release.",
    "se_note": "This is the plain standard error, not the standard error the stopping test uses.",
    "level_claim_status": "Level claim: held.",
    "example_severity": "EXAMPLE SEVERITY: each severity is a value you typed. It is not a calibrated value.",
    "one_judge": "A result from repeated reads by one judge is not presented as a precision claim.",
    "stub": "The wizard uses mock judges and a placeholder score, and nothing the wizard shows is a measurement. The seat scorer panel gives a location and a range from pasted ratings; read the limits first.",
    "stub_live": "Live judge calls are opt-in BYOK. The built-in Model of Hierarchical Complexity (MHC) scale prompt is used unless you supply a custom prompt. The seat scorer gives a location and a range; read the limits first.",
    "reachable": "The three judges of this mock wizard",
    "reachable_live": "Judges of this level from the active pack",
    "provider_note_mock": "This stub uses a mock provider. Nothing is sent anywhere.",
    "provider_note_live": "Your text goes to the provider you chose, using your key.",
    "sample_label": "sample, not a calibration text",
    "key_screen_note": "This wizard uses made-up replies. It asks for a key only to show where one would go. You do not need a real key here: any text of 8 to 512 printable characters with no spaces is accepted. Only its length and characters are checked. It is not tested with any service and it does not leave this computer. What you enter is held in memory only, is never saved to disk, and is never shown again.",
    "key_screen_note_live": "Paste an API key from your inference provider, or set VENICE_API_KEY before starting the app. The key is held in memory only, is never saved to disk, and is never shown again. Live calls are opt-in BYOK.",
    "text_check_one": "This text holds lines that look like rating instructions ({count} found). It will be sent unchanged.",
    "text_check_many": "These texts hold lines that look like rating instructions ({count} found). They will be sent unchanged.",
    "text_check_failed": "This page could not check for lines that look like rating instructions. What you entered will be sent unchanged.",
    "paste_key_live": "Paste an API key from your inference provider to continue, or switch to mock demo mode.",
    "scoring_placeholder": "PLACEHOLDER SCORE: plain mean of the 0 to 8 categories. This is a placeholder, not a result and not a measurement.",
    "scoring_live": "Calibrated seat score from live ratings. Location and range only.",
    "prompt_help": "Leave the prompt blank to use the built-in Model of Hierarchical Complexity (MHC) scale prompt. A prompt file or pasted prompt overrides that default.",
    "demo_toggle": "Mock demo mode",
    "partial_result": "Partial result",
    "no_result": "No result",
    "pack_line": "Calibration pack: %s (%s)",
    "pack_switch_held": "A run is in progress, so the calibration pack cannot be changed or removed now. Wait until the run ends, or stop it, then try again.",
    "read_overall": "How the text was read: one overall prompt. No single item was asked.",
    "read_by_item": "How the text was read: item by item (%d different items of the item bank %s).",
    "journal_note": "A live run writes a local journal file in ~/.aim-deploy/runs, or in the folder named by AIM_RUNS_DIR: judges, categories, error codes, times and the sha256 of your text. It never holds your key, and it holds your text only if you ask for that. A mock run writes no journal.",
    "journal_text": "Also keep my text in a file beside the run journal on this computer",
    "journal_unfinished": "These live runs did not finish. Each one can still give a partial result from the ratings in its journal. No judge is called. To remove one from this list, delete its file.",
    "mock_banner": "MADE-UP RATINGS. Demo only. Not a measurement.",
    "severity_sign": "Positive means a harsh judge. The scorer takes the negative of this value; this preview's placeholder score does not use severities.",
    "seat_heading": "Seat scorer",
    "seat_no_key": "No key is needed on this panel, and nothing leaves this computer.",
    "seat_looking": "Looking for a Python that can score on this computer.",
    "seat_ready": "Scoring is ready.",
    "seat_off": "Scoring is off: no Python with numpy was found. The judge list still works, and so does the mock wizard. To turn scoring on, stop the app and start it again with AIM_UI_SCORER_PYTHON set to the path of a Python that has numpy.",
    "seat_intro": "Score ratings you hold with the Cal-2027.01 seats. One level per order. Location and range only: no level claim.",
    "seat_vs_wizard": "The wizard below can run mock demo reads or opt-in live BYOK reads. The seat scorer on this page is the repository's seat scorer, run on ratings you paste.",
    "seat_python_hint": "The seat scorer needs a Python that has numpy. Set AIM_UI_SCORER_PYTHON to one, or start the app from one.",
    "seat_choose_level": "Choose a level to see the judges that can be scored.",
    "seat_table_head": "Judge | Rank | MCpk | MCpk SE | Tags | Seat | Not pickable from (UTC)",
    "seat_no_se": "No seat standard error, so ratings from it are refused.",
    "seat_not_listed": "Your judge is not listed? Ratings from a judge with no seat cannot be scored here, because this release has no calibration for it. Scoring ratings you hold calls no judge.",
    "seat_ratings_help": "One rating per line: the judge exactly as listed, a comma, then a whole number from 0 to 8. Ratings must already be in the categories the calibration used; the limits say why.",
    "seat_example_button": "Load an example order",
    "seat_example_note": "These are example ratings that ship with the repository. They are not yours.",
    "seat_score_button": "Score ratings",
    "seat_score_passing": "Score the ratings that pass the check ({count})",
    "seat_left_out_note": "Note from this page: ratings left out: {left} of {total} (positions in what you entered: {positions}). The result is for the other {kept} only.",
    "seat_warning_prefix": WARNING_PREFIX,
    "seat_remedy_prefix": REMEDY_PREFIX,
    "seat_copy_note": "This copy holds the calibration records labeled in the result. This app cannot check whether a newer release exists.",
    "seat_result_controls": "Copy result | Save result | Read the limits",
    "seat_limits_missing": "The limits are in docs/CERTAINTY.md, section \"Limits\". That file was not found in this copy.",
    "access_heading": "Judge access",
    "access_not_ready": "This screen cannot show reach: no Python with numpy was found. To turn reach on, stop the app and start it again with AIM_UI_SCORER_PYTHON set to the path of a Python that has numpy.",
    "access_intro": "This screen makes no live judge call. Nothing on this screen sends a text or a key off this computer. This screen is told only whether a variable is set, and it never reads, asks for or keeps a key value.",
    "access_ways": "No key is needed to score ratings you hold. There are three ways to start.",
    "access_way_one": "One key (simplest)",
    "access_service": "For live judge calls, the simplest setup is one key from venice.ai. Live calls are opt-in BYOK. Default offline scoring needs no key and remains $0.",
    "access_way_one_note": "This screen shows which judges that key would reach, from the list you give.",
    "access_way_more": "More keys",
    "access_way_more_note": "Add one row for each other key you hold. A judge would count for the first row, from the top, whose list names it and whose key is set.",
    "access_way_none": "No key",
    "access_way_none_note": "Score ratings you already hold. This needs no key and sends nothing off this computer.",
    "access_way_none_off": "Scoring ratings you already hold needs no key, but it needs a Python with numpy, as reach does.",
    "access_rows_head": "Row | Variable name | Judges this key would reach",
    "access_as_of": "As of: an instant with a zone, for example 2026-12-19T00:00:00Z. This app reads no clock, so type the time you want the answer for.",
    "access_choose_level": "Choose a level",
    "access_set": "The variable {variable} is set. This screen does not read its value.",
    "access_not_set": "The variable {variable} is not set. Set it in your terminal before you start this app.",
    "access_bad_name": "Row {row}: that text cannot be used as a variable name, so nothing was looked up. Type the name of a variable, never a key.",
    "access_bad_time": "That text cannot be used as a time, so nothing was looked up. Type an instant with a zone, for example 2026-12-19T00:00:00Z.",
    "access_what_if": "Count this key as set (what-if; no key is read)",
    "access_counted": "Row {row} is counted as set because you ticked the what-if box. No variable of that name is set, so no key would be found.",
    "access_list_help": "Judges this key would reach: one per line, named as in the judge list of this release. Or one line with the path of a saved listing file, which must end in .json. This app assumes nothing: with no list, no judge would be reached.",
    "access_listing_note": "A saved listing is matched by exact name. A judge that a service offers under another name would show as not listed.",
    "access_add_row": "Add another key",
    "access_name_help": "A variable name, not a key: the form AIM_<NAME>_API_KEY. Never type a key here.",
    "access_show": "Show what these keys would reach",
    "access_judges_head": "Order | Judge | Reach",
    "access_cannot_tell": "This screen makes no call, so it cannot tell whether a key works, whether it has run out, or whether a service still lists a model.",
    "access_pointer": "The Judge access screen shows which judges your keys would reach.",
}

REFUSALS = {
    "NO_KEY": "Set a key first. A made-up key works: this wizard is a mock. The key is never shown.",
    "KEY_INVALID": "That text cannot be used as a key. A key here is 8 to 512 printable characters with no spaces.",
    "ENV_NAME_INVALID": "That variable name is not one this app accepts here. Use the provider's own variable name, or a name of the form AIM_<NAME>_API_KEY in capital letters, digits and underscores.",
    "ENV_NOT_SET": "No usable key was found in that variable. The variable must be set before this app starts, and must hold 8 to 512 printable characters with no spaces. Nothing was changed.",
    "JUDGE_NOT_IN_PACK": "That judge isn't part of this open pack.",
    "PANEL_NO_ACTIVE_JUDGES": "No calibrated judges are active. Re-enable at least one judge before running.",
    "DISABLED_JUDGES_INVALID": "Disabled judges must be a list of judge identities.",
    "JUDGE_NOT_REACHABLE": "That judge is not offered by this mock wizard right now.",
    "LISTING_FAILED": "The mock list of judges couldn't be read. Nothing was run. Try again in a moment.",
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
    "SESSION_TOKEN_REQUIRED": "This page needs the full address the app printed when it started, with the part after the # sign. Copy that address and open it. If you started the app again, use the newest address.",
    "MOCK_ONLY": "This app was started with --mock, so it stays in demo mode. To use live judges, stop the app and start it again without --mock.",
    "NOT_FOUND": "Nothing here.",
    "JOB_NOT_FOUND": "That run wasn't found.",
    "JOURNAL_NOT_USABLE": "No result could be made from that run journal. The file was not changed.",
    "JOURNAL_PACK_CHANGED": "The calibration of that run is not the one in this copy, so its ratings were not scored again. The journal still holds them.",
    "LIVE_NOT_BUILT": "This provider cannot make live calls in this version.",
    "ROUTES_NOT_CONFIRMED": "This unsigned pack sends one or more judges to a different model than the shipped routes do. Check the list of judges and models, confirm it, then run again. No judge call was made.",
    "PROVIDER_NO_CREDIT": "Your provider account is out of credit or over its spending limit. Add credit with the provider, then run again.",
    "RUN_FAILED": "The run stopped before it finished.",
    "RECORD_NOT_READY": "This run has not ended yet. Save its run record after it has ended.",
    "RECORD_FAILED": "The run record could not be written. The run and its report are unchanged.",
    "COST_TABLE": "The local cost table could not be read.",
    "LIMIT_NOT_NUMBER": "The dollar or time limit must be a plain number, such as 300. To run with no limit, turn that limit off.",
    "CERTAINTY_INVALID": "Certainty must be the 80% setting, the 95% setting, the 99% setting, or left blank.",
    "INTERNAL": "Something went wrong. In live mode some calls may already have been made.",
    "SCORER_NOT_STARTED": "The seat scorer could not be started or returned no document. Nothing was scored. If AIM_UI_SCORER_PYTHON is set, check that it names a working Python.",
    "PACK_MISMATCH": "The seat scorer used a different calibration pack than the one this run was started with. No location, standard error or interval is shown. Start a new run.",
    "ACCESS_REFUSED": "The reach command did not accept these rows or this time. Its own line is shown as given.",
    "ACCESS_NOT_STARTED": "The reach command could not be started or returned no document. Nothing was looked up.",
    "PROVIDER_UNKNOWN": "That provider name is not one this app accepts.",
    "BASE_URL_INVALID": "The custom base URL must be HTTPS, with no embedded credentials and no spaces.",
}

# Plain words for the error codes of failed judge calls. An HTTP code is shown as its number.
CODE_WORDS = {
    "TIMED_OUT": "timed out",
    "NETWORK": "connection lost",
    "NO_KEY": "no key",
    "NO_ROUTE": "no route to the judge",
    "HOST_REFUSED": "host not allowed",
    "MODEL_REMAP": "a different model answered",
    "REFUSED": "the judge refused",
    "EMPTY": "empty reply",
    "TRUNCATED": "reply cut off",
    "OFF_SCALE": "rating off the scale",
    "UNPARSEABLE": "unreadable reply",
    "SCORING_ERROR": "local scoring error",
}


def code_in_words(code):
    if code.startswith("HTTP_"):
        return code.replace("_", " ")
    return CODE_WORDS.get(code) or code.lower().replace("_", " ")


def codes_in_words(counts):
    """HTTP 503, or HTTP 503: 15, timed out: 3 when the calls failed in more than one way."""
    if len(counts) == 1:
        return code_in_words(next(iter(counts)))
    return ", ".join("%s: %d" % (code_in_words(code), n) for code, n in counts.items())


def _location_words(usable, located):
    reads = "%d %s" % (usable, "read" if usable == 1 else "reads")
    if not usable:
        return "There is no usable read, so there is no location."
    if located:
        return "This location uses %s, so its range is wider." % reads
    return "The %s gave no location." % reads.replace(" ", " usable ")


def ended_early_words(cause, usable, located, ending=""):
    """The headline and the whole note of a canceled, failed or interrupted run that has usable reads."""
    headline = "%s. %s" % (LABELS["partial_result"], cause)
    return headline, ("%s %s %s" % (headline, _location_words(usable, located), ending)).strip()


def failed_calls_words(counts, failed, calls, usable, located, ending=None):
    """The headline and the whole note of a run that failed judge calls ended early."""
    headline = "%s. %d of %d judge calls failed (%s)." % (
        LABELS["partial_result"] if usable else LABELS["no_result"], failed, calls, codes_in_words(counts))
    body = _location_words(usable, located)
    if ending is None:
        outage = any(code.startswith("HTTP_5") or code in ("HTTP_429", "TIMED_OUT", "NETWORK") for code in counts)
        ending = ("Try again when the provider is back." if outage
                  else "Fix the cause of the failed calls, then run again.")
    return headline, "%s %s %s" % (headline, body, ending)
