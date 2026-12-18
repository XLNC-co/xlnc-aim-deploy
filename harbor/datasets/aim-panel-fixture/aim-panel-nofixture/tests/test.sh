#!/bin/sh
# Not used: these tasks are scored by the host-side AimVerifier (job config verifier.import_path).
# Without it, no reward is written, so Harbor records an error (never a 0).
echo 'aim-panel-fixture: run with harbor/job_configs/aim_panel.yaml (host-side AimVerifier)' >&2
exit 1
