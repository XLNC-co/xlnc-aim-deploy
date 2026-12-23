# AIM Deploy Inspect AI adapter

AIM Deploy scores a seat order of judge ratings with a many-facet Rasch model and returns a location in logits
with a standard error. This adapter lives in this repository, beside the Harbor add-on. It calls the existing
seat scorer and maps the result to an Inspect `Score`. It does not change the release, the calibration packs,
or any pinned file.

Inspect AI is an optional dependency. The AIM Deploy test suite runs without it. This adapter makes no live
judge calls and no network calls. Scoring ratings you already hold needs no key and costs $0.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential.

Free working session. If your team already measures a scale with one of these tools, XLNC offers a free working session in which AIM Deploy checks the instrument behind that scale on your own machine. Bring the scale your team already measures and the results you already have on it. One session shows the instrument's severity on that scale. It does not by itself settle whether a later score moved because the model changed.

## Install Inspect AI (optional)

```
python3 -m venv .venv-inspect
.venv-inspect/bin/pip install -r requirements.txt -r aim_inspect/requirements-inspect.txt
```

Run from the repository root so `aim` and `aim_inspect` import.

## Score a seat order

```python
from aim_inspect import score_seat_order

score = score_seat_order(order)  # mapping, JSON text, or UTF-8 bytes
```

`order` uses schema `aim.deploy.seat_order.v1`: a level from 8 to 12 and ratings of `{identity, category}`,
with category a whole number from 0 to 8. Example orders are in `data/seat_orders/`.

## How a result maps

| AIM Deploy result | Inspect Score |
| --- | --- |
| Scored | `value` is `{"location": <logits>, "se": <standard error>}`. Metadata repeats location, se, range, and the full result document. Explanation holds the result block lines. |
| Refusal | `Score.unscored()`. `reason` is the refusal code. Explanation and metadata keep the refusal code and message. |

A refusal is a valid result. It is never a 0, never a pass, and never a fail. The location is a measurement.
This adapter does not turn it into a pass or fail.

Each score carries:

```
COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).
The bundled packs are COMMUNITY / UNSIGNED and are not a credential.
```

## Use as an Inspect scorer

```python
from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from aim_inspect import aim_seat_scorer

@task
def seat_order_task():
    return Task(
        dataset=[
            Sample(
                input="score the ratings already collected for this text",
                metadata={"seat_order": order, "pack": "cal_2027_01_b9offset_only_r5"},
            )
        ],
        scorer=aim_seat_scorer(),
    )
```

The scorer reads the seat order from `sample.metadata["seat_order"]`, then from the target text, then from the
model completion. Optional `sample.metadata["pack"]` names a seat pack.

Metrics are per-key means of `location` and `se`. They are not accuracy and not a pass rate. Do not average
locations from orders of different levels.

## Tests

The adapter tests live in `tests/test_inspect_adapter.py` and run with the rest of the offline suite:

```
python3 -B -m unittest discover -s tests
```

Those tests use a small Score stand-in when `inspect_ai` is not installed. When `inspect_ai` is installed in
the same environment, the same tests also check the mapping against Inspect's real `Score.unscored()`.
