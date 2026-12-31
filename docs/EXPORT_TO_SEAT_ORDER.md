# Export paths from Langfuse, Braintrust, and LangSmith to a seat order

This page shows how to take exported evaluation data from Langfuse, Braintrust, or LangSmith and write one seat order JSON document (`aim.deploy.seat_order.v1`) that the existing seat scorer can score. It is documentation only. This repository ships no converter for these tools.

The examples use invented example data only. They hold no real person-level values.

A seat order names one level from 8 to 12 and lists ratings. Each rating has an `identity` string and a `category`, a whole number from 0 to 8. The category is the order on the Model of Hierarchical Complexity (MHC) scale that the judge read in the text. See [MHC_SCALE.md](MHC_SCALE.md) for what categories 0 to 8 stand for.

```
python3 -B -m aim.deploy.tools.score_order --list-level 10
python3 -B -m aim.deploy.tools.score_order --order ORDER.json
```

`--list-level` prints the exact seat identity strings for that level. Copy those strings into the order. An identity the pack does not know is refused.

A refusal is a valid result. It is never a 0, a pass, or a fail. Report the refusal as printed, and say the order was not scored.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential. Scoring ratings you already hold needs no key and makes no network call. For a computer with no network, and for the conditions a rating must meet, see [OFFLINE_USE.md](OFFLINE_USE.md).

## Mapping rules that apply to every tool

Map an exported value to a category from 0 to 8 only when that exported value was already an MHC category.

Do not rescale a 0 to 1 score, a percent, a pass flag, a boolean, a free-text note, or any other score into categories 0 to 8. Do not round, bin, or stretch a score onto that range.

Map the evaluator name to a seat identity exactly. The identity string must match a seat of the named level, including any date suffix. The scorer does not guess which identity a nearby name meant.

If the export does not already hold MHC categories, stop. Do not invent categories from another scale.

Optional field `ratings_are`: use `"distinct_items"` only when the ratings are of different items. If you omit it, several ratings of one text by one judge count as repeat calls of one prompt.

Declaring `"ratings_are": "distinct_items"` sets the repeat-call correlation to 0. When a judge gave more than one rating, that lowers the reported standard error. The declaration is yours: the scorer cannot check it. It is recorded in the run record, and `score_order` announces it on standard error with `This order declares distinct items; the repeat-call correlation is set to 0.` Never declare it for repeat calls on one text. See [VERIFY_A_RESULT.md](VERIFY_A_RESULT.md).

## Langfuse

Langfuse scores can be `NUMERIC`, `CATEGORICAL`, `BOOLEAN`, or `TEXT`. A Langfuse score is not automatically an MHC category.

- `NUMERIC` is a float. A value such as `0.9` is not an MHC category. A `NUMERIC` value is an MHC category only when the score was recorded as that category, as a whole number from 0 to 8.
- `CATEGORICAL` is a string label. A label such as `"correct"` is not an MHC category. Map a categorical value only when the exported label is the MHC category itself, written as `0` through `8`.
- `BOOLEAN` is a pass or fail style value (`0` or `1`, or true or false). It is not an MHC category.
- `TEXT` is a free-form string. It is not an MHC category.

You can export scores with the Langfuse scores API (`GET /api/public/v3/scores`) or with a scheduled blob export. In both cases, keep `dataType` (or `data_type`) beside the value. Branch on that type. Do not treat every score as a number that can be turned into a category.

Map the evaluator name to a seat identity exactly. In the example below, the evaluator name is already the seat identity `mistral-small-3-2-24b-instruct`. If your evaluator name is a display label, replace it with the exact seat identity from `--list-level` before you write the order.

### Worked example: Langfuse export to a seat order

Example export. Four `NUMERIC` scores named `mhc_category` were recorded as MHC categories. Four other scores on the same traces use the other Langfuse types, or a 0 to 1 `NUMERIC` value. Those four are left out of the seat order.

