"""UI Mode 2 end to end: the real UI server, the wizard with fake
judges, then "Run with Harbor" on one answer-key task with Harbor's oracle agent, polled to a scored result. One real
Harbor job (Docker), $0, no key. The job folder lands in the work folder's jobs/ folder like every UI run.

Mode 1 (the open-source release scorer with fake judges) needs no Docker: its scored result
through the real UI server is tested in tests_harbor/test_track_b_release.py
(test_mode1_fake_judges_give_a_scored_result_through_the_ui_server).
"""
from __future__ import annotations

import json
import shutil
import threading
import time
import urllib.request

import pytest

from aim_harbor import paths
from aim_harbor.ui import server

pytestmark = [pytest.mark.docker,
              pytest.mark.skipif(not paths.harbor_bin().exists() or shutil.which("docker") is None,
                                 reason="Harbor venv or Docker missing")]


def _req(port, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=h)
    with urllib.request.urlopen(r, timeout=30) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_ui_mode2_oracle_run_reaches_a_scored_pass_at_1():
    srv = server.make_server(0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert _req(port, "POST", "/api/setup/provider", {"kind": "fake"})[1]["setup"]["ready"] is True
        code, js = _req(port, "POST", "/api/harbor/run", {"task": "answer-key-fixture/ak-arith", "agent": "oracle"})
        assert code == 202, js
        jid = js["job"]
        deadline = time.monotonic() + 1800
        while True:
            _, st = _req(port, "GET", f"/api/jobs/{jid}")
            if st["status"] == "done":
                break
            assert time.monotonic() < deadline, "the UI run did not finish in 30 minutes"
            time.sleep(2)
        s = st["summary"]
        assert s.get("schema") == "aim_harbor.summary.v1", s
        assert s["kind"] == "answer_key" and s["source"] == "live"
        assert s["pass_at_1"] == {"value": 1.0, "n_total": 1, "n_valid": 1, "n_errored": 0}
        assert s["trials"][0]["status"] == "scored" and s["trials"][0]["reward"] == 1
        h = st["html"]
        assert 'data-field="pass_at_1">100%' in h and "RECORDED EXAMPLE" not in h
        # pass@1 first, the Rasch measure beside it (answer-key results show the inverted-CAT block)
        assert h.index("Pass rate (pass@1)") < h.index("Rasch measure (AIM Deploy inverted CAT")
    finally:
        srv.shutdown()
        srv.server_close()
