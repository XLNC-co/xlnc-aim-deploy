# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Switch the opt-in anonymous first-score count on or off, or show its status.

  python3 -B -m aim.deploy.tools.telemetry on | off | status

See aim/deploy/telemetry.py and docs/PRIVACY.md.
"""
import sys

from aim.deploy.telemetry import main

if __name__ == "__main__":
    sys.exit(main())
