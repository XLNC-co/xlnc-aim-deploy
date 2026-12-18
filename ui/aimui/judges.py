# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The open-sourced judge subset. Exactly these three ids, nothing else.
The list is typed by hand here and no calibration data ships with the app."""

OPEN_JUDGES = (
    "mistral-small-3-2-24b-instruct",
    "z-ai-glm-5-3-flash",
    "deepseek-v4-1-flash-1017",
)

JUDGE_INFO = {
    "mistral-small-3-2-24b-instruct": {"label": "Mistral Small 3.2 24B Instruct", "role": "open judge"},
    "z-ai-glm-5-3-flash": {"label": "GLM 5.3 Flash", "role": "open judge"},
    "deepseek-v4-1-flash-1017": {"label": "DeepSeek V4.1 Flash (1017)", "role": "backup only"},
}

# Seating is not done here. The stub offers all three at L10 and L11 and seats nothing.
LEVELS = (
    {"id": "L10", "selectable": True},
    {"id": "L11", "selectable": True},
    {"id": "L12", "selectable": False},
)


def reachable_open_judges(listing):
    """Keep only the open judges that appear in a provider listing, in the fixed order."""
    present = set(listing)
    return [j for j in OPEN_JUDGES if j in present]
