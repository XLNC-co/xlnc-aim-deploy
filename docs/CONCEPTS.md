# Concepts

This page explains how AIM Deploy measures a scale. It is not a how-to. For a first run, see [QUICKSTART.md](QUICKSTART.md). For limits of a seat result, see [CERTAINTY.md](CERTAINTY.md).

## Glossary

- **Scale.** A ruler for one construct. AIM Deploy ships the Model of Hierarchical Complexity (MHC) scale ready to run.
- **Item.** A stimulus on that scale.
- **Text.** The behavioral residual of a performer: a person, an AI, or a robot. The instrument is designed for all three. This repository does not claim demonstrated measurements of people or robots.
- **Judge.** A rater whose severity is calibrated on the scale.
- **Location.** Where a text sits on the named scale, in logits.
- **Standard error (SE).** Uncertainty about that location. It is not a pass or fail grade.
- **Range.** Location with its uncertainty. A range is not a hard bound.
- **Pack.** A calibration file set. A signed XLNC pack is verified locally with Ed25519. A signature shows who issued a pack and that it has not changed. It is not proof that its values are accurate. An unsigned pack is COMMUNITY / UNSIGNED. It is not a credential.

## Why a Rasch ruler beats a raw pass rate

A raw pass rate counts correct answers. The count depends on which items were used and on how harsh the rater was. Optimizing that count can raise the score while the capability stays still.

A Rasch ruler places item difficulty and performer location on the same scale and states a standard error with each estimate. AIM Deploy also separates judge severity from the text. A judge that got harsher after a provider update should not look like a performer that got worse.

NIST AI 800-3 notes that intervals on a latent scale keep their meaning across chosen tasks, and that raw benchmark scores do not have that property. NIST is a cited source. It is not an endorsement of XLNC.

## Three-step workflow

1. Measure what the task requires on MHC using a representative sample of task statements.
2. Compare performers on the same ruler: LLMs, prompts, people, or robots whose performance can be recorded in a file.
3. Check each other quality standard, such as accuracy, hallucination, or persuasion, on its own scale. Then weigh capability, cost, speed, and volume.

Ships with the MHC scale ready to run out of the box; bring or commission other scales as local packs. AIM Deploy scores ratings given as MHC categories 0 to 8 from a calibrated judge. A pass flag or a 0 to 1 score is not converted.

## Reading SE and uncertainty

Read a result as location plus SE on the named scale. The 80%, 95%, and 99% UI settings are stopping and display settings for that uncertainty. They are not verified accuracy claims. A cost or time stop leaves a run undecided.

A refusal or an extreme rating pattern is never reported as 0. Likely MHC Stage is a display-only indicator from the Oct 25, 2026 linked cuts. It is not a level claim.

## Dual MCpk and failover

Judge MCpk orders judges. Item MCpk orders items after Rasch fit admission: MnSq above 1.50 is rejected, and MnSq below 0.50 is acceptable. A negative Judge MCpk is not a verdict on a judge.

AIM selects from the active calibrated pool and can fail over to another active judge. Disabling a judge excludes it from selection and failover for the session. Keep multiple families active to reduce uncertainty and preserve backups.

## Same-panel comparison

Two targets can be compared only when they were scored by the same seats, at the same level, under the same calibration release. See [SAME_PANEL_COMPARISON.md](SAME_PANEL_COMPARISON.md). A mismatch is refused with `LEVEL_MISMATCH`, `RELEASE_MISMATCH`, or `PANEL_SEATS_MISMATCH`. The comparison is a location difference. It is not a pass or fail grade.

## Calibration drift and Annual Updates

A provider update can change the judge behind the same model name. XLNC checks monthly for quiet unreported drift and weekly for better, faster, or cheaper models, and updates only when useful. Annual Public LLM Judge Calibration Updates ships signed packs. A 100-day notice in this repository is age only. Scores still use that pack.

## Privacy

Offline scoring sends nothing off the machine. A live run sends text only to the provider you chose. Keys stay in session memory only. AIM Deploy adds no telemetry, apart from one optional anonymous count that is off unless you turn it on (see [PRIVACY.md](PRIVACY.md)).

## Verified public references

These links open online pages.

Product and scales:

- [AIM Deploy](https://xlnc.co/aim-deploy?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [Scales index](https://xlnc.co/scales-index?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [MHC scale specification](https://xlnc.co/scale-mhc?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027#mhc-scale-specification)
- [FAQ](https://xlnc.co/faq?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)

Blog posts:

- [Measure the task, then the performers, then the process](https://xlnc.co/blog/measure-the-task-then-the-performers-then-the-process?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [Benchmaxxing is a measurement failure](https://xlnc.co/blog/benchmaxxing-is-a-measurement-failure?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [Binary vs continuous evals: measure, then decide](https://xlnc.co/blog/binary-vs-continuous-evals-measure-then-decide?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [Did your model improve, or did your LLM judge drift?](https://xlnc.co/blog/did-your-model-improve-or-did-your-llm-judge-drift?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [Why kappa and agreement scores hide judge bias](https://xlnc.co/blog/why-kappa-and-agreement-scores-hide-judge-bias?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [Use a judge only where it was measured](https://xlnc.co/blog/use-a-judge-only-where-it-was-measured?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [Match evaluation rigor to stakes](https://xlnc.co/blog/match-evaluation-rigor-to-stakes?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)
- [How AIM Deploy works alongside Inspect AI and Langfuse](https://xlnc.co/blog/how-aim-deploy-works-alongside-inspect-ai-and-langfuse?utm_source=github&utm_medium=documentation&utm_campaign=aim-deploy-2027)

Research:

- Barney, Wind, and Krishna (2026), *International Journal of Assessment Tools in Education* 13(1), 224–247. [https://doi.org/10.21449/ijate.1788563](https://doi.org/10.21449/ijate.1788563)
- Thornton, Barney, and Fisher (2026), MASEMECS preprint. [https://www.preprints.org/manuscript/202611.2752](https://www.preprints.org/manuscript/202611.2752)
- Barney, Thornton, and Fisher (2026), NIST AI Metrology Submissions issue 28. This is a proposal, not a NIST endorsement. [https://github.com/usnistgov/ai-metrology-submissions/issues/28](https://github.com/usnistgov/ai-metrology-submissions/issues/28)
- NIST AI 800-3. [https://doi.org/10.6028/NIST.AI.800-3](https://doi.org/10.6028/NIST.AI.800-3)
