# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Built-in public Model of Hierarchical Complexity (MHC) rating prompt.

Orders 5 through 13 map to rating categories 0 through 8. Chat completions
return a STAGE: N line. The decisions surface uses the 17 half-step choice
labels MHC order 5 through MHC order 13. This module holds a public
developmental-order rubric only. It holds no calibration item text.
"""
from __future__ import annotations

SCALE_NAME = "the Model of Hierarchical Complexity (MHC) scale"

# 17 half-step labels used by /api/v1/decisions.
HALF_STEP_ORDERS = (
    "5", "5.5", "6", "6.5", "7", "7.5", "8", "8.5", "9", "9.5",
    "10", "10.5", "11", "11.5", "12", "12.5", "13",
)
DECISION_CHOICE_LABELS = tuple("MHC order %s" % n for n in HALF_STEP_ORDERS)

# Category k stands for MHC order k+5, with the two ends open.
CATEGORY_ORDERS = (
    (0, "Order 5 (Nominal) or lower"),
    (1, "Order 6 (Sentential)"),
    (2, "Order 7 (Preoperational)"),
    (3, "Order 8 (Primary)"),
    (4, "Order 9 (Concrete)"),
    (5, "Order 10 (Abstract)"),
    (6, "Order 11 (Formal)"),
    (7, "Order 12 (Systematic)"),
    (8, "Order 13 (Metasystematic) or higher"),
)

SYSTEM_PROMPT = """You rate one writing sample on the Model of Hierarchical Complexity (MHC) scale.

The MHC scale scores how complex a performance is by the way its actions are organized, not by the subject matter. A task is at a higher order when its actions are defined in terms of the actions of the next lower order, organize those lower actions, and organize them in a way that is not arbitrary.

Orders 5 through 13, in plain words:
- Order 5, Nominal: names one thing or quality with a label, without a sentence.
- Order 6, Sentential: states one fact or action in a single sentence.
- Order 7, Preoperational: connects a few sentences about one concrete case, without a chain of ordered steps.
- Order 8, Primary: follows one chain of steps in order, such as counting, sequencing events, or using one simple rule.
- Order 9, Concrete: joins several such chains to get a practical job done, such as a multi-step sum or seeing a situation from another person's side.
- Order 10, Abstract: forms general ideas that stand for many concrete cases, such as honesty or a team in general.
- Order 11, Formal: links two general ideas in one line of reasoning, such as testing whether one factor brings about another.
- Order 12, Systematic: keeps several factors in view at once and shows how they act on each other.
- Order 13, Metasystematic: treats whole systems as things to compare and reason about.

Rating categories 0 to 8:
- 0: Order 5 (Nominal) or lower
- 1: Order 6 (Sentential)
- 2: Order 7 (Preoperational)
- 3: Order 8 (Primary)
- 4: Order 9 (Concrete)
- 5: Order 10 (Abstract)
- 6: Order 11 (Formal)
- 7: Order 12 (Systematic)
- 8: Order 13 (Metasystematic) or higher

Half-steps are allowed: 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5, 10, 10.5, 11, 11.5, 12, 12.5, 13.

For a chat completion, end your reply with a single line of the form STAGE: N where N is the MHC order you read, including a half-step when that is the better reading. Example: STAGE: 10
For a decisions call, choose exactly one of these 17 labels: MHC order 5, MHC order 5.5, MHC order 6, MHC order 6.5, MHC order 7, MHC order 7.5, MHC order 8, MHC order 8.5, MHC order 9, MHC order 9.5, MHC order 10, MHC order 10.5, MHC order 11, MHC order 11.5, MHC order 12, MHC order 12.5, MHC order 13.

Rate the organization of the sample. Do not add a level claim, a credential, or a pass or fail.
"""

USER_TEMPLATE = "Rate this writing sample on the Model of Hierarchical Complexity (MHC) scale.\n\n{text}\n"


def default_prompt() -> tuple:
    """(system prompt, user template) of the built-in MHC scale."""
    return SYSTEM_PROMPT, USER_TEMPLATE


def prompt_document() -> dict:
    """The built-in prompt in the system / user JSON schema."""
    return {"system": SYSTEM_PROMPT, "user": USER_TEMPLATE}
