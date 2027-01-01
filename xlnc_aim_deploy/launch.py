"""Put the nested install tree on sys.path, then run the unchanged CLI entry points.

The tree lives in ``aim_deploy_tree/`` beside this package so that
``aim/deploy/seat_data.py`` can keep ``repo_root() = Path(__file__).parents[2]``.
"""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

TREE = Path(__file__).resolve().parent.parent / "aim_deploy_tree"


def prepare() -> Path:
    # A source checkout runs the same files directly; an installed wheel nests them.
    root = TREE if TREE.is_dir() else Path(__file__).resolve().parent.parent
    tree = str(root)
    if tree not in sys.path:
        sys.path.insert(0, tree)
    return root


def score_order_main() -> int:
    prepare()
    from aim.deploy.tools.score_order import main
    return main()


def mcp_main() -> int:
    prepare()
    from aim.deploy.mcp import main
    return main()

HELP = """usage: aim-deploy [--help] [--version]
       aim-deploy COMMAND [ARGS...]

XLNC AIM Deploy runs on this computer.

Commands:
  demo                         Score the bundled example ratings offline. No key is needed.
  score [ARGS...]              Score your own ratings: aim-deploy score --order PATH [--format json|text]
  ui [--mock] [--port N]       Start the local app on 127.0.0.1. --mock starts the offline demo mode.
  example [--level 8-12]       Write a bundled example order (JSON) to standard output. Default level: 10.
  mcp [ARGS...]                Start the Model Context Protocol server over standard input and output.
  harbor COMMAND [ARGS...]     Run the Harbor integration.
  harbor-ui [ARGS...]          Start the separate Harbor app.

Options:
  -h, --help                   Show this help.
  -V, --version                Show the version.

Run aim-deploy score --help or aim-deploy ui --help for the options of that command.
"""


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        sys.stdout.write(HELP)
        return 0
    command, rest = args[0], args[1:]
    if command in ("-V", "--version"):
        prepare()
        from aim.deploy._build import VERSION
        print("aim-deploy " + VERSION)
        return 0

    sys.dont_write_bytecode = True
    if command == "demo":
        if rest in (["-h"], ["--help"]):
            print("usage: aim-deploy demo\n\nScore the bundled level 10 example ratings offline. No key is needed.")
            return 0
        if rest:
            sys.stderr.write("aim-deploy demo takes no arguments.\n")
            return 64
        tree = prepare()
        from aim.deploy.tools.score_order import main as score
        return score(["--order", str(tree / "data" / "seat_orders" / "order_l10.json"), "--format", "text"])
    if command == "score":
        prepare()
        from aim.deploy.tools.score_order import main as score
        return score(rest)
    if command == "example":
        if rest in (["-h"], ["--help"]):
            print("usage: aim-deploy example [--level 8|9|10|11|12]")
            return 0
        level = "10"
        if len(rest) == 2 and rest[0] == "--level":
            level = rest[1]
        elif rest:
            level = ""
        if level not in ("8", "9", "10", "11", "12"):
            sys.stderr.write("usage: aim-deploy example [--level 8|9|10|11|12]\n")
            return 64
        tree = prepare()
        raw = (tree / "data" / "seat_orders" / ("order_l" + level + ".json")).read_bytes()
        sys.stdout.flush()
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()
        return 0
    if command == "ui":
        tree = prepare()
        ui = str(tree / "ui")
        if ui not in sys.path:
            sys.path.insert(0, ui)
        if not os.environ.get("AIM_UI_SCORER_PYTHON"):
            os.environ["AIM_UI_SCORER_PYTHON"] = sys.executable
        from aimui.__main__ import main as ui_main
        old = sys.argv
        try:
            sys.argv = ["aim-deploy ui"] + rest
            return ui_main() or 0
        finally:
            sys.argv = old
    if command == "mcp":
        return _with_args("aim-deploy mcp", rest, mcp_main)
    if command in ("harbor", "harbor-ui"):
        tree = prepare()

        def harbor():
            module = runpy.run_path(str(tree / "bin" / "aim-deploy"), run_name="aim_deploy_harbor_cli")
            return module["main"]()

        forwarded = (["ui"] if command == "harbor-ui" else ["harbor"]) + rest
        return _with_args("aim-deploy", forwarded, harbor)

    sys.stderr.write("aim-deploy: unknown command %r\n\n" % command + HELP)
    return 64


def _with_args(prog, rest, func):
    old = sys.argv
    try:
        sys.argv = [prog] + list(rest)
        return func() or 0
    finally:
        sys.argv = old


if __name__ == "__main__":
    sys.exit(main())
