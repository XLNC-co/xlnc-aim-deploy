# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Name the lines of the texts to be rated that read like a rating answer or like instructions to the judge.

A text is a performer's behavioral residual, so this only reports: the text is sent unchanged, no text is refused, and
no location changes. The person who runs the app sees the count before a live run, and the report keeps the flags."""
from aim.deploy.live.text_precheck import flag_text

# The value of aim.deploy.run_record.LEVEL_SOURCE; a test holds the two equal. It says who named the "level" of a
# request. Nothing in this app finds the level of a text.
LEVEL_SOURCE = "named by caller"


def flag_texts(texts):
    """The flags of each text, with the number of its sample, counted from 1."""
    return [dict(flag, sample=number) for number, text in enumerate(texts, 1) for flag in flag_text(text)]


def flag_responses(responses):
    """The flags of each response to an active task, with the id of the task."""
    return [dict(flag, task_id=task_id) for task_id, text in responses.items() for flag in flag_text(text)]


def lines_found(flags):
    """The number of flagged lines. One line can have two flags."""
    return len({(flag.get("sample"), flag.get("task_id"), flag["line"]) for flag in flags})
