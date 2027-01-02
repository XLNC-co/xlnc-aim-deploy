# From promptfoo results to a seat order

A judge's severity can change when the provider updates the endpoint. If you grade outputs with an LLM judge in promptfoo, you can score those grades with AIM Deploy to separate judge severity from the capability of the text.

To score a seat order from inside promptfoo, see the add-on page [PROMPTFOO.md](PROMPTFOO.md).

## What maps

A seat order (aim.deploy.seat_order.v1) holds one level from 8 to 12 and ratings of {identity, category}. The category is a whole number from 0 to 8, the order on the Model of Hierarchical Complexity (MHC) scale that the judge read in the text.

- If your promptfoo judge was asked to return an MHC category from 0 to 8, copy that category into the seat order.
- If your promptfoo result is a pass flag, a score from 0 to 1, or any other grade, stop. Do not rescale it into categories 0 to 8.
- Map the judge to a seat identity exactly. List the identities with: python3 -B -m aim.deploy.tools.score_order --list-level 10

## Steps

1. Export the promptfoo results as JSON or CSV.
2. Keep only rows whose judge output is an MHC category.
3. Write one seat order per text, with the level you named.
4. Score it: python3 -B -m aim.deploy.tools.score_order --order ORDER.json

A refusal is a valid result. It is never a 0, a pass, or a fail. promptfoo assertions expect a pass value, so keep the AIM Deploy result document beside the promptfoo result instead of turning it into an assertion.

The bundled packs are COMMUNITY / UNSIGNED and are not a credential.

See also EXPORT_TO_SEAT_ORDER.md.

Free working session. If your team already measures a scale with one of these tools, XLNC offers a free working session in which AIM Deploy checks the instrument behind that scale on your own machine. Bring the scale your team already measures and the results you already have on it. One session shows the instrument's severity on that scale. It does not by itself settle whether a later score moved because the model changed.
