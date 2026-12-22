"""Tests of docs/CERTAINTY.md and of the scripts in tools/certainty: the order of the sections, the counts of the
section "Limits" against the published table, the rules for each comparison, the tag lines, and that each shipped
script reproduces expected_numbers.json. Standard library unittest only; no network, no clock, no key."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
TOOLS = TREE / "tools" / "certainty"
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(TOOLS))

import seat_checks                            # noqa: E402
import common                                 # noqa: E402
import limits_counts                          # noqa: E402

ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
DOC = TREE / "docs" / "CERTAINTY.md"
README = TREE / "README.md"
TOOLS_README = TOOLS / "README.md"
EXPECTED = TOOLS / "expected_numbers.json"
NEW_FILES = ("docs/CERTAINTY.md", "tools/certainty/README.md", "tools/certainty/common.py",
             "tools/certainty/limits_counts.py", "tools/certainty/fixed_row_compare.py",
             "tools/certainty/rank_one_two.py", "tools/certainty/se_share.py",
             "tools/certainty/self_check_simulation.py", "tools/certainty/reference_model.R",
             "tools/certainty/expected_numbers.json", "tests/test_certainty_doc.py")
HEADINGS = (
    "# How certain the Cal-2027.01 results are",
    "## Limits",
    "## Seat versus fit",
    "## Seats kept from Oct 25 (FIXED_ROW)",
    "## Rank 1 versus rank 2",
    "## Where the standard error comes from",
    "## Simulation: the model checked against itself",
    "## Tags",
)
CD_C1 = ("Each comparison below uses only the rating patterns that both sides score. The number of patterns left "
         "out, and why, is given beside each table.")
CD_S1B = ("The numbers of this section were computed from files that are not in this repository. No script here "
          "reproduces them.")
CD_S5B = ("These ratings were made by the same model that scores them. This check can show a coding error. It cannot "
          "show that a severity, a step value or the scale is right for real texts. It is not validation.")
CD_S5C = ("Draws that the scorer refuses are left out of the bias and of the root mean square error; the share of such "
          "draws is given beside them.")
CD_S5D = ("The second stress run used step values that are not in this repository. No script here reproduces its "
          "numbers.")
SECOND_STRESS_START = "Second stress run:"
REFUSED_WORDS = "refused, SEAT_SE_MISSING, no location"
BOTH = "over the patterns both sides score"
LEFT_OUT_HEADS = ("left out: EXTREME_PATTERN", "left out: OUT_OF_GRID", "left out: refused seat")
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
COVERAGE_WORDS = frozenset((  # sha256 of the lower-case words of a coverage figure, as seat_checks holds its words
    "fd86717aca41c558c78c19ab2b50691179a57ba5200bc7e3317be70efd4043ad",
    "8975c9b4ea061e5476c799fb8d73c74d29cf079720ecc4b921f1dc47776f4d17",
    "c3a3091b9d32267d0b3175ee14f70a1e0b3d7292d0a0fa45020ced5fb764d620",
))
NUMBER = re.compile(r"(?<![\d.])[+-]?\d+(?:\.\d+)?(?![\d.])")
# sha256 of each line under each heading of HEADINGS, in order: every line that is not a table separator or a table
# body row. A line that is changed, added, removed or moved, in "Limits" or anywhere else, fails.
PLANNED_LINES = (
    (
        "0f9c08a028861251cd996c667805e15f2dc9fe92ca1b92f96a2c39d48a148377",
        "44bb7ddb555e0a63959fcf9cabef021d55b4ad7eca06c9897a3c043209140b7d",
    ),
    (
        "4a2fc98acddaf848c4c8831efb50056d71ec82743bb6873e1af4771f9938a73a",
        "c6cdb7c57d06f418fd63c05a2813225cca4309995180c791dc739b0be81540f7",
        "7be909bf5c87dccb7adac11d9a648f9e4a0d789cf99bd7b28596f050f3c80d5c",
        "134a37141e9008169d98c228a6bf7f4bf89a0d3e53e76e4d1159e4fd5da00f81",
        "c2d8e8151829a7334212ba1ab731cc73fd6797151b7a24d641974c9cc58e0db3",
        "e2ab9824adc52f73fd56fb39bcdee0e36dc5ebd26af104a5d818d43b6f7c6230",
        "c5d1d5dd076a043cb2ca506d86218ce26aa7886a751785885ae529815750167f",
        "bf7961a4f5270265bb209c5264b980afd89f13953d586281afeaea402546ecf0",
        "c82d84e05dd5c8322e3db5451f70b06d4201d542de1bb17d91f25ca198e208c3",
        "c631661d1ad3ea1c4a99ca002400d10ca3faba61f0404da812a5bb6af8b1e94c",
        "ba72efb9e7ff79d6dc5f62dcbb1715d00368eda82ea88d15c8bc0dee16fd0f0a",
        "f77560aee60553e75d3f5c5918a28a21a4ee15c564d79a58f3749b54a4ce1c3d",
        "cee2338f88415d70f60a85a69ed709ba4348ff1589bfeaf1b81947ff387f39b5",
        "f1a49a50c26e9c7fc398233d38a9f36fa0c212a8705f2504e90d9a37c726e441",
        "a3458093bac8c26762017e7ca27bdef2f9c615884bc1093cf3fa745a16fa2786",
        "3352f45b4d7b8e6d801fa9ebed289ed4286360fe9397f4959168d9f4817c208e",
        "ecab3acf1c9a9bc97abeeffafb45524a8b3429c62710f893f8dcfc7aca02965e",
        "539831e80dfcf72fdd8aa754c12f47a6e7016de654c059c1b046572cecd8bff2",
        "4471db1a9d516fda4d219d24cac5c74efec0c01e8d00438c3cfbf12a8de04045",
    ),
    (
        "75b2a19f8e7e6dd02457d0f56bee30e83dab2a1e2f8e3bc11d83e877eb1bfb1a",
        "dc0395634deeed170450c8c483defd77546af7f34168f0429603055fa9ab7f23",
        "2721f797bb2b95b724ca47d8d7f3fd14addf380a6a9d2ebf2f78ed5f8255253c",
        "001c4ed939780063fce550e643d10343f2148bd232fcd238cef08419b1eb68c9",
    ),
    (
        "df0d7015c59143509920b41a456f299ea0ff8386cb28a935ab17f4d8c61245f0",
        "d9480dfca5c7f283db943ce15cf1c76f33c355cbbc9a944ef25adabe86a42144",
        "05a893f5e813f99285f2af86cf422a82027e17243193a656c04ca7c6015f8020",
        "37b7fb0fb77ff9215d9f27f61f6baafd9e22b82e86130a58f21cf8e4c1052cef",
        "c651dd7d88aac559f9bdd0f319f2152c66d86e953b57469fa39fdfccb9b9922b",
    ),
    (
        "167d2685d075a00296d56403fb5e632a9beec82763d6521d3a58a1d68e2f05e4",
        "2721f797bb2b95b724ca47d8d7f3fd14addf380a6a9d2ebf2f78ed5f8255253c",
        "0780e883271f47d50d6e53d058b7db22d60aafad686c0ba252dfe27c622077fb",
        "846e1b080baef81f0729375dcbdedb4d69ac1dfb386d2be04bf924d45c8b25dd",
        "8ae233db343274c814ce0b8aaa841bb6da0e38239e12b3b5d634338ab9038312",
        "4649648b8edc3191604f94416df1cf481655521f42592a9190e692a754111307",
        "c6cdb7c57d06f418fd63c05a2813225cca4309995180c791dc739b0be81540f7",
        "81f0b75269afc7babe4e092a3e89a06e484f5eefce64efaf311f4bcef0dd1281",
    ),
    (
        "e079eb52bbf17a07afdfc793bd0eaf19b04ebdffad7bdcaf13a20ec52b35bd55",
        "60235e699a66859bd31194c2ac0ac27f7d00fdb7fb1494c82e22480ebfe5f73f",
        "07ca1735bd99fcf9bd018903689f5809de1401e5223eee0861b05f992dfb668a",
        "7411f849f2d83f2aa4abd1304f572691cb9c8edff49d573fe2762d59b12d13e2",
        "36a3b7f1b338582065b205b79998056b81d45398ae9d7283cefdbd6d15399222",
        "d1500f146912bef02c5d0d4496914ded6bd709f032c5f545442f7d6c6fcdc149",
        "409e33c63362a87233f509cedd5fe66b1aaa1193e9c462f8c5606d247d406772",
        "43126ccae54cc82a237476649559a22c287c54f1214bc0965901675ed940ce23",
    ),
    (
        "67f11aff7afa5bab69c24e8b6497cc0edf922c09a2d3398806eccc00d92d5771",
        "6aab58b45130c077bf74bbe35d76d61fce46e6aebc5806895adfe0df1f8fb824",
        "ce6c339b44698a518c208a7534b3707a5a75d6e79275fe12f286edf7307acdae",
        "5212ec4fa4fd0b1005d6a9245ba8245c426ead4de0153495de82ee87bad798b8",
        "dabda24c08fca32325b0dfcd21ff338847c2d417b2d53068918cbec9ed43ea85",
        "5212ec4fa4fd0b1005d6a9245ba8245c426ead4de0153495de82ee87bad798b8",
        "f4795f76944f32d64240e09d4f3fe09127d1a4ece8de5c4d65399f09d9b37ea6",
        "5212ec4fa4fd0b1005d6a9245ba8245c426ead4de0153495de82ee87bad798b8",
        "c7f762f27dfe86e67035c2dedc805175fec72d80b6fc707d55f38be267be5d54",
    ),
    (
        "374ea963de75fb60f504a0a3da5c1bbe87f3e6f30e5777b8fbe08497f0b6fe8c",
        "2d05bcadbe3e5451b4214f525c0be3fe531f33186e2ac62779d2173fd63ec332",
        "5e6d911431e488fc4d18e9373fba8f20a239166d18ddc96a4adfcede46a4c289",
        "923e652de1fa976ee2096d80e55dc85e8999100396c1077864a25b29e4a1fc63",
        "e9e6503401e9769987967576a34ddb56d5ae18335694b7b5ff7202cfa4d68329",
        "327434434edd4a3b2a190187b2e658ad35ec5525fbb99d9f274703c025fef6dc",
        "e0d7e76af4377fa35275e07390e4ab24bfbe5fcac9e7307e9f9f7c995377655b",
        "e9a1ebc15d5ead94277bdd0225cdaaf63218ebba14d19ecdc7e4bd79311c4318",
        "5a8f207259aadd0aea0365e8f3ac531aed7f82d5c2e1e03c4c401b3c511da652",
        "c7a2c6787c3931132b5a4c6a20c62de30e3cc485d4cc45bcd3d28697d81696cd",
        "2721b4b50584815a9ba664a7ac6384e0b85bd1f3dbecef0ddf181656e52aedc5",
        "e9e5e9f0e792dad5587235a244da018cdd198dedec6c86f038b1a71205e57861",
        "56693b81b64378298c183b3f80acd91335dc56541cb6aabb31ff513d041d9a51",
    ),
)
# sha256 of the two lines of tools/certainty/README.md, in order.
README_LINES = (
    "421e9c52734194383b183b8865249a40d2610050e1512ac55bcdbeb54cd14305",
    "f099edc817e874377b12fa1429e1cd09f8b45200b37a6d8bab35c4a4e04c4678",
)
REFERENCE_MODEL_SHA256 = "230cfbf21fa51358d7619e760cb90517d4e4154d21aa461bc5228a2c691d549b"
SE_KEYS = ("se_engine", "seat_se", "se_reported", "variance_share", "se_share", "se_with_frame_link",
           "se_with_link_allowance")
ORDER_KEYS = SE_KEYS + ("se_test_0", "se_test_placeholder")
ORDER_FILE = "data/seat_orders/order_l%d.json"
COPIED = ("aim", "data", "docs", "packs", "ui", "tools/certainty")
NEEDS_NUMPY = ("rank_one_two", "se_share", "self_check_simulation")
NOT_HELD = "A file this script reads does not hold what the script reads. Nothing was computed."


def doc_text() -> str:
    return DOC.read_text(encoding="utf-8")


def published_table() -> dict:
    return common.table()


def sections(text: str) -> dict:
    """Heading -> the lines under it, up to the next heading."""
    out, current = {}, None
    for line in text.splitlines():
        if line.startswith("#"):
            current = line
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return out


def paragraphs(lines) -> list:
    return [line for line in lines if line.strip()]


def tables(lines) -> list:
    """Each table of lines as (index of its last line, header cells, rows of cells)."""
    out, i = [], 0
    while i < len(lines):
        if lines[i].startswith("|") and i + 1 < len(lines) and lines[i + 1].startswith("|---"):
            head = [c.strip() for c in lines[i].strip("|").split("|")]
            rows, j = [], i + 2
            while j < len(lines) and lines[j].startswith("|"):
                rows.append([c.strip() for c in lines[j].strip("|").split("|")])
                j += 1
            out.append((j - 1, head, rows))
            i = j
        else:
            i += 1
    return out


def lines_after(lines, index, count) -> list:
    return paragraphs(lines[index + 1:])[:count]


def slug(heading: str) -> str:
    text = heading.lstrip("#").strip().lower()
    text = re.sub(r"[^a-z0-9 _-]", "", text)
    return text.replace(" ", "-")


def ticked(cell: str):
    m = re.fullmatch(r"`([^`]+)`", cell)
    return m.group(1) if m else None


def limits_line(text: str, start: str) -> str:
    hits = [line for line in limits_counts.limits_section(text) if line.startswith(start)]
    if len(hits) != 1:
        raise AssertionError("the section Limits holds %d lines that start with %r" % (len(hits), start))
    return hits[0]


def number_or_word(value: int) -> set:
    return {str(value)} | {w for w, v in WORDS.items() if v == value} | {w.capitalize() for w, v in WORDS.items()
                                                                         if v == value}


def short(x: float) -> str:
    return ("%.3f" % x).rstrip("0").rstrip(".")


def digest(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def skeleton(lines) -> list:
    """The lines that are not empty, not a table separator and not a table body row: the text and each table head.
    A line that starts with "|" and does not follow a table head with no empty line between is kept."""
    out, in_table = [], False
    for i, line in enumerate(lines):
        if not line.startswith("|"):
            in_table = False
        elif in_table:
            continue
        elif i + 1 < len(lines) and lines[i + 1].startswith("|---"):
            in_table = True
        if line.strip():
            out.append(line)
    return out


def tick(identity: str) -> str:
    return "`" + identity + "`"


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def moved(data, step: float):
    """A copy of data with every number in it moved by step."""
    if isinstance(data, dict):
        return {key: moved(value, step) for key, value in data.items()}
    if isinstance(data, list):
        return [moved(value, step) for value in data]
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        return data + step
    return data


def run_script(root: Path, name: str):
    return subprocess.run([sys.executable, "-B", str(root / "tools" / "certainty" / (name + ".py"))], cwd=str(root),
                          env=ENV, capture_output=True, text=True)


def expected_tables(numbers: dict, tab: dict) -> dict:
    """Heading -> the rows of each table under it, cell by cell, built from expected_numbers.json and the published
    table. None marks a cell of a section whose numbers have no shipped script."""
    f, fs = common.fmt, common.fmt_signed
    seats = common.seatable(tab)
    by_key = {(r["order"], r["rank_within_order"]): r for r in seats}
    levels = common.seat_data.LEVELS
    steps = common.read_json(common.seat_data.STEP_FILE)["identities"]
    filled = {identity for identity, row in steps.items() if any(row["filled_in"])}
    fit = [r for r in seats if r["identity"] in filled]
    out = {heading: [] for heading in HEADINGS}
    out[HEADINGS[2]] = [[["L%d" % r["order"], str(r["rank_within_order"]), tick(r["identity"])] + [None] * 6
                         for r in fit]]

    rows, earlier_rows = [], []
    for x in numbers["fixed_row_compare"]["rows"]:
        first = ["L%d" % x["level"], str(x["rank_within_order"]),
                 tick(by_key[(x["level"], x["rank_within_order"])]["identity"])]
        if "seat_se" in x:
            se, below = f(x["seat_se"]), yes_no(abs(x["difference"]) < x["seat_se"])
        else:
            se, below = "none", "no seat SE"
        rows.append(first + [fs(x["seat_severity"]), se, fs(x["own_estimate"]), fs(x["difference"]), below])
        if "release_1_row" in x:
            earlier_rows.append(first + [fs(x["release_1_row"]), fs(x["release_1_row_plus_reference"]),
                                         fs(x["seat_severity"]), fs(x["own_estimate"])])
    out[HEADINGS[3]] = [rows, earlier_rows]

    rows, skipped, mcpk = [], [], []
    for x in numbers["rank_one_two"]["rows"]:
        level = x["level"]
        rows.append(["L%d" % level, tick(by_key[(level, 1)]["identity"]), str(x["compared_rank"]),
                     tick(by_key[(level, x["compared_rank"])]["identity"]), f(x["both_score"]),
                     f(x["left_out_extreme_pattern"]), f(x["left_out_out_of_grid"]), f(x["left_out_refused_seat"]),
                     fs(x["mean_location_rank_1"]), fs(x["mean_location_compared"]),
                     f(x["largest_location_difference"]), f(x["mean_location_difference"]), f(x["mean_se_rank_1"]),
                     f(x["mean_se_compared"]), f(x["largest_se_difference"]), f(x["mean_se_difference"])])
        for rank in range(2, x["compared_rank"]):
            skipped.append(["L%d" % level, str(rank), tick(by_key[(level, rank)]["identity"]), REFUSED_WORDS])
        mcpk.append(["L%d" % level, fs(x["mcpk_rank_1"]), fs(x["mcpk_rank_2"]), f(x["mcpk_gap"]),
                     f(x["mcpk_se_rank_1"]), f(x["mcpk_se_rank_2"]), f(x["se_of_gap"]),
                     yes_no(x["mcpk_gap"] < x["mcpk_se_rank_1"]), yes_no(x["mcpk_gap"] < x["se_of_gap"])])
    out[HEADINGS[4]] = [rows, skipped, mcpk] if skipped else [rows, mcpk]

    se = numbers["se_share"]
    scored = {(x["level"], x["rank_within_order"]): x for x in se["rows"]}
    rows, orders = [], []
    for r in seats:
        key = (r["order"], r["rank_within_order"])
        first = ["L%d" % key[0], str(key[1]), tick(r["identity"])]
        if key in scored:
            rows.append(first + [f(scored[key][k]) for k in SE_KEYS])
        else:
            rows.append(first + [REFUSED_WORDS] + [""] * (len(SE_KEYS) - 1))
    for level in levels:
        k = "order_l%d_" % level
        identity = common.read_json(ORDER_FILE % level)["ratings"][0]["identity"]
        orders.append(["order_l%d.json" % level, "L%d" % level, tick(identity), fs(se[k + "location"])]
                      + [f(se[k + key]) for key in ORDER_KEYS])
    out[HEADINGS[5]] = [rows, orders]

    sim = numbers["self_check_simulation"]
    plain, stress, second = [], [], []
    for level in levels:
        plain.append(["L%d" % level, f(sim["cells_L%d" % level]), f(sim["draws_L%d" % level]),
                      fs(sim["bias_L%d" % level]), f(sim["rmse_L%d" % level]), f(sim["refused_share_L%d" % level])])
        stress.append(["L%d" % level, f(sim["cells_L%d" % level]), f(sim["draws_L%d" % level]),
                       fs(sim["stress_bias_L%d" % level]), f(sim["stress_rmse_L%d" % level]),
                       f(sim["stress_refused_share_L%d" % level])])
        cells = sum(1 for r in fit if r["order"] == level and r["severity_se_logit"] is not None)
        second.append(["L%d" % level, f(cells), f(cells * sim["locations"] * sim["draws_per_location"]), None, None,
                       None])
    out[HEADINGS[6]] = [plain, stress, second]
    return out


class CertaintyDocTests(unittest.TestCase):
    maxDiff = None

    def test_sections_in_order(self):
        text = doc_text()
        headings = [line for line in text.splitlines() if line.startswith("#")]
        self.assertEqual(tuple(headings), HEADINGS)
        self.assertEqual(text.splitlines()[0], HEADINGS[0])
        parts = sections(text)
        self.assertEqual(len(PLANNED_LINES), len(HEADINGS))
        for heading, want in zip(HEADINGS, PLANNED_LINES):
            got = tuple(digest(line) for line in skeleton(parts[heading]))
            self.assertEqual(len(got), len(want), heading)
            for i, (a, b) in enumerate(zip(got, want)):
                self.assertEqual(a, b, "%s, line %d" % (heading, i + 1))
        readme = paragraphs(TOOLS_README.read_text(encoding="utf-8").splitlines())
        self.assertEqual(tuple(digest(line) for line in readme), README_LINES)

    def test_limits_is_first_and_has_the_anchor(self):
        text = doc_text()
        second = [line for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(second[0], "## Limits")
        self.assertEqual(slug(second[0]), "limits")
        body = limits_counts.limits_section(text)
        self.assertGreater(len(paragraphs(body)), 0)
        for line in paragraphs(body):
            self.assertFalse(line.startswith(("|", "#", "-", "*", ">", "    ")), line)
        self.assertEqual(tuple(digest(line) for line in paragraphs(body)), PLANNED_LINES[1])
        opening = sections(text)[HEADINGS[0]]
        self.assertEqual(tables(opening), [])
        self.assertIn(CD_C1, paragraphs(opening))

    def test_simulation_section_opens_with_the_required_sentences(self):
        body = paragraphs(sections(doc_text())[HEADINGS[6]])
        self.assertEqual(body[0], CD_S5B)
        self.assertEqual(body[1], CD_S5C)

    def test_limits_numbers_match_the_table(self):
        text = doc_text()
        tab = published_table()
        n = limits_counts.compute(tab, text)
        seats = common.seatable(tab)
        self.assertTrue(all(r["mcpk"] < 0 for r in seats))
        levels = len(common.seat_data.LEVELS)

        line = limits_line(text, "Every seatable MCpk is negative")
        self.assertIn("at %d of the %d levels" % (n["gap_below_rank_1_se_levels"], levels), line)
        if n["gap_below_se_of_gap_levels"] == levels:
            self.assertIn("at all %d" % levels, line)
        else:
            self.assertIn("at %d of the %d" % (n["gap_below_se_of_gap_levels"], levels), line)
        self.assertIn("%d of the %d seatable cells carry the OVERFIT tag" % (n["overfit"], n["seatable"]), line)

        line = limits_line(text, "%d seatable cells have fewer than 30 reads" % n["n_reads_below_30"])
        self.assertIn("and %d have a point-measure correlation below 0.2" % n["ptmea_below_0_2"], line)
        self.assertEqual(n["l12_below_30_reads"], n["l12_seatable"])
        self.assertIn("among them every L12 cell", line)
        self.assertIn(line.split("; ")[1].split(" ")[0], number_or_word(n["rank_1_cells_among_them"]))
        named = line.split("are among them: ")[1]
        ptmea_part, reads_part = named.split("(point-measure correlation below 0.2)")
        want_ptmea = {(r["identity"], r["order"]) for r in seats
                      if r["rank_within_order"] == 1 and r["weak"]["ptmea_below_0_2"]}
        want_reads = {(r["identity"], r["order"]) for r in seats
                      if r["rank_within_order"] == 1 and r["weak"]["n_reads_below_30"]}

        def cells(part):
            got = set()
            for identity, where in re.findall(r"`([^`]+)` at ((?:L\d+)(?: and L\d+)*)", part):
                got |= {(identity, int(level)) for level in re.findall(r"L(\d+)", where)}
            return got
        self.assertEqual(cells(ptmea_part), want_ptmea)
        self.assertEqual(cells(reads_part), want_reads)
        self.assertEqual(len(want_ptmea | want_reads), n["rank_1_cells_among_them"])

        line = limits_line(text, "For %d identities (%d seatable cells)" % (n["filled_identities"], n["filled_cells"]))
        self.assertTrue(line)

        line = limits_line(text, "Three identities stop being pickable")
        self.assertEqual(n["identities_with_cutoff"], 3)
        picks = ", ".join(str(n["pickable_after_last_cutoff_L%d" % level]) for level in common.seat_data.LEVELS[:-1])
        picks += " and %d" % n["pickable_after_last_cutoff_L%d" % common.seat_data.LEVELS[-1]]
        self.assertIn("the picker can seat " + picks + " judges at L8 to L12", line)

        line = limits_line(text, "Three seatable cells have no seat standard error")
        self.assertEqual(n["no_seat_se"], 3)
        refused = {(r["identity"], r["order"], r["rank_within_order"]) for r in seats if r["severity_se_logit"] is None}
        identity = re.findall(r"`([^`]+)`", line)
        self.assertEqual(len(identity), 1)
        named = {(identity[0], int(a), int(b)) for a, b in re.findall(r"L(\d+) \(rank (\d+)\)", line)}
        self.assertEqual(named, refused)

        line = limits_line(text, "Three further checks named in the calibration's own record")
        self.assertEqual(len(limits_counts.unchecked_identities(text)), 3)
        self.assertIn("the %d cells of the three identities" % n["cells_of_the_three_identities"], line)
        self.assertIn("%d of the %d are seatable" % (n["seatable_of_those"], n["cells_of_the_three_identities"]), line)

        limits_line(text, "LINK_UNSTABLE is a flag for an identity, not for one level")
        tagged = {}
        for r in seats:
            tagged.setdefault(r["identity"], []).append("LINK_UNSTABLE" in (r["placement_tags"] or []))
        flagged = {i: v for i, v in tagged.items() if any(v)}
        for identity, flags in flagged.items():
            self.assertTrue(all(flags), identity)
        self.assertEqual((sum(len(v) for v in flagged.values()), len(flagged)), (9, 2))

    def test_cutoff_instants_equal_the_table(self):
        text = doc_text()
        want = seat_checks.table_instants_utc(published_table())
        self.assertEqual(len(want), 3)
        self.assertEqual(seat_checks.utc_literals(text), want)
        line = limits_line(text, "Three identities stop being pickable")
        self.assertEqual(seat_checks.utc_literals(line), want)
        self.assertIsNone(re.search(r"T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}", text))

    def test_sections_without_a_shipped_script_say_so(self):
        text = doc_text()
        lines = text.splitlines()
        self.assertEqual(lines_after(lines, lines.index(HEADINGS[2]), 1), [CD_S1B])
        sim = sections(text)[HEADINGS[6]]
        start = next(i for i, line in enumerate(sim) if line.startswith(SECOND_STRESS_START))
        end, _head, _rows = next(t for t in tables(sim) if t[0] > start)
        self.assertEqual(lines_after(sim, end, 1), [CD_S5D])
        self.assertEqual(text.count(CD_S5D), 1)
        self.assertEqual(text.count(CD_S1B), 1)
        opening = " ".join(paragraphs(sections(text)[HEADINGS[0]]))
        self.assertIn('the section "Seat versus fit"', opening)
        self.assertIn("the second stress run", opening)
        self.assertIn("are not in this repository", opening)

    def test_no_location_is_printed_for_a_refused_seat(self):
        text = doc_text()
        seats = common.seatable(published_table())
        refused = {(r["identity"], r["order"]): r["rank_within_order"] for r in seats if r["severity_se_logit"] is None}
        self.assertEqual(len(refused), 3)
        shown = set()
        for end, head, rows in tables(text.splitlines()):
            guarded = [i for i, h in enumerate(head)
                       if re.search(r"location|range|\bSE\b|standard error", h, re.IGNORECASE)]
            for row in rows:
                identity = next((ticked(c) for c in row if ticked(c)), None)
                level = next((int(c[1:]) for c in row if re.fullmatch(r"L\d+", c)), None)
                if (identity, level) not in refused:
                    continue
                for i in guarded:
                    self.assertIsNone(re.search(r"\d", row[i]), (head[i], row))
                if REFUSED_WORDS in row and str(refused[(identity, level)]) in row:
                    shown.add((identity, level))
        self.assertEqual(shown, set(refused))
        self.assertIn(REFUSED_WORDS, "\n".join(sections(text)[HEADINGS[4]]))

    def test_rank_section_compares_rank_1_with_the_next_scored_rank(self):
        seats = common.seatable(published_table())
        body = sections(doc_text())[HEADINGS[4]]
        found = tables(body)
        _end, head, rows = found[0]
        col = {h: i for i, h in enumerate(head)}
        self.assertEqual([r[col["level"]] for r in rows], ["L%d" % level for level in common.seat_data.LEVELS])
        for row in rows:
            level = int(row[col["level"]][1:])
            at = [r for r in seats if r["order"] == level]
            nxt = next(r for r in at[1:] if r["severity_se_logit"] is not None)
            self.assertEqual(ticked(row[col["rank 1 judge"]]), at[0]["identity"])
            self.assertEqual(at[0]["rank_within_order"], 1)
            self.assertEqual(row[col["compared rank"]], str(nxt["rank_within_order"]))
            self.assertEqual(ticked(row[col["compared judge"]]), nxt["identity"])
            for skipped in at[1:]:
                if skipped is nxt:
                    break
                self.assertIsNone(skipped["severity_se_logit"])
                listed = [r for _e, _h, rs in found[1:] for r in rs
                          if ticked(r[2]) == skipped["identity"] and r[0] == "L%d" % level]
                want = ["L%d" % level, str(skipped["rank_within_order"]), "`%s`" % skipped["identity"], REFUSED_WORDS]
                self.assertEqual(listed, [want])
        self.assertTrue(all(int(r[col["compared rank"]]) >= 2 for r in rows))

    def test_each_comparison_states_its_pattern_set_seed_and_left_out_counts(self):
        text = doc_text()
        lines = text.splitlines()
        self.assertEqual(common.SEED, 20261219)
        self.assertEqual(len(common.p27()), 27)
        self.assertLess(lines.index(CD_C1), lines.index(HEADINGS[2]))
        for heading in (HEADINGS[2], HEADINGS[4]):
            body = sections(text)[heading]
            self.assertIn(common.p27_line(), body)
            _end, head, rows = tables(body)[0]
            self.assertIn("patterns both sides score", head)
            for left in LEFT_OUT_HEADS:
                self.assertIn(left, head)
            for h in head:
                if h.startswith(("largest", "mean")):
                    self.assertTrue(h.endswith(", " + BOTH), h)
            counted = [head.index("patterns both sides score")] + [head.index(left) for left in LEFT_OUT_HEADS]
            for row in rows:
                self.assertEqual(sum(int(row[i]) for i in counted), len(common.p27()), row)
        self.assertIn(str(common.SEED), "\n".join(sections(text)[HEADINGS[6]]))

    def test_tag_section_equals_the_table_glosses(self):
        text = doc_text()
        glosses = published_table()["calibrations"]["tag_glosses"]
        self.assertEqual(len(glosses), 12)
        want = ["- `" + tag + "`" + gloss[len(tag):] for tag, gloss in glosses.items()]
        for tag, gloss in glosses.items():
            self.assertTrue(gloss.startswith(tag + ":"), tag)
        body = sections(text)[HEADINGS[7]]
        self.assertEqual([line for line in body if line.startswith("- ")], want)
        self.assertEqual(slug(HEADINGS[7]), "tags")
        self.assertEqual(paragraphs(text.splitlines())[-len(want):], want)

    def test_each_shipped_script_reproduces_expected_numbers(self):
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        self.assertEqual(list(expected["scripts"]), list(common.SCRIPT_NAMES))
        self.assertEqual(common.TOLERANCE, 1e-9)
        far = dict(expected, scripts=moved(expected["scripts"], 2e-9))
        near = dict(expected, scripts=moved(expected["scripts"], 5e-10))
        for name in common.SCRIPT_NAMES:
            out = run_script(TREE, name)
            self.assertEqual(out.returncode, 0, name + "\n" + out.stdout[-2000:] + out.stderr[-2000:])
            last = out.stdout.splitlines()[-1]
            self.assertEqual(last, "equal to expected_numbers.json within " + repr(common.TOLERANCE))
            printed = json.loads(out.stdout[:out.stdout.rindex("\n" + last)])
            self.assertEqual(common.differences(name, printed[name], expected), [])
            self.assertNotEqual(common.differences(name, printed[name], far), [], name)
            self.assertEqual(common.differences(name, printed[name], near), [], name)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in COPIED:
                shutil.copytree(TREE / rel, root / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for rel in (common.seat_data.TABLE_FILE, common.seat_data.STEP_FILE):
                kept = (root / rel).read_bytes()
                (root / rel).write_bytes(kept + b"\n")
                for name in ("limits_counts", "fixed_row_compare"):
                    out = run_script(root, name)
                    self.assertEqual((out.returncode, out.stderr), (1, ""), rel + " " + name)
                    self.assertEqual(out.stdout.splitlines()[-1], "differs from expected_numbers.json: the sha256 of "
                                     "the table or of the step file it reads differs from the pins of "
                                     "expected_numbers.json", rel + " " + name)
                (root / rel).write_bytes(kept)
            (root / EXPECTED.relative_to(TREE)).write_text(json.dumps(far, indent=1) + "\n", encoding="utf-8")
            for name in common.SCRIPT_NAMES:
                out = run_script(root, name)
                self.assertEqual((out.returncode, out.stderr), (1, ""), name)
                self.assertTrue(out.stdout.splitlines()[-1].startswith("differs from expected_numbers.json: "), name)
            stand_in = root / "tools" / "certainty" / "numpy.py"
            stand_in.write_text("raise ImportError('numpy')\n", encoding="utf-8")
            for name in NEEDS_NUMPY:
                out = run_script(root, name)
                self.assertEqual((out.returncode, out.stdout, out.stderr),
                                 (5, "", "This script needs a Python that has numpy. Nothing was computed.\n"), name)
            stand_in.unlink()
            for rel, content, name, line in (
                    ("tools/certainty/expected_numbers.json", "[]\n", "fixed_row_compare", NOT_HELD),
                    (common.seat_data.STEP_FILE, "[]\n", "limits_counts", NOT_HELD),
                    (ORDER_FILE % 8, "{}\n", "se_share",
                     "an example order did not give a one-judge result: " + ORDER_FILE % 8)):
                kept = (root / rel).read_bytes()
                (root / rel).write_text(content, encoding="utf-8")
                out = run_script(root, name)
                (root / rel).write_bytes(kept)
                self.assertEqual((out.returncode, out.stdout, out.stderr), (4, "", line + "\n"), name)
            for rel, name in (("docs/CERTAINTY.md", "limits_counts"),
                              ("tools/certainty/expected_numbers.json", "fixed_row_compare")):
                (root / rel).unlink()
                out = run_script(root, name)
                self.assertEqual((out.returncode, out.stdout, out.stderr),
                                 (4, "", "A file this script reads is missing: " + rel + "\n"), name)

    def test_every_expected_number_appears_in_the_document(self):
        text = doc_text()
        tokens = set(NUMBER.findall(text))
        words = set(re.findall(r"[A-Za-z]+", text))
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        missing = []

        def check(where, value):
            if isinstance(value, bool):
                missing.append(where + ": a flag")
            elif isinstance(value, int):
                if not (str(value) in tokens or number_or_word(value) & words):
                    missing.append(where)
            elif not ({common.fmt(value), common.fmt_signed(value), short(value)} & tokens):
                missing.append(where)
        for name, numbers in expected["scripts"].items():
            for key, value in numbers.items():
                if key != "rows":
                    check(name + "." + key, value)
            for i, row in enumerate(numbers["rows"]):
                for key, value in row.items():
                    check("%s.rows[%d].%s" % (name, i, key), value)
        self.assertEqual(missing, [])

        scripts = expected["scripts"]
        parts = sections(text)
        for heading, want in expected_tables(scripts, published_table()).items():
            got = [rows for _end, _head, rows in tables(parts[heading])]
            self.assertEqual(len(got), len(want), heading)
            for got_rows, want_rows in zip(got, want):
                self.assertEqual(len(got_rows), len(want_rows), heading)
                for row, cells in zip(got_rows, want_rows):
                    self.assertEqual(len(row), len(cells), row)
                    self.assertEqual([c for c, w in zip(row, cells) if w is not None],
                                     [w for w in cells if w is not None], heading)

        levels = len(common.seat_data.LEVELS)
        ranks, limits = scripts["rank_one_two"], scripts["limits_counts"]
        for key in ("gap_below_rank_1_se_levels", "gap_below_se_of_gap_levels"):
            self.assertEqual(ranks[key], limits[key], key)
        line = [x for x in paragraphs(parts[HEADINGS[4]]) if x.startswith("Rank 1 is not shown")]
        self.assertEqual(len(line), 1)
        self.assertIn("at %d of the %d levels" % (ranks["gap_below_rank_1_se_levels"], levels), line[0])
        if ranks["gap_below_se_of_gap_levels"] == levels:
            self.assertIn("at all %d" % levels, line[0])
        else:
            self.assertIn("at %d of the %d" % (ranks["gap_below_se_of_gap_levels"], levels), line[0])
        self.assertEqual(ranks["patterns"], len(common.p27()))

        fixed = scripts["fixed_row_compare"]
        self.assertEqual(len(fixed["rows"]), fixed["fixed_row_cells"])
        self.assertEqual(sum(1 for x in fixed["rows"] if "seat_se" in x), fixed["with_seat_se"])
        cells = [row[-1] for row in tables(parts[HEADINGS[3]])[0][2]]
        self.assertEqual(cells.count("yes"), fixed["difference_below_seat_se"])

        se = scripts["se_share"]
        refused = sum(1 for r in common.seatable(published_table()) if r["severity_se_logit"] is None)
        self.assertEqual(se["scored_seats"], len(se["rows"]))
        self.assertIn("at each of the %d scored seats; the %d seats" % (se["scored_seats"], refused),
                      "\n".join(parts[HEADINGS[5]]))
        self.assertEqual(se["orders_where_the_test_form_is_larger"], 0)
        self.assertIn("in each case", "\n".join(parts[HEADINGS[5]]))

    def test_no_coverage_figure_and_no_barred_word(self):
        for rel in NEW_FILES:
            text = (TREE / rel).read_text(encoding="utf-8")
            self.assertEqual(seat_checks.barred_word_hits(text), [], rel)
        for path in (DOC, TOOLS_README):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("%", text, path.name)
            found = {hashlib.sha256(w.lower().encode("ascii")).hexdigest() for w in re.findall(r"[A-Za-z]+", text)}
            self.assertEqual(found & COVERAGE_WORDS, set(), path.name)

    def test_mcpk_sentence_beside_each_mcpk_table(self):
        text = doc_text()
        lines = text.splitlines()
        mcpk, sign, more = seat_checks.mcpk_sentences(published_table())
        mcpk_tables = [t for t in tables(lines) if any("MCpk" in h for h in t[1])]
        self.assertGreater(len(mcpk_tables), 0)
        for end, _head, _rows in mcpk_tables:
            self.assertEqual(lines_after(lines, end, 2), [mcpk, sign])
        self.assertEqual(limits_line(text, "This MCpk does not include"), more)
        body = paragraphs(limits_counts.limits_section(text))
        self.assertEqual(body[1], sign)

    def test_readme_links_point_at_existing_anchors(self):
        readme = README.read_text(encoding="utf-8")
        anchors = set(re.findall(r"docs/CERTAINTY\.md#([A-Za-z0-9_-]+)", readme))
        self.assertEqual(anchors, {"limits", "tags"})
        slugs = {slug(line) for line in doc_text().splitlines() if line.startswith("#")}
        self.assertTrue(anchors <= slugs, anchors - slugs)

    def test_first_mention_of_the_scale_is_the_full_name(self):
        text = doc_text()
        self.assertIn("the Model of Hierarchical Complexity (MHC) scale", text)
        for rel in NEW_FILES:
            self.assertTrue(seat_checks.first_scale_mention_is_full((TREE / rel).read_text(encoding="utf-8")), rel)

    def test_new_json_files_are_ascii_and_canonical(self):
        raw = EXPECTED.read_bytes()
        raw.decode("ascii")
        text = raw.decode("utf-8")
        self.assertTrue(seat_checks.is_canonical_json(text))
        doc = json.loads(text)
        self.assertEqual(list(doc), ["schema", "seed", "table_sha256", "step_values_sha256", "scripts"])
        self.assertEqual(doc["schema"], common.NUMBERS_SCHEMA)
        self.assertEqual(doc["seed"], common.SEED)
        self.assertEqual(doc["table_sha256"], common.seat_data.TABLE_SHA256)
        self.assertEqual(doc["step_values_sha256"], common.seat_data.STEP_FILE_SHA256)
        self.assertEqual(hashlib.sha256((TREE / common.seat_data.TABLE_FILE).read_bytes()).hexdigest(),
                         doc["table_sha256"])
        self.assertEqual(hashlib.sha256((TOOLS / "reference_model.R").read_bytes()).hexdigest(), REFERENCE_MODEL_SHA256)


if __name__ == "__main__":
    unittest.main()
