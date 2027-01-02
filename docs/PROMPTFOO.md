# promptfoo add-on

The promptfoo add-on (`aim_promptfoo/assert_aim.py`) is a promptfoo Python assertion, `get_assert(output, context)`. It scores a seat order of judge ratings with the existing AIM Deploy seat scorer and reports the estimate: the location on the MHC scale, in logits, with its standard error. It adds no new scoring math.

AIM Deploy measures LLM outputs. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential.

## Where the ratings come from

By default the assertion scores ratings you already hold. It reads a seat order (schema `aim.deploy.seat_order.v1`) from `vars.seat_order`, from the test metadata, or from the provider output when that output is a seat order as JSON. It also accepts `vars.ratings` with `vars.level`. This path makes no judge call, needs no key and makes no network call.

Live judge calls happen only if you opt in with `live: true` in the assertion config, with `level` and `judges`, and your own key in `VENICE_API_KEY`. The assertion then runs the existing `live_judge` command on the output and scores the seat order it writes. The add-on adds no network code of its own. Optional `max_calls` sets the limit for the existing command. By default the limit is the number of judges times the number of reads. If the live run does not finish, an error is raised and partial ratings are not scored.

## Install

promptfoo is a Node.js tool. Install Node.js (promptfoo 0.128.0 requires ^22.22.2, ^24.15.0 or 26 and later), then run promptfoo with `npx`. The assertion needs no extra Python dependency, and the base install of AIM Deploy gains no new dependency. The minimum tested version is promptfoo 0.128.0. promptfoo runs the assertion with `python3`, which must be Python 3.12 or newer with numpy installed (see `requirements.txt`).

Turn promptfoo telemetry off before you run:

```
export PROMPTFOO_DISABLE_TELEMETRY=1
```

## Minimal example

`examples/promptfoo/promptfooconfig.yaml`:

```yaml
prompts:
  - '{{seat_order}}'
providers:
  - echo
defaultTest:
  assert:
    - type: python
      value: file://../../aim_promptfoo/assert_aim.py
      config:
        threshold: -1.0   # your own threshold, on the logit scale
tests:
  - vars:
      seat_order: file://orders/order_l10.json
```

```
cd examples/promptfoo
PROMPTFOO_DISABLE_TELEMETRY=1 npx promptfoo@0.128.0 eval -c promptfooconfig.yaml
```

The value `-1.0` is only a placeholder for the threshold you choose.

The assertion returns `{"pass", "score", "reason", "namedScores"}`. `score` is the estimate in logits. The yes-or-no field is true only when the estimate is at or above your threshold. `namedScores` holds `aim_location` and `aim_standard_error`, and `metadata.result_document` holds the full AIM Deploy result document.

## The threshold

`threshold` comes from the assertion config (`config.threshold`) and is required. It has no default. If it is missing or `null`, the assertion raises `ValueError`. Set it on the logit scale, the same scale as the estimate.

The yes-or-no result is true only when the estimate is at or above your threshold. It compares the estimate alone, not its standard error.

DeepEval and promptfoo print their own labels, such as PASSED or FAILED, because their interfaces require a yes-or-no result. Those labels come from the tool, not XLNC. In AIM Deploy they mean only that the estimate was at or above, or below, the threshold you set. You choose the threshold, and XLNC does not recommend one. A threshold is not a pass mark, a standard or a certification, and an estimate near your threshold can fall on either side once its standard error is taken into account.

## The scale

A location is a measurement, not a pass mark.

The score is the estimate: the location in logits on the MHC scale. It is a logit scale, not a score from 0 to 1. Do not rescale it, and do not average estimates from orders of different levels.

The reason string reads:

```
Estimate: [value]. Standard error: [X]. At or above your threshold: [yes/no], based on the estimate alone, not its standard error. COMMUNITY / UNSIGNED: not from a signed XLNC calibration pack. Not a credential.
```

## Refusals

A refusal is a valid result. It is never a number. When the scorer refuses an order, or no seat order is found, the assertion raises `AimNotScored` and returns no score.

promptfoo 0.128.0 catches an exception from a Python assertion. It stores the row as a failed assertion with score 0 and puts the exception text in the row's error field. That stored 0 is promptfoo's record of the exception, not an AIM Deploy estimate. Read the error text: a row whose error names `AimNotScored` was not scored.

## Example output

[../examples/promptfoo/example_output.txt](../examples/promptfoo/example_output.txt) begins with example output from a live run on January 2, 2027. That result is not a calibration. COMMUNITY / UNSIGNED. Not a credential. The same file then shows example output from the recorded offline fixture.

Regenerate the saved files offline from the repository root:

```
PYTHONDONTWRITEBYTECODE=1 python3 -B examples/regenerate_example_outputs.py
```

This script makes no judge calls. It copies the saved live result and rescores the offline fixture.

## Labels

COMMUNITY / UNSIGNED: not from a signed XLNC calibration pack. Not a credential.

DeepEval and promptfoo are trademarks of their respective owners. XLNC is not affiliated with or endorsed by them.

See also [PROMPTFOO_TO_SEAT_ORDER.md](PROMPTFOO_TO_SEAT_ORDER.md).
