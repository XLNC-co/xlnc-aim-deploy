# Refusals and limits

## Refusals

A refusal is a valid result. It is never a 0, never a pass, and never a fail.

When the scorer refuses an order it prints one JSON document with `scored`
false and a `refusal` object that has a code, a message, and a kind. The exit
code is 3, 4, 5 or 70, depending on the kind of refusal. Exit code 64 means the
command line arguments were wrong.

Common causes:

- A seat identity that the pack does not know at that level (for example
  IDENTITY_UNKNOWN). Fix: list the seats for the level and use the exact strings.
- A category that is not a whole number from 0 to 8.
- Every rating in the lowest category, or every rating in the highest category.
  Such ratings do not give a finite location.

Report the refusal as printed. Do not retry with changed ratings unless the user
asks, and never replace a refusal with a number.

## Limits to keep with every result

- The bundled packs are COMMUNITY / UNSIGNED and are not a credential.
- The default calibration was accepted by one model family only, with no review
  by a second model family. That is not an external validity claim.
- The standard error leaves out the link terms, the uncertainty of the step
  values, the effect that the OVERFIT tag marks, and the gap between a FIXED_ROW
  seat and the calibration's own estimate. The true uncertainty can be larger.
- The result makes no level claim. The level is the one the caller named.
- The stop rule used by adaptive live runs is marked UNCERTIFIED. Do not read a
  stopped result as a verified 80% or 95% result.

Source: README.md and docs/CERTAINTY.md in
https://github.com/XLNC-co/xlnc-aim-deploy
