# DeepEval add-on

The DeepEval add-on (`aim_deepeval/`) adds one DeepEval custom metric, `AimMhcMetric`. It scores a seat order of judge ratings with the existing AIM Deploy seat scorer and reports the estimate: the location on the MHC scale, in logits, with its standard error. It adds no new scoring math.

AIM Deploy measures LLM outputs. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential.

## Where the ratings come from

By default the metric scores ratings you already hold. Give it a seat order (schema `aim.deploy.seat_order.v1`) in `test_case.metadata["seat_order"]`, or as JSON text in `test_case.actual_output`, or give `metadata["ratings"]` with `metadata["level"]`. This path makes no judge call, needs no key and makes no network call.

Live judge calls happen only if you opt in with `AimMhcMetric(threshold=..., live=True, level=..., judges=...)` and your own key in `VENICE_API_KEY`. The metric then runs the existing `live_judge` command (`python3 -B -m aim.deploy.tools.live_judge --live`) on `actual_output` and scores the seat order it writes. The add-on adds no network code of its own. Optional `max_calls` sets the limit for the existing command. By default the limit is the number of judges times the number of reads. If the live run does not finish, an error is raised and partial ratings are not scored.

## Install

DeepEval is optional. The base install of AIM Deploy gains no new dependency.

```
python3 -m venv .venv-deepeval
.venv-deepeval/bin/pip install . "deepeval>=4.3.7"
```

Or, once the extras are published: `pip install "xlnc-aim-deploy[deepeval]"`. The minimum tested version is DeepEval 4.3.7. Run from the repository root so `aim` and `aim_deepeval` import.

Turn DeepEval telemetry off before you run:

```
export DEEPEVAL_TELEMETRY_OPT_OUT=YES
```

## Minimal example

```python
from deepeval.test_case import LLMTestCase
from aim_deepeval import AimMhcMetric

order = open("data/seat_orders/order_l10.json", encoding="utf-8").read()
metric = AimMhcMetric(threshold=-1.0)  # your own threshold, on the logit scale
metric.measure(LLMTestCase(input="ratings already collected", actual_output=order))
print(metric.score)            # the estimate, in logits
print(metric.standard_error)   # its standard error
print(metric.reason)
print(metric.result_document)  # the full AIM Deploy result document
```

The value `-1.0` is only a placeholder for the threshold you choose. A runnable offline example is `examples/deepeval/run_example.py`.

## The threshold

`threshold` is required and has no default. If it is missing or `None`, `AimMhcMetric` raises `ValueError`. Set it on the logit scale, the same scale as the estimate.

`is_successful()` is true only when the estimate is at or above your threshold. It compares the estimate alone, not its standard error. When nothing was scored, `is_successful()` returns `None`.

DeepEval and promptfoo print their own labels, such as PASSED or FAILED, because their interfaces require a yes-or-no result. Those labels come from the tool, not XLNC. In AIM Deploy they mean only that the estimate was at or above, or below, the threshold you set. You choose the threshold, and XLNC does not recommend one. A threshold is not a pass mark, a standard or a certification, and an estimate near your threshold can fall on either side once its standard error is taken into account.

## The scale

A location is a measurement, not a pass mark.

`score` is the estimate: the location in logits on the MHC scale. It is a logit scale, not a score from 0 to 1. Do not rescale it, and do not average estimates from orders of different levels.

The reason string reads:

```
Estimate: [value]. Standard error: [X]. At or above your threshold: [yes/no], based on the estimate alone, not its standard error. COMMUNITY / UNSIGNED: not from a signed XLNC calibration pack. Not a credential.
```

## Refusals

A refusal is a valid result. It is never a number. When the scorer refuses an order, or no seat order is found, the metric sets DeepEval's `error` field, keeps `score` as `None`, stores the refusal document on `result_document`, and raises `AimNotScored`. With DeepEval's default error settings the exception stops the run. With `ignore_errors` DeepEval records the metric error itself. A refusal is never scored 0.

`a_measure` runs `measure` in a worker thread (`asyncio.to_thread`) and gives the same result.

## Example output

[../examples/deepeval/example_output.txt](../examples/deepeval/example_output.txt) begins with example output from a live run on January 2, 2027. That result is not a calibration. COMMUNITY / UNSIGNED. Not a credential. The same file then shows example output from the recorded offline fixture.

Regenerate the saved files offline from the repository root:

```
PYTHONDONTWRITEBYTECODE=1 python3 -B examples/regenerate_example_outputs.py
```

This script makes no judge calls. It copies the saved live result and rescores the offline fixture.

## Labels

COMMUNITY / UNSIGNED: not from a signed XLNC calibration pack. Not a credential.

DeepEval and promptfoo are trademarks of their respective owners. XLNC is not affiliated with or endorsed by them.

See also [DEEPEVAL_TO_SEAT_ORDER.md](DEEPEVAL_TO_SEAT_ORDER.md).
