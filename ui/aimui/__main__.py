# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Start the stub: python3 -B -m aimui [--port N] [--mock-delay SECONDS] [--live]
There is no host option. The server binds 127.0.0.1 only."""
import argparse
import sys

from .adapter import MockProvider
from .server import App, make_server


def build_parser():
    p = argparse.ArgumentParser(prog="aimui", description="XLNC AIM Deploy local app (STUB, mock judges)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--mock-delay", type=float, default=0.25, help="seconds per mock read, so the poll is visible")
    p.add_argument("--live", action="store_true", help="real provider calls: NOT BUILT in this stub")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.live:
        sys.stderr.write("Live provider calls are not built in this stub. Nothing was started.\n")
        return 2
    app = App(provider=MockProvider(delay=args.mock_delay))
    server = make_server(port=args.port, app=app)
    sys.stdout.write("XLNC AIM Deploy stub. Open http://127.0.0.1:%d/ (mock judges; nothing is sent anywhere)\n" % server.server_address[1])
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.keys.forget()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
