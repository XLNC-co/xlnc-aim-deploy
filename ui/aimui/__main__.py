# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Start the stub: python3 -B -m aimui [--port N] [--mock-delay SECONDS] [--live]
There is no host option. The server binds 127.0.0.1 only."""
import argparse
import errno
import sys

from .adapter import MockProvider, VeniceProvider
from .keystore import looks_like_key
from .server import App, make_server

DEFAULT_PORT = 8765
LAST_PORT = 8785
DESCRIPTION = "XLNC AIM Deploy local app (early preview)"
START_LINE = "XLNC AIM Deploy local app. Open http://127.0.0.1:%d/ (nothing is sent anywhere)"
PORT_MOVED = "Port %d is in use, so this app started on port %d. Open the address shown on the next line."
PORT_TAKEN = "Port %d is in use. Start the app again with another port, for example --port %d."


def port_number(text):
    value = int(text)
    if not 0 <= value <= 65535:
        raise ValueError(text)
    return value


def build_parser():
    p = argparse.ArgumentParser(prog="aimui", description=DESCRIPTION)
    p.add_argument("--port", type=port_number, default=None)
    p.add_argument("--mock-delay", type=float, default=0.25, help="seconds per mock read, so the poll is visible")
    p.add_argument("--live", action="store_true", help="opt-in live BYOK judge calls")
    p.add_argument("--mock", action="store_true", help="explicit mock demo mode")
    return p


def _bind(port, app):
    try:
        return make_server(port=port, app=app)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            return None
        raise


def main(argv=None):
    args = build_parser().parse_args(argv)
    import os
    key_present = looks_like_key(os.environ.get("VENICE_API_KEY"))
    use_live = (args.live or key_present) and not args.mock
    if use_live:
        app = App(provider=VeniceProvider())
    else:
        app = App(provider=MockProvider(delay=args.mock_delay))
    if args.port is not None:
        server = _bind(args.port, app)
        if server is None:
            other = args.port + 1 if args.port < 65535 else args.port - 1
            sys.stderr.write(PORT_TAKEN % (args.port, other) + "\n")
            return 1
    else:
        server = None
        for port in range(DEFAULT_PORT, LAST_PORT + 1):
            server = _bind(port, app)
            if server is not None:
                break
        if server is None:
            sys.stderr.write(PORT_TAKEN % (DEFAULT_PORT, LAST_PORT + 1) + "\n")
            return 1
        if server.server_address[1] != DEFAULT_PORT:
            sys.stdout.write(PORT_MOVED % (DEFAULT_PORT, server.server_address[1]) + "\n")
    sys.stdout.write(START_LINE % server.server_address[1] + "\n")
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