```json
{
  "data": [
    {
      "id": "score-example-1",
      "name": "mhc_category",
      "value": 5,
      "dataType": "NUMERIC",
      "source": "EVAL",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    },
    {
      "id": "score-example-2",
      "name": "mhc_category",
      "value": 6,
      "dataType": "NUMERIC",
      "source": "EVAL",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    },
    {
      "id": "score-example-3",
      "name": "mhc_category",
      "value": 5,
      "dataType": "NUMERIC",
      "source": "EVAL",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    },
    {
      "id": "score-example-4",
      "name": "mhc_category",
      "value": 5,
      "dataType": "NUMERIC",
      "source": "EVAL",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    },
    {
      "id": "score-example-helpfulness",
      "name": "helpfulness",
      "value": 0.9,
      "dataType": "NUMERIC",
      "source": "EVAL",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    },
    {
      "id": "score-example-tone",
      "name": "tone",
      "value": "formal",
      "dataType": "CATEGORICAL",
      "source": "EVAL",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    },
    {
      "id": "score-example-format",
      "name": "format_ok",
      "value": true,
      "dataType": "BOOLEAN",
      "source": "EVAL",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    },
    {
      "id": "score-example-note",
      "name": "reviewer_note",
      "value": "The answer names one general idea.",
      "dataType": "TEXT",
      "source": "ANNOTATION",
      "metadata": {
        "evaluator": "mistral-small-3-2-24b-instruct",
        "example_text_id": "example-text-a"
      }
    }
  ]
}
```

Hand mapping:

| Export field | Keep? | Seat order field |
| --- | --- | --- |
| `metadata.evaluator` = `mistral-small-3-2-24b-instruct` | Yes, exact seat identity | `identity` |
| `name` = `mhc_category`, `dataType` = `NUMERIC`, `value` = 5, 6, 5, 5 | Yes, these values were MHC categories | `category` |
| `helpfulness` = 0.9 | No. Do not rescale 0.9 into a category | none |
| `tone` = `"formal"` | No. A categorical label is not an MHC category | none |
| `format_ok` = true | No. A boolean is not an MHC category | none |
| `reviewer_note` text | No. Text is not an MHC category | none |
| Caller names level 10 | Yes | `level` |

Seat order written from that mapping:

```json
{
  "schema": "aim.deploy.seat_order.v1",
  "level": 10,
  "ratings": [
    {"identity": "mistral-small-3-2-24b-instruct", "category": 5},
    {"identity": "mistral-small-3-2-24b-instruct", "category": 6},
    {"identity": "mistral-small-3-2-24b-instruct", "category": 5},
    {"identity": "mistral-small-3-2-24b-instruct", "category": 5}
  ]
}
```

Score it offline from the repository root after you save the order as `langfuse_example_order.json`:

```
python3 -B -m aim.deploy.tools.score_order --order langfuse_example_order.json --format text
```

## Braintrust

Braintrust scorers return a numeric score between 0 and 1. That score is not an MHC category.

**Do not rescale a 0 to 1 Braintrust score into categories 0 to 8.** A score of `0.75` is not category 6, and a score of `1` is not category 8. Do not multiply by 8, do not round onto 0 to 8, and do not treat a pass threshold as a category.

A Braintrust classifier returns a categorical label. A label is not an MHC category unless the exported label is the MHC category itself.

You can download an experiment as JSON or CSV from the Braintrust experiment view. The export includes inputs, outputs, scores, and metadata. Use an MHC category only when that category was stored as its own field, for example in the task output or in metadata, and the stored value is already a whole number from 0 to 8.

Map the scorer or judge name to a seat identity exactly.

### Worked example: Braintrust export to a seat order

Example export. Each row stores `output.mhc_category` as an MHC category. Each row also stores a Braintrust scorer result `Factuality` between 0 and 1. Only `mhc_category` is copied into the seat order. `Factuality` is left unused.

```json
[
  {
    "id": "row-example-1",
    "input": {"example_text_id": "example-text-b"},
    "output": {"mhc_category": 5},
    "scores": {"Factuality": 0.75},
    "metadata": {
      "judge": "nvidia-nemotron-3-5-super-vl-120b-a12b",
      "level": 10
    }
  },
  {
    "id": "row-example-2",
    "input": {"example_text_id": "example-text-b"},
    "output": {"mhc_category": 5},
    "scores": {"Factuality": 0.5},
    "metadata": {
      "judge": "nvidia-nemotron-3-5-super-vl-120b-a12b",
      "level": 10
    }
  },
  {
    "id": "row-example-3",
    "input": {"example_text_id": "example-text-b"},
    "output": {"mhc_category": 6},
    "scores": {"Factuality": 1},
    "metadata": {
      "judge": "nvidia-nemotron-3-5-super-vl-120b-a12b",
      "level": 10
    }
  },
  {
    "id": "row-example-4",
    "input": {"example_text_id": "example-text-b"},
    "output": {"mhc_category": 5},
    "scores": {"Factuality": 0.25},
    "metadata": {
      "judge": "nvidia-nemotron-3-5-super-vl-120b-a12b",
      "level": 10
    }
  }
]
```

Hand mapping:

