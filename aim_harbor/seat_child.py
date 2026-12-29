"""Child process of the seat path: one order document in, one result document out. Runs in .venv (numpy).

Started by aim_harbor.seat_score.run_seat as
    .venv/bin/python -B -m aim_harbor.seat_child          (cwd and PYTHONPATH = the repo root)
It reads the order document as bytes on standard input, hands them to aim.deploy.seat_scoring.score_order_document,
writes dumps_document of the result to standard output and exits with exit_status_of of it. It reads nothing of the
order itself and adds nothing to the result.
"""
from __future__ import annotations

import sys

from aim.deploy import seat_data as sd
from aim.deploy import seat_scoring
from aim.deploy.pack_select import load_seat_data


def main() -> int:
    try:
        data = load_seat_data()
    except sd.SeatDataRefused as exc:
        document = seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
        sys.stdout.write(seat_scoring.dumps_document(document))
        sys.stdout.flush()
        return seat_scoring.exit_status_of(document)
    document = seat_scoring.score_order_document(sys.stdin.buffer.read(), data=data)
    sys.stdout.write(seat_scoring.dumps_document(document))
    sys.stdout.flush()
    return seat_scoring.exit_status_of(document)


if __name__ == "__main__":
    raise SystemExit(main())
