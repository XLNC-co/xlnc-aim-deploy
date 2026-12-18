# answer-key-fixture

Local Harbor fixture dataset for AIM Deploy (one behavior per task, deterministic answer-key grading, no network, no model calls). Generated from `aim_harbor/answer_key/fixture_spec.py`; do not edit by hand.

Each task's `task.toml` declares `[metadata] mhc_level`, the task's level on the Model of Hierarchical Complexity (MHC) scale. The sweep turns it into the item location for the Rasch measure (`mhc_to_logit`: center 10.5, 0.8 logits per stage). These are fixture values set by the task author for the demo, not calibrated.
