# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Entry point. Run it with the command in ui/README.md (Tests), from the ui/ folder."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_stub  # noqa: E402

sys.exit(test_stub.main())