| Export field | Keep? | Seat order field |
| --- | --- | --- |
| `metadata.judge` = `nvidia-nemotron-3-5-super-vl-120b-a12b` | Yes, exact seat identity | `identity` |
| `output.mhc_category` = 5, 5, 6, 5 | Yes, these values were MHC categories | `category` |
| `scores.Factuality` = 0.75, 0.5, 1, 0.25 | No. Do not rescale 0 to 1 scores into categories 0 to 8 | none |
| Caller names level 10 | Yes | `level` |

Seat order written from that mapping:

```json
{
  "schema": "aim.deploy.seat_order.v1",
  "level": 10,
  "ratings": [
    {"identity": "nvidia-nemotron-3-5-super-vl-120b-a12b", "category": 5},
    {"identity": "nvidia-nemotron-3-5-super-vl-120b-a12b", "category": 5},
    {"identity": "nvidia-nemotron-3-5-super-vl-120b-a12b", "category": 6},
    {"identity": "nvidia-nemotron-3-5-super-vl-120b-a12b", "category": 5}
  ]
}
```

Score it offline after you save the order as `braintrust_example_order.json`:

```
python3 -B -m aim.deploy.tools.score_order --order braintrust_example_order.json --format text
```

## LangSmith

LangSmith feedback has a numeric `score` and a string `value`. Experiments can be downloaded as CSV. The CSV includes feedback columns, often named like `feedback.<evaluator>`.

A numeric feedback `score` is not automatically an MHC category. A string `value` is not automatically an MHC category.

**Do not rescale a LangSmith numeric score into categories 0 to 8.** A score of `0.8` is not category 6. A score of `1` is not a pass in this repository, and it is not category 8.

Map a feedback record only when the exported `score` or `value` was already an MHC category: a whole number from 0 to 8, or that same whole number written as text. If `score` and `value` disagree, stop and inspect the export. Do not pick one by rescaling.

Map the evaluator name to a seat identity exactly.

### Worked example: LangSmith CSV export to a seat order

Example CSV download. Feedback key `mhc_category` stored the MHC category in both `score` and `value`. Feedback key `helpfulness` stored a 0 to 1 score and a string label. Only `mhc_category` is copied into the seat order.

```csv
id,outputs.example_text_id,feedback.mhc_category.score,feedback.mhc_category.value,feedback.helpfulness.score,feedback.helpfulness.value,metadata.judge,metadata.level
run-example-1,example-text-c,6,6,0.8,helpful,mistral-small-3-2-24b-instruct,11
run-example-2,example-text-c,5,5,0.6,partial,mistral-small-3-2-24b-instruct,11
run-example-3,example-text-c,6,6,0.9,helpful,mistral-small-3-2-24b-instruct,11
run-example-4,example-text-c,6,6,0.7,helpful,mistral-small-3-2-24b-instruct,11
```

Hand mapping:

| Export field | Keep? | Seat order field |
| --- | --- | --- |
| `metadata.judge` = `mistral-small-3-2-24b-instruct` | Yes, exact seat identity | `identity` |
| `feedback.mhc_category.score` / `.value` = 6, 5, 6, 6 | Yes, these values were MHC categories | `category` |
| `feedback.helpfulness.score` = 0.8, 0.6, 0.9, 0.7 | No. Do not rescale these scores into categories 0 to 8 | none |
| `feedback.helpfulness.value` = `helpful` or `partial` | No. A string label is not an MHC category | none |
| Caller names level 11 | Yes | `level` |

Seat order written from that mapping:

```json
{
  "schema": "aim.deploy.seat_order.v1",
  "level": 11,
  "ratings": [
    {"identity": "mistral-small-3-2-24b-instruct", "category": 6},
    {"identity": "mistral-small-3-2-24b-instruct", "category": 5},
    {"identity": "mistral-small-3-2-24b-instruct", "category": 6},
    {"identity": "mistral-small-3-2-24b-instruct", "category": 6}
  ]
}
```

Score it offline after you save the order as `langsmith_example_order.json`:

```
python3 -B -m aim.deploy.tools.score_order --order langsmith_example_order.json --format text
```

## After scoring

Read the location together with its standard error and range. The bundled packs are COMMUNITY / UNSIGNED and are not a credential.

If the scorer refuses the order, that refusal is the result. It is never a 0, a pass, or a fail. Common causes include an identity that is not an exact seat string, and a category that is not a whole number from 0 to 8.

This page does not add a converter, a network call, or a change to calibration numbers.

Free working session. If your team already measures a scale with one of these tools, XLNC offers a free working session in which AIM Deploy checks the instrument behind that scale on your own machine. Bring the scale your team already measures and the results you already have on it. One session shows the instrument's severity on that scale. It does not by itself settle whether a later score moved because the model changed.
