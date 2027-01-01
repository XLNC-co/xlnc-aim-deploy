# Intended use

This page states what AIM Deploy measures, what it does not measure, how to read a result, and which uses are out of scope without your own separate validation. It is written so that you can file it with your own records.

## What is measured

AIM Deploy ships ready to run with one scale, the Model of Hierarchical Complexity (MHC) scale. On that scale it measures the hierarchical complexity of a text: how complex the performance recorded in the text is, by the way its actions are organized and not by its subject matter. [MHC_SCALE.md](MHC_SCALE.md) explains the scale.

A text is the behavioral residual of a performer: the recorded trace of what the performer did. The performer may be a person, an AI or a robot.

Designed for behavioral residuals (texts) from people, AI systems, or robots; the shipped calibration and validation evidence covers AI-generated texts only.

Items are stimuli. They are not the performer and they are not the text being scored.

## What is not measured

The MHC scale does not measure:

- correctness: whether what the text says is true or right;
- compliance: whether the text meets a law, a standard, a policy or a procedure;
- omission: whether something the text should contain is missing;
- invented content: whether the text states things that have no source;
- harm: whether the text, or acting on it, could hurt someone.

A text can sit high on the MHC scale and still be wrong, incomplete, invented or harmful. Each of these qualities needs its own check, separate from the MHC location.

## How to read a result

- A location with its standard error is a measurement. It is never a pass, a fail or a 0. Read the two together, on the named scale.
- A seat result is a location and a range. A seat result makes no level claim. A Likely MHC Stage shown in the local app is a display-only indicator and not a level claim.
- The bundled packs are COMMUNITY / UNSIGNED and are not a credential. A result scored with them is not a credential either.
- Calibration age alone is not drift. The age of a pack says when the calibration was made. It does not show that a judge has changed.

## Uses out of scope without your own separate validation

Do not use a result for any of these without your own separate validation of that use, on your own texts, judges and conditions:

- an acceptance or release decision on the location alone;
- a safety or compliance determination.

The MHC probe was calibrated on AI outputs, not on people, and has not been checked for scoring individual people. If you use results in decisions about a person, you are responsible for the validity evidence and legal duties of that use.

The evidence shipped with AIM Deploy does not support these uses. If you do that validation, keep its evidence with your own records.

## What has not been checked

[CERTAINTY.md](CERTAINTY.md) says of the Cal-2027.01 seat calibration: "No independent party has checked these numbers, and there is no external validity evidence."

That page gives the limits of a seat result in full. [TRUST_AND_RIGOR.md](TRUST_AND_RIGOR.md) gives the figures and known weaknesses of the published item banks.

## Pages for your own records

- [REQUIREMENTS.md](REQUIREMENTS.md) lists what the software is required to do, with the test for each requirement.
- [KNOWN_PROBLEMS.md](KNOWN_PROBLEMS.md) lists the limits and the problems that are still open.
- [RELEASE_NOTES.md](RELEASE_NOTES.md) lists what changed.
