"""Tests of the command aim.deploy.tools.judge_access: the arguments, the help, the rows on standard input, whether a key
is present, the two formats, the exit statuses, a Python without numpy and the README command. Standard library
unittest only; no network, no clock, no key. Identities and instants are read from the data files and from the README;
no test names a service, and the variable name of release 1 is read from its one constant."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

import seat_checks                              # noqa: E402
from aim.deploy import judge_access as ja       # noqa: E402
from aim.deploy import messages                 # noqa: E402
from aim.deploy import pool_wiring as PF        # noqa: E402
from aim.deploy import seat_data as sd          # noqa: E402
from aim.deploy import seat_pack_check as SPC   # noqa: E402
from aim.deploy import seat_scoring as ss       # noqa: E402
from aim.deploy.tools import judge_access as command  # noqa: E402

PACK_DIR = TREE / "packs" / "cal_2027_01_b9offset_only_r5"
PACK = PACK_DIR / "PACK.json"
ROUTES = PACK_DIR / "ROUTES_HOSTED.json"
LISTING = TREE / "packs" / "cal_2027_01_l8l12" / "LISTING_EXAMPLE.json"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
PICKER_COMMAND_START = "python3 -B -m aim.deploy.tools.seat_picker "
COMMAND_WORDS = ["python3", "-B", "-m", "aim.deploy.tools.judge_access"]
VARIABLES = ("AIM_FIRST_API_KEY", "AIM_SECOND_API_KEY", "AIM_EXAMPLE_API_KEY")
# a word that stands nowhere in the tree; built from parts so that this file does not hold it either
MARKER = "".join(("qz", "vw", "kx", "jq"))
NO_NUMPY = ("import sys\nsys.modules['numpy'] = None\nfrom aim.deploy.tools import judge_access\n"
            "sys.exit(judge_access.main(sys.argv[1:]))\n")
ARGS_HEAD = "judge_access refused (ACCESS-ARGS): "
ARGS_TAIL = ". Exit 64; nothing was read.\n"
ROWS_HEAD = "judge_access refused (ACCESS-ROWS): "
ROWS_TAIL = ". Exit 64; no judge was looked up.\n"
AS_OF_REFUSED = "judge_access refused (ACCESS-ARGS): --as-of must be an instant with a zone. Exit 64; nothing was read."
KEYS_ROW_REFUSED = ("judge_access refused (ACCESS-ARGS): --keys names a row number that no row of --rows has. Exit 64; "
                    "no judge was looked up.")
NUMPY_REFUSED = ("judge_access refused (ACCESS-PYTHON): this command needs a Python that has numpy. Exit 5; no judge "
                 "was looked up.")
JUDGE_LINE = re.compile(r"([0-9]+)\. (\S+): (.+)")


def _service_forms():
    """The variable name of release 1 and the name of the service it belongs to, read from the one constant."""
    name = ja.RELEASE_1_KEY_NAME
    return name, name.split("_")[0].lower() + ".ai"


def _help_lines():
    name, service = _service_forms()
    return [
        "Shows which judges of one level the keys you have would reach, from the lists you give. It makes no call, "
        "reads no key value and scores nothing.",
        "For live judge calls, the simplest setup is one key from " + service + ". Live calls are opt-in BYOK with "
        "a key in the environment or pasted in the local wizard. Default offline scoring remains $0. This command makes "
        "no live judge call.",
        "python3 -B -m aim.deploy.tools.judge_access --level 10 --as-of 2026-12-19T00:00:00Z --rows ROWS.json",
        "--rows names a JSON file with up to 6 rows, one for each key: a name, the name of the environment variable "
        "that holds the key, and a list of judges or a saved listing file. With no rows the command reports that no "
        "judge would be reached. It assumes nothing about what a key would reach.",
        'A rows file has this form, here with one row: {"schema": "aim.deploy.judge_access_rows.v1", "rows": '
        '[{"name": "first", "key_variable": "AIM_EXAMPLE_API_KEY", "judges": ["JUDGE"]}]}. JUDGE stands for the '
        "identity of a judge, as python3 -B -m aim.deploy.tools.score_order --list-level 10 prints it.",
        'In place of "judges" a row may have "listing", the path of a saved listing file of this form: {"data": '
        '[{"id": "MODEL_ID"}]}, where MODEL_ID is the identity of a judge without the date after "@", if it has one. '
        "A relative path is taken from the folder of the rows file, or from the working directory when the rows come "
        "from standard input.",
        "A variable name must be " + name + " or have the form AIM_<NAME>_API_KEY. The command is told only whether "
        "that variable is set, and it never reads the value.",
        "--as-of is required and needs a zone, for example a time that ends in Z. A judge whose not pickable from "
        "instant is at or before it is not counted. --keys env, the default, looks for each variable in the "
        "environment; --keys none counts no key as set; --keys 1,3 counts the keys of rows 1 and 3 as set.",
        "--format json, the default, prints one JSON document; --format text prints the same lines as plain text. The "
        "exit status is 0 for every reach result, also when no judge would be reached.",
    ]


def _picker_command():
    lines = [line for line in (TREE / "README.md").read_text(encoding="utf-8").splitlines()
             if line.startswith(PICKER_COMMAND_START)]
    assert len(lines) == 1, lines
    return shlex.split(lines[0])


def _readme_reach_command():
    found = re.findall(r"`(python3 -B -m aim\.deploy\.tools\.judge_access[^`]*)`",
                       (TREE / "README.md").read_text(encoding="utf-8"))
    assert len(found) == 1, found
    return shlex.split(found[0])


def _row(number, judges=None, listing=None, variable=None):
    row = {"name": "row %d" % number,
           "key_variable": variable if variable is not None else VARIABLES[(number - 1) % len(VARIABLES)]}
    if judges is not None:
        row["judges"] = list(judges)
    if listing is not None:
        row["listing"] = listing
    return row


def _rows_text(*rows):
    return json.dumps({"schema": ja.ROWS_SCHEMA, "rows": list(rows)})


def _main(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = command.main([str(a) for a in args])
    return status, out.getvalue(), err.getvalue()


class JudgeAccessCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        words = _picker_command()
        cls.as_of = words[words.index("--run-end") + 1]

    def _members(self, level):
        return sorted((s for s in self.data.seats.values() if s.level == level), key=lambda s: s.rank_within_order)

    def _cli(self, args, cwd=TREE, env=None, stdin_text=None, script=None):
        start = [sys.executable, "-B", "-c", script] if script else [sys.executable, "-B", "-m",
                                                                      "aim.deploy.tools.judge_access"]
        out = subprocess.run(start + [str(a) for a in args], cwd=str(cwd), capture_output=True,
                             env=dict(ENV, PYTHONPATH=str(TREE), **(env or {})),
                             input=(stdin_text or "").encode("utf-8"))
        return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")

    def _cases(self, folder):
        """The arguments of the five cases, each with the variable names its rows use; rows files go into folder."""
        l10 = [s.identity for s in self._members(10)]
        level, seat = next((level, self._members(level)[0]) for level in sd.LEVELS
                           if self._members(level)[0].not_pickable_after_utc is not None)
        second = self._members(level)[1].identity
        files = {
            "one_row.json": [_row(1)],
            "past.json": [_row(1, [seat.identity, second])],
            "key_not_set.json": [_row(1, l10[:1]), _row(2, l10[1:2])],
            "two_rows.json": [_row(1, l10[:1]), _row(2, l10[:1])],
        }
        for name, rows in files.items():
            (Path(folder) / name).write_text(_rows_text(*rows), encoding="utf-8")
        return [
            ["--level", "10", "--as-of", self.as_of],
            ["--level", "10", "--as-of", self.as_of, "--rows", str(Path(folder) / "one_row.json")],
            ["--level", str(level), "--as-of", seat.not_pickable_after_utc, "--rows", str(Path(folder) / "past.json")],
            ["--level", "10", "--as-of", self.as_of, "--rows", str(Path(folder) / "key_not_set.json")],
            ["--level", "10", "--as-of", self.as_of, "--rows", str(Path(folder) / "two_rows.json")],
        ]

    def _refused_args(self, args, script=None):
        status, out, err = self._cli(args, script=script)
        self.assertEqual((status, out), (64, ""), args)
        self.assertTrue(err.startswith(ARGS_HEAD) and err.endswith(ARGS_TAIL), err)
        self.assertEqual(err.count("\n"), 1)
        return err

    def test_as_of_is_required_and_needs_a_zone(self):
        no_zone = self.as_of[:-1]
        self.assertTrue(PF.instant_problem(no_zone))
        for args in (["--level", 10], ["--level", 10, "--as-of", no_zone], ["--level", 10, "--as-of", MARKER]):
            status, out, err = _main(args)
            self.assertEqual((status, out, err), (64, "", AS_OF_REFUSED + "\n"))
        marked = [
            ["--level", 10, "--as-of", MARKER],
            ["--level", MARKER, "--as-of", self.as_of],
            ["--level", 10, "--as-of", self.as_of, "--keys", MARKER],
            ["--level", 10, "--as-of", self.as_of, MARKER],
            ["--level", 10, "--as-of", self.as_of, "--" + MARKER, "1"],
            [MARKER],
            ["--level", 10, "--as-of", self.as_of, "--format", MARKER],
            ["--level", 10, "--level", MARKER, "--as-of", self.as_of],
        ]
        for args in marked:
            err = self._refused_args(args)
            self.assertNotIn(MARKER, err)
            status, out, err = _main(args)
            self.assertEqual((status, out), (64, ""))
            self.assertNotIn(MARKER, err)

    def test_help_prints_the_help_lines_and_exits_0(self):
        status, out, err = _main(["--help"])
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out.splitlines(), _help_lines())
        self.assertEqual(out, "\n".join(_help_lines()) + "\n")
        self.assertEqual(len(out.splitlines()), 9)
        for args in (["--help", "--level", 10], ["--level", 10, "--help"], ["--help", "--help"],
                     ["--help", "--as-of", self.as_of, "--level", 10]):
            status, out, err = _main(args)
            self.assertEqual((status, out), (64, ""), args)
            self.assertTrue(err.startswith(ARGS_HEAD) and err.endswith(ARGS_TAIL), err)

    def test_help_gives_the_form_of_a_rows_file_and_of_a_saved_listing(self):
        lines = _help_lines()
        rows_line, listing_line = lines[4], lines[5]
        rows_json = rows_line[rows_line.index("{"):rows_line.index("}]}") + 3]
        identity = self._members(10)[0].identity
        rows = ja.parse_rows(rows_json.replace('"JUDGE"', json.dumps(identity)), folder=TREE)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].judges, (identity,))
        self.assertTrue(ja.is_key_name(rows[0].key_variable))
        self.assertIn(rows[0].key_variable, VARIABLES)
        listing_json = listing_line[listing_line.index("{"):listing_line.index("}]}") + 3]
        with tempfile.TemporaryDirectory() as tmp:
            routes = PF.load_routes(ROUTES)
            model = routes[identity]["model_id"]
            path = Path(tmp) / "listing.json"
            path.write_text(listing_json.replace("MODEL_ID", model), encoding="utf-8")
            listed = PF.listing_from_file(path)
            self.assertIsNone(listed(model))
            self.assertIsNotNone(listed(model + "-x"))
        _name, service = _service_forms()
        for line in (rows_line, listing_line):
            for known in set(self.data.table_identities) | {i.split("@")[0] for i in self.data.table_identities}:
                self.assertNotIn(known, line)
            self.assertNotIn(service.split(".")[0], line.lower())

    def test_relative_listing_path_with_rows_on_standard_input(self):
        model = PF.load_routes(ROUTES)[self._members(10)[0].identity]["model_id"]
        rows_text = _rows_text(_row(1, listing="made_up_listing.json"))
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as other:
            listing = Path(work) / "made_up_listing.json"
            listing.write_text(json.dumps({"data": [{"id": model}]}), encoding="utf-8")
            status, out, err = self._cli(["--level", 10, "--as-of", self.as_of, "--rows", "-", "--keys", "1"],
                                         cwd=work, stdin_text=rows_text)
            self.assertEqual((status, err), (0, ""))
            doc = json.loads(out)
            self.assertEqual((doc["rows"][0]["list_form"], doc["rows"][0]["n_listed"]), ("listing", 1))
            self.assertEqual(doc["used_first"]["identity"], self._members(10)[0].identity)
            rows_file = Path(other) / "rows.json"
            rows_file.write_text(rows_text, encoding="utf-8")
            args = ["--level", 10, "--as-of", self.as_of, "--rows", rows_file, "--keys", "1"]
            status, out, err = self._cli(args, cwd=work)
            self.assertEqual((status, out), (64, ""))
            self.assertEqual(err, ROWS_HEAD + "the listing of row 1 could not be read" + ROWS_TAIL)
            shutil.copyfile(listing, Path(other) / listing.name)
            status, out, err = self._cli(args, cwd=work)
            self.assertEqual((status, err), (0, ""))
            self.assertEqual(json.loads(out)["rows"][0]["n_listed"], 1)

    def test_help_holds_the_simplest_setup_sentence_once(self):
        name, service = _service_forms()
        word = service.split(".")[0]
        self.assertEqual([line for line in command.HELP_LINES if service in line], [_help_lines()[1]])
        self.assertEqual(command.HELP_LINES.count(_help_lines()[1]), 1)
        self.assertEqual([line for line in command.HELP_LINES if name in line], [_help_lines()[6]])
        core = (TREE / "aim" / "deploy" / "judge_access.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual([line for line in core if word in line.lower()],
                         ["RELEASE_1_KEY_NAME = " + json.dumps(name)])
        tool = (TREE / "aim" / "deploy" / "tools" / "judge_access.py").read_text(encoding="utf-8").splitlines()
        hits = [line for line in tool if word in line.lower()]
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0].strip(), json.dumps(_help_lines()[1]) + ",")
        for rel in ("tests/test_judge_access.py", "tests/test_judge_access_cli.py"):
            self.assertNotIn(word, (TREE / rel).read_text(encoding="utf-8").lower(), rel)

    def test_keys_env_is_a_membership_test_only(self):
        identity = self._members(10)[0].identity
        rows_text = _rows_text(_row(1, [identity], variable=VARIABLES[2]))
        args = ["--level", 10, "--as-of", self.as_of, "--rows", "-"]
        for value in (MARKER, ""):
            for fmt in ("json", "text"):
                status, out, err = self._cli(args + ["--format", fmt], env={VARIABLES[2]: value},
                                             stdin_text=rows_text)
                self.assertEqual((status, err), (0, ""))
                if value:
                    self.assertNotIn(MARKER, out)
                if fmt == "json":
                    doc = json.loads(out)
                    self.assertEqual(doc["rows"][0]["key_set"], True)
                    self.assertEqual(doc["used_first"]["identity"], identity)
        status, out, err = self._cli(args, stdin_text=rows_text)
        self.assertEqual(json.loads(out)["rows"][0]["key_set"], False)
        # the process environment is not patched (patching copies it, which reads every value): the command's own
        # name for it is given a made-up mapping instead
        with mock.patch.object(command, "os", SimpleNamespace(environ={VARIABLES[2]: MARKER})):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "rows.json"
                path.write_text(rows_text, encoding="utf-8")
                status, out, err = _main(["--level", 10, "--as-of", self.as_of, "--rows", path])
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(json.loads(out)["rows"][0]["key_set"])
        self.assertNotIn(MARKER, out)

    def test_keys_by_row_number(self):
        l10 = [s.identity for s in self._members(10)]
        rows_text = _rows_text(_row(1, l10[:1]), _row(2, l10[1:2]), _row(3, l10[2:3]))
        args = ["--level", 10, "--as-of", self.as_of, "--rows", "-"]
        env = {variable: MARKER for variable in VARIABLES}
        for keys, want in (("1,3", [True, False, True]), ("none", [False, False, False]), ("2", [False, True, False]),
                           ("3,1", [True, False, True]), ("env", [True, True, True])):
            status, out, err = self._cli(args + ["--keys", keys], env=env, stdin_text=rows_text)
            self.assertEqual((status, err), (0, ""), keys)
            self.assertEqual([r["key_set"] for r in json.loads(out)["rows"]], want, keys)
        for keys in ("4", "1,4", "0"):
            status, out, err = self._cli(args + ["--keys", keys], stdin_text=rows_text)
            self.assertEqual((status, out), (64, ""))
            self.assertEqual(err, KEYS_ROW_REFUSED + "\n")
        status, out, err = self._cli(["--level", 10, "--as-of", self.as_of, "--keys", "1"])
        self.assertEqual((status, out, err), (64, "", KEYS_ROW_REFUSED + "\n"))
        for keys in ("1,,2", "one", "1;2", " 1"):
            err = self._refused_args(args + ["--keys", keys])
            self.assertEqual(err, ARGS_HEAD + "--keys must be env, none or row numbers joined by commas" + ARGS_TAIL)

    def test_reach_command_without_numpy_exits_5_and_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in self._cases(tmp) + [["--level", 10, "--as-of", self.as_of[:-1]]]:
                status, out, err = self._cli(args, script=NO_NUMPY)
                self.assertNotIn("Traceback", err)
                self.assertEqual((status, out, err), (5, "", NUMPY_REFUSED + "\n"), args)
        status, out, err = self._cli(["--help"], script=NO_NUMPY)
        self.assertEqual((status, out, err), (0, "\n".join(_help_lines()) + "\n", ""))
        self._refused_args(["--level", 10, "--as-of", self.as_of, "--" + MARKER], script=NO_NUMPY)
        self._refused_args(["--level", 10], script=NO_NUMPY)
        # an import error that is not about numpy is a fault of the tree: it is not given as this refusal
        other = NO_NUMPY.replace("sys.modules['numpy']", "sys.modules['aim.deploy.pool_wiring']")
        status, out, err = self._cli(["--level", 10, "--as-of", self.as_of], script=other)
        self.assertEqual((status, out), (70, ""))
        self.assertRegex(err, r"\A[A-Za-z]+Error\n\Z")

    def test_readme_reach_command_runs(self):
        words = _readme_reach_command()
        self.assertEqual(words[:4], COMMAND_WORDS)
        out = subprocess.run([sys.executable] + words[1:], cwd=str(TREE), capture_output=True, env=ENV)
        self.assertEqual((out.returncode, out.stderr), (0, b""))
        self.assertEqual(out.stdout.decode("utf-8"), "\n".join(_help_lines()) + "\n")
        help_command = _help_lines()[2].split()
        self.assertEqual(help_command[:4], COMMAND_WORDS)
        self.assertEqual(help_command[help_command.index("--as-of") + 1], self.as_of)

    def test_key_value_is_in_no_output(self):
        env = {variable: MARKER + variable for variable in VARIABLES}
        env[ja.RELEASE_1_KEY_NAME] = MARKER
        with tempfile.TemporaryDirectory() as tmp:
            for args in self._cases(tmp):
                for keys in ("env", "none", "1"):
                    for fmt in ("json", "text"):
                        status, out, err = self._cli(args + ["--keys", keys, "--format", fmt], env=env)
                        if keys == "1" and "--rows" not in args:
                            self.assertEqual(status, 64)
                        else:
                            self.assertEqual((status, err), (0, ""), args)
                        self.assertNotIn(MARKER, out)
                        self.assertNotIn(MARKER, err)

    def test_reach_stdout_is_one_json_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in self._cases(tmp):
                status, out, err = self._cli(args + ["--keys", "none"])
                self.assertEqual((status, err), (0, ""))
                doc = json.loads(out)
                self.assertEqual(out, ss.dumps_document(doc))
                self.assertTrue(seat_checks.is_canonical_json(out))
                self.assertEqual(doc["schema"], ja.REACH_SCHEMA)
                self.assertEqual(_main(args + ["--keys", "none"])[1], out)

    def test_reach_text_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in self._cases(tmp):
                args = args + ["--keys", "1" if "--rows" in args else "none"]
                status, out, err = _main(args)
                self.assertEqual((status, err), (0, ""), args)
                doc = json.loads(out)
                status, text, err = _main(args + ["--format", "text"])
                self.assertEqual((status, err), (0, ""))
                want = [(messages.WARNING_PREFIX if e["warning"] else "") + e["text"]
                        for e in doc["lines"] + doc["rows"]]
                want += ["%d. %s: %s" % (j["rank_within_order"], j["identity"], j["text"]) for j in doc["judges"]]
                want.append(doc["mcpk_note"])
                self.assertEqual(text, "\n".join(want) + "\n")
                lines = text.splitlines()
                n = len(doc["lines"]) + len(doc["rows"])
                for line, judge in zip(lines[n:-1], doc["judges"]):
                    match = JUDGE_LINE.fullmatch(line)
                    self.assertIsNotNone(match, line)
                    self.assertEqual(match.groups(), (str(judge["rank_within_order"]), judge["identity"],
                                                      judge["text"]))
                    self.assertFalse(line.startswith(messages.WARNING_PREFIX))
                for line, entry in zip(lines[:n], doc["lines"] + doc["rows"]):
                    self.assertEqual(line.startswith(messages.WARNING_PREFIX), entry["warning"])

    def test_reach_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in self._cases(tmp):
                self.assertEqual(self._cli(args)[0], 0, args)
            # the first and the last instant of the datetime range, one hour from UTC, are instants too: exit 0
            hour = timedelta(hours=1)
            for when in (datetime.min.replace(tzinfo=timezone(hour)),
                         datetime.max.replace(microsecond=0, tzinfo=timezone(-hour))):
                args = ["--level", 10, "--as-of", when.isoformat(), "--keys", "none"]
                status, out, err = _main(args)
                self.assertEqual((status, err), (0, ""), args)
                self.assertEqual(json.loads(out)["schema"], ja.REACH_SCHEMA)
                self.assertEqual(self._cli(args), (0, out, ""))
            # a table instant in its own zone, less a fraction of a second: as_of_utc keeps the fraction
            seat = next(s for s in self.data.seats.values()
                        if s.not_pickable_after is not None and not s.not_pickable_after.endswith("Z"))
            fraction = timedelta(microseconds=250000)
            when = datetime.fromisoformat(seat.not_pickable_after) - fraction
            self.assertNotEqual(when.utcoffset(), timedelta(0))
            args = ["--level", seat.level, "--as-of", when.isoformat(timespec="milliseconds"), "--keys", "none"]
            status, out, err = _main(args)
            self.assertEqual((status, err), (0, ""), args)
            utc = datetime.fromisoformat(seat.not_pickable_after_utc.replace("Z", "+00:00")) - fraction
            self.assertEqual(json.loads(out)["as_of_utc"], utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
            self.assertEqual(self._cli(args), (0, out, ""))
            pack = json.loads(PACK.read_text(encoding="utf-8"))
            pack["judges"][0]["levels"][next(iter(pack["judges"][0]["levels"]))]["mcpk_se"] += 1e-9
            changed = Path(tmp) / "pack.json"
            changed.write_text(json.dumps(pack, indent=1) + "\n", encoding="utf-8")
            status, out, err = self._cli(["--level", 10, "--as-of", self.as_of, "--pack", changed, "--routes", ROUTES])
            self.assertEqual((status, err), (3, ""))
            self.assertIn("pause", json.loads(out))
            root = Path(tmp) / "tree"
            shutil.copytree(TREE / "aim", root / "aim", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(TREE / "data", root / "data")
            shutil.copytree(TREE / "ui" / "severity_table", root / "ui" / "severity_table")
            shutil.copytree(TREE / "packs", root / "packs")
            table = root / sd.TABLE_FILE
            table.write_bytes(table.read_bytes() + b"\n")
            out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.judge_access", "--level", "10",
                                  "--as-of", self.as_of], cwd=str(root), capture_output=True, text=True, env=ENV)
            self.assertEqual((out.returncode, out.stderr), (4, ""))
            doc = json.loads(out.stdout)
            self.assertEqual((doc["refusal"]["code"], doc["refusal"]["file"]), ("SEAT_DATA_PIN_MISMATCH",
                                                                                sd.TABLE_FILE))
            bad_rows = Path(tmp) / "bad_rows.json"
            bad_rows.write_text("[]", encoding="utf-8")
            status, out, err = self._cli(["--level", 10, "--as-of", self.as_of, "--rows", bad_rows])
            self.assertEqual((status, out, err), (64, "", ROWS_HEAD + "the rows file is not a JSON object" + ROWS_TAIL))
        self._refused_args(["--level", 13, "--as-of", self.as_of])
        with mock.patch.object(ja, "reach", side_effect=RuntimeError(MARKER)):
            status, out, err = _main(["--level", 10, "--as-of", self.as_of])
        self.assertEqual((status, out, err), (70, "", "RuntimeError\n"))

    def test_changed_pack_is_a_pause_not_a_reach_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = json.loads(PACK.read_text(encoding="utf-8"))
            pack["judges"][0]["levels"][next(iter(pack["judges"][0]["levels"]))]["mcpk_se"] += 1e-9
            changed = Path(tmp) / "pack.json"
            changed.write_text(json.dumps(pack, indent=1) + "\n", encoding="utf-8")
            pack = json.loads(PACK.read_text(encoding="utf-8"))
            pool = pack["judge_pool"]["10"]
            pool[0], pool[1] = pool[1], pool[0]
            reordered = Path(tmp) / "reordered.json"
            reordered.write_text(json.dumps(pack, indent=1) + "\n", encoding="utf-8")
            not_json = Path(tmp) / "not.json"
            not_json.write_text("{", encoding="utf-8")
            for path, pause in ((changed, SPC.SEAT_PACK_INVALID), (reordered, SPC.POOL_RANKING_MISMATCH),
                                (not_json, SPC.SEAT_PACK_INVALID)):
                status, out, err = self._cli(["--level", 10, "--as-of", self.as_of, "--rows", "-", "--pack", path,
                                              "--routes", ROUTES], stdin_text=_rows_text(_row(1)))
                self.assertEqual((status, err), (3, ""))
                doc = json.loads(out)
                self.assertEqual(doc["pause"], pause)
                self.assertFalse(set(doc) & {"judges", "rows", "used_first", "lines", "n_reached"})
                self.assertNotEqual(doc["schema"], ja.REACH_SCHEMA)
                picker = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.seat_picker", "--pack", str(path),
                                         "--routes", str(ROUTES), "--listing", str(LISTING), "--level", "10",
                                         "--run-end", self.as_of], cwd=str(TREE), capture_output=True, text=True,
                                        env=ENV)
                self.assertEqual((picker.returncode, picker.stderr), (3, ""))
                self.assertEqual(out, picker.stdout)

    def test_reach_command_runs_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in self._cases(tmp):
                status, out, err = self._cli(args + ["--keys", "none"], cwd=tmp)
                self.assertEqual((status, err), (0, ""))
                self.assertEqual(out, _main(args + ["--keys", "none"])[1])
            out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.judge_access", "--level", "10",
                                  "--as-of", self.as_of], cwd=tmp, capture_output=True, text=True,
                                 env=dict(ENV, PYTHONPATH=str(TREE)))
            self.assertEqual((out.returncode, out.stderr), (0, ""))
            self.assertEqual(json.loads(out.stdout)["level"], 10)

    def test_unknown_flag_is_refused_by_the_reach_command(self):
        unknown = ARGS_HEAD + "an unknown argument was given (see --help)" + ARGS_TAIL
        for flag, value in (("--run-end", self.as_of), ("--listing", str(LISTING)), ("--seats", "1"),
                            ("--drop", "x"), ("--key", "x"), ("--level=10", None), ("-h", None)):
            args = ["--level", 10, "--as-of", self.as_of, flag] + ([value] if value is not None else [])
            status, out, err = _main(args)
            self.assertEqual((status, out, err), (64, "", unknown), flag)
            self.assertEqual(self._cli(args), (64, "", unknown))
        # each fixed text of the first step, in process and on a Python without numpy; a flag in the place of a value
        # is no value
        start = ["--level", 10, "--as-of", self.as_of]
        for args, msg in ((start + ["--rows"], "--rows needs exactly one value"),
                          (start + ["--rows", ""], "--rows needs exactly one value"),
                          (start + ["--rows", "--format"], "--rows needs exactly one value"),
                          (start + ["--rows", "--format", "text"], "--rows needs exactly one value"),
                          (["--level", "--as-of", self.as_of], "--level needs exactly one value"),
                          (["--level", 10, "--as-of", "--keys", "none"], "--as-of needs exactly one value"),
                          (start + ["--level", 11], "--level given twice"),
                          (["--as-of", self.as_of], "missing ['--level']"),
                          (start + ["--pack", PACK], "give all of ['--pack', '--routes']"),
                          (start + ["--routes", ROUTES], "give all of ['--pack', '--routes']"),
                          (["--help", "--level", 10], "--help takes no other argument")):
            want = (64, "", ARGS_HEAD + msg + ARGS_TAIL)
            self.assertEqual(_main(args), want, args)
            self.assertEqual(self._cli(args, script=NO_NUMPY), want, args)

    def test_new_reach_files_have_no_barred_word(self):
        for rel in ("aim/deploy/judge_access.py", "aim/deploy/tools/judge_access.py", "tests/test_judge_access.py",
                    "tests/test_judge_access_cli.py"):
            self.assertEqual(seat_checks.barred_word_hits((TREE / rel).read_text(encoding="utf-8")), [], rel)


if __name__ == "__main__":
    unittest.main()
