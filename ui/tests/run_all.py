# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Entry point. Run it with the command in ui/README.md (Tests), from the ui/ folder."""
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_access  # noqa: E402
import test_live_rulings  # noqa: E402
import test_live_wizard  # noqa: E402
import test_packs_api  # noqa: E402
import test_panel_trace  # noqa: E402
import test_seats  # noqa: E402
import test_stub  # noqa: E402
import test_wizard_text  # noqa: E402
import test_ui_prep  # noqa: E402
import test_live_failover  # noqa: E402
import test_run_journal_ui  # noqa: E402
import test_redaction_forms  # noqa: E402
import test_se_floor_runner  # noqa: E402
import test_stage_boundary_stop
import test_passive_v3_ui
import test_domain_dif_ui
import test_performer_measure_ui
import test_judge_disable  # noqa: E402
import test_evidence_block  # noqa: E402
import test_multi_item_order_export  # noqa: E402
import test_help_diagnostics  # noqa: E402
import test_stop_wording  # noqa: E402
import test_mock_label  # noqa: E402
import test_spend_limits  # noqa: E402
import test_active_live_routes  # noqa: E402
import test_compare_partial  # noqa: E402
import test_status_messages  # noqa: E402
import test_session_token  # noqa: E402
import test_age_notice_style  # noqa: E402
import test_keyboard_dialogs  # noqa: E402
import test_run_record_ui  # noqa: E402
import test_telemetry_ui  # noqa: E402
import test_text_precheck_ui  # noqa: E402

TEST_MODULES = (test_stub, test_wizard_text, test_seats, test_access, test_live_wizard, test_panel_trace, test_packs_api, test_live_rulings, test_ui_prep, test_live_failover, test_redaction_forms, test_run_journal_ui, test_se_floor_runner, test_stage_boundary_stop, test_passive_v3_ui, test_domain_dif_ui, test_performer_measure_ui, test_judge_disable, test_evidence_block, test_multi_item_order_export, test_help_diagnostics, test_stop_wording, test_mock_label, test_spend_limits, test_session_token, test_compare_partial, test_status_messages, test_active_live_routes, test_age_notice_style, test_keyboard_dialogs, test_text_precheck_ui, test_run_record_ui, test_telemetry_ui)


def main():
    test_stub.bring_up_loopback()
    made = [p for p in (test_stub.TESTTMP.parent, test_stub.TESTTMP) if not p.exists()]
    suite = unittest.TestSuite()
    for module in TEST_MODULES:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
    res = test_stub.Result()
    try:
        suite.run(res)
    finally:
        for p in reversed(made):
            shutil.rmtree(str(p), ignore_errors=True)
    bad = len(res.failures) + len(res.errors)
    print("TOTAL %d PASS %d FAIL %d" % (res.testsRun, res.testsRun - bad, bad))
    return 0 if bad == 0 else 1


sys.exit(main())
