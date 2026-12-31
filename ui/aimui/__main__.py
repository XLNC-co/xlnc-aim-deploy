# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Start the stub: python3 -B -m aimui [--port N] [--mock-delay SECONDS] [--live] [--mock]
There is no host option. The server binds 127.0.0.1 only.
Live mode is the default. Pass --mock for offline demo mode, which stays mock until the app stops. --live is accepted and keeps live mode."""
import argparse
import errno
import sys

from .adapter import MockProvider, RoutingProvider
from .server import App, make_server, new_session_token

DEFAULT_PORT = 8765
LAST_PORT = 8785
DESCRIPTION = "XLNC AIM Deploy local app (early preview)"
# The session token goes only after the # of this address. A browser never sends that part to a server.
START_LINE_MOCK = "XLNC AIM Deploy local app. Open http://127.0.0.1:%d/#token=%s Demo mode: nothing leaves this computer."
START_LINE_LIVE = ("XLNC AIM Deploy local app. Open http://127.0.0.1:%d/#token=%s Live mode: when you start a run, "
                   "the text you enter is sent to the judge provider you choose, using your key.")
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
    p.add_argument("--live", action="store_true", help="explicit live BYOK judge calls (the default)")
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
    use_live = not args.mock
    if use_live:
        app = App(mock_delay=args.mock_delay)
        app.provider = RoutingProvider(keystore=app.keys)
        app.live_mode = True
        app.jobs.set_provider(app.provider)
    else:
        app = App(provider=MockProvider(delay=args.mock_delay), mock_delay=args.mock_delay, mock_locked=True)
    app.session_token = new_session_token()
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
    sys.stdout.write((START_LINE_LIVE if use_live else START_LINE_MOCK) % (server.server_address[1], app.session_token)
                     + "\n")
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
