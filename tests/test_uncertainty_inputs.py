# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for Research #26/#27 uncertainty component storage, per-component nu, and rc-frozen linking display."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import uncertainty as UNC  # noqa: E402


class UncertaintyInputsTests(unittest.TestCase):
    def test_stored_u_drift_interim_and_dofs(self):
        comps = UNC.load_u_c_components()
        self.assertEqual(comps["schema"], "xlnc.aim.u_c_components.v1")
        drift = comps["u_drift_interim"]
        self.assertAlmostEqual(drift["value_logit"], 0.0178, places=6)
        self.assertEqual(drift["type"], "B")
        self.assertEqual(drift["nu"], 2)
        self.assertEqual(drift["label"], UNC.INTERIM_U_DRIFT_LABEL)
        self.assertIsNone(comps["nu_eff_when_u_c_null"])
        self.assertIsNone(comps["components"]["u_step_obs"]["nu"])
        self.assertIsNone(comps["components"]["u_model"]["nu"])
        self.assertIsNone(comps["components"]["u_link"]["nu"])
        self.assertEqual(comps["components"]["u_drift"]["nu"], 2)

    def test_missing_nu_never_defaults_to_30_and_nu_eff_is_null(self):
        res = UNC.compute_u_c(
            se_reported=0.30,
            u_step_obs=0.10,
            u_link_net=0.05,
            u_drift=UNC.INTERIM_U_DRIFT_LOGIT,
            u_model=0.02,
            df_reported=60,
            df_step_obs=None,  # missing nu must NOT default to 30
            df_link=60,
            df_drift=UNC.INTERIM_U_DRIFT_NU,
            df_model=8,
        )
        self.assertFalse(res.all_measured)
        self.assertIsNone(res.u_c)
        self.assertIsNone(res.nu_eff)
        self.assertIsNone(res.k)
        self.assertIsNone(res.interval_95)
        self.assertEqual(res.component_dofs["u_drift"], 2)
        self.assertIsNone(res.component_dofs["u_step_obs"])

    def test_u_c_stays_null_with_only_interim_u_drift_present(self):
        res = UNC.compute_u_c(
            se_reported=0.40,
            u_step_obs=None,
            u_link_net=None,
            u_drift=UNC.INTERIM_U_DRIFT_LOGIT,
            u_model=None,
            df_drift=UNC.INTERIM_U_DRIFT_NU,
        )
        self.assertFalse(res.all_measured)
        self.assertIsNone(res.u_c)
        self.assertIsNone(res.nu_eff)
        self.assertIsNone(res.k)
        self.assertIsNone(res.interval_95)

    def test_rc_frozen_l10_l11_display_disabled(self):
        for lvl in (8, 9, 10, 11, 12):
            for pack in ("rc-frozen-20261025-l8l12", "cal_2027_01_b9offset_only_r5"):
                info = UNC.lookup_linking_error(pack, lvl, ["deepseek-v4-1-flash-1017"])
                self.assertFalse(info["measured"], f"Expected display disabled for {pack} L{lvl}")
                self.assertIsNone(info["linking_error_logit"])


if __name__ == "__main__":
    unittest.main()
