"""DeepEval example for the AIM Deploy metric. Offline: recorded example ratings, no key, no judge call.

Run from the repository root, with DeepEval telemetry off:
    DEEPEVAL_TELEMETRY_OPT_OUT=YES python3 -B examples/deepeval/run_example.py

threshold is required and has no default. -1.0 here is only an example threshold chosen for this example.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from aim_deepeval import AimMhcMetric, AimNotScored  # noqa: E402


class ExampleCase:
    """The fields of a DeepEval LLMTestCase that the metric reads."""

    def __init__(self, actual_output, metadata=None):
        self.input = "recorded example ratings"
        self.actual_output = actual_output
        self.metadata = metadata


def main():
    metric = AimMhcMetric(threshold=-1.0)
    order = (HERE / "order_l10.json").read_text(encoding="utf-8")
    score = metric.measure(ExampleCase(order))
    print("score (location, logits):", score)
    print("standard error:", metric.standard_error)
    print("at or above your threshold:", metric.is_successful())
    print("reason:", metric.reason)
    refused = (HERE / "order_refused.json").read_text(encoding="utf-8")
    try:
        metric.measure(ExampleCase(refused))
    except AimNotScored as exc:
        print("refusal:", exc)
        print("score after refusal:", metric.score, "error set:", metric.error is not None)
    if "--deepeval" in sys.argv:
        from deepeval import evaluate
        from deepeval.test_case import LLMTestCase
        evaluate(
            test_cases=[LLMTestCase(input="recorded example ratings", actual_output=order)],
            metrics=[AimMhcMetric(threshold=-1.0)],
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
