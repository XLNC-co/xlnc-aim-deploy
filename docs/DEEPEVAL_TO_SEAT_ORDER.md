# From DeepEval results to a seat order

A judge's severity can change when the provider updates the endpoint. If you grade outputs with an LLM judge in DeepEval, you can score those grades with AIM Deploy to separate judge severity from the capability of the text.

To score a seat order from inside DeepEval, see the add-on page [DEEPEVAL.md](DEEPEVAL.md).

## What maps

A seat order (aim.deploy.seat_order.v1) holds one level from 8 to 12 and ratings of {identity, category}. The category is a whole number from 0 to 8, the order on the Model of Hierarchical Complexity (MHC) scale that the judge read in the text.

- If your DeepEval judge was asked to return an MHC category from 0 to 8, copy that category into the seat order.
- A DeepEval metric score, or its success flag, is not an MHC category. Do not rescale it.

## Steps

1. Save the DeepEval test results, including the judge output for each text.
2. Keep only judge outputs that are MHC categories.
3. Write one seat order per text, using the exact seat identity strings from: python3 -B -m aim.deploy.tools.score_order --list-level <level>
4. Score it: python3 -B -m aim.deploy.tools.score_order --order ORDER.json

DeepEval metrics report a score and a success flag. An AIM Deploy location is a measurement, not a pass or fail, so keep the result document as data. A refusal is a valid result. It is never a 0, a pass, or a fail.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential.

See also EXPORT_TO_SEAT_ORDER.md.

Free working session. If your team already measures a scale with one of these tools, XLNC offers a free working session in which AIM Deploy checks the instrument behind that scale on your own machine. Bring the scale your team already measures and the results you already have on it. One session shows the instrument's severity on that scale. It does not by itself settle whether a later score moved because the model changed.
