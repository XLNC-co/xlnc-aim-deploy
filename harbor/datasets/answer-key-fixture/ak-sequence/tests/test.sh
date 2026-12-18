#!/bin/sh
# Deterministic answer-key check: stdlib Python only, no network, no model calls.
# grade.py writes /logs/verifier/reward.json, or on a missing/empty/unparseable answers file writes no reward
# (Harbor then records RewardFileNotFoundError: an error, never a 0).
mkdir -p /logs/verifier
exec python3 /tests/grade.py
