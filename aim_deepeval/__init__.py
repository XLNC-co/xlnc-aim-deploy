"""DeepEval add-on for AIM Deploy. Optional; DeepEval is not a runtime dependency of AIM Deploy.

Scores a seat order with the existing seat scorer and reports the MHC scale location in logits with its
standard error. threshold is required and has no default; success means only "at or above your
threshold". A refusal raises AimNotScored and is never a number.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential.
"""
from aim_deepeval.metric import AimMhcMetric
from aim_deepeval.scoring import AimNotScored

__all__ = ["AimMhcMetric", "AimNotScored"]
