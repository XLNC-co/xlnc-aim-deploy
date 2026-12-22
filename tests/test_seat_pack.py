"""Tests of the Cal-2027.01 pack folder and its check: the pack loads with the existing loader, its pins, its pool and
order against the published table, the tie rule, the routes file, the listing example, the two notes and the release 1
pack. Standard library unittest only; no network, no clock, no key."""
import copy
import dataclasses
import hashlib
import itertools
import json
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

import seat_checks                              # noqa: E402
from aim.deploy import pool_pack as PP          # noqa: E402
from aim.deploy import pool_wiring as PF        # noqa: E402
from aim.deploy import seat_data as sd          # noqa: E402
from aim.deploy import seat_pack_check as SPC   # noqa: E402

PACK_DIR = TREE / "packs" / "cal_2027_01_l8l12"
PACK = PACK_DIR / "CAL_2027_01_L8L12.json"
ROUTES = PACK_DIR / "ROUTES_HOSTED.json"
LISTING = PACK_DIR / "LISTING_EXAMPLE.json"
POOL_NOTE = PACK_DIR / "POOL_NOTE.md"
PROVENANCE = PACK_DIR / "PROVENANCE.md"
SUMS = PACK_DIR / "SHA256SUMS"
RELEASE_1_PACK_DIR = TREE / "packs" / "rc-frozen-20261025-l8l12"
TEN_FILES = [PACK, ROUTES, LISTING, POOL_NOTE, PROVENANCE, SUMS, TREE / "aim" / "deploy" / "seat_pack_check.py",
             TREE / "aim" / "deploy" / "tools" / "seat_picker.py", TREE / "tests" / "test_seat_pack.py",
             TREE / "tests" / "test_seat_picker.py"]
# The one schema field name that holds a barred word inside it. The shared word check splits names into words, so this name is taken out before that check.
SCHEMA_FIELD_NAME = "certified_levels"
SIZES = {8: 18, 9: 7, 10: 15, 11: 17, 12: 12}
DATE_SUFFIX = re.compile(r"@\d{4}-\d{2}-\d{2}$")
PC_1 = "SEAT_PACK_INVALID: the pack or the routes file cannot be used, or the pack, the routes file and the published table do not describe the same seats."
PC_2 = "POOL_RANKING_MISMATCH: at L10 the pack order is not the MCpk order of the published table."
PK_DEP = "No dependence pair data exists for Cal-2027.01. An empty list means not measured. It does not mean independent."
PK_ZONE = "location and range only"
MANIFEST_NAME = "MANIFEST.json"
RELEASE_1_PACK_SHA256 = {
    "RC_FROZEN_20261025_L8L12.json": "5ea34acd4780798a914a141f18de777a3dd829325dd955bd4c12f8dc756214a7",
    "PROVENANCE.md": "ae52f27e962e6cd34bcf4b07c3d0e5c6f85d0f4c67e155d1523a81cf153529c7",
    "POOL_NOTE.md": "ae1a01f234cc60ddfc7ba23510d62c3b70f1a587bffd7275c54e1ab3a7c82961",
    "SHA256SUMS": "2a8776759b2c66ab4fca4262c7f7f98dfd49da0e1f96a04b82c7579e3ad36cd1",
}
PACK_SHA256 = {
    "CAL_2027_01_L8L12.json": "19c55f62728bef9fd6ebaa53ef7d853aa4c7366efbe3648f510cf7b1eadad07d",
    "ROUTES_HOSTED.json": "e1574a9483d88b28d6eba4d9f0baddce310dfed4b5f1725721e1aea806587abe",
    "LISTING_EXAMPLE.json": "0882b200d9e6aaf79ccf2424a5f4bf77d079126cdf4b0c53bae28479f23ba719",
    "POOL_NOTE.md": "586f22e2afa2b5b421ee71c8cc4b9dcc61f252d1baa66fae607e60eea426e32a",
    "PROVENANCE.md": "a74814272ddcd07f53b14b575e97937d7dce2a6a00fdf9708ff0a8d255c5a181",
    "SHA256SUMS": "2eaea44890eb73808c5230c1793749aee5365d808919a7d90766e370c5542251",
}


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _keys_at_any_depth(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from _keys_at_any_depth(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _keys_at_any_depth(inner)


def _seat(identity, mcpk, mcpk_se):
    return SimpleNamespace(identity=identity, mcpk=mcpk, mcpk_se=mcpk_se)


def _second_statement(seats):
    """The tie rule stated a second way: each member gets a key (group, sub-group, standard error, identity bytes)
    and the list is sorted by that key. Groups are found by walking anchors down the MCpk order."""
    ranked = sorted(seats, key=lambda s: (-s.mcpk, s.identity.encode("utf-8")))
    group_of, anchor = {}, None
    number = -1
    for s in ranked:
        if anchor is None or anchor.mcpk - s.mcpk > SPC.TIE_EPS:
            anchor, number = s, number + 1
        group_of[s.identity] = number
    members = {}
    for s in ranked:
        members.setdefault(group_of[s.identity], []).append(s)
    sub_of = {}
    for number, group in members.items():
        sub_anchor, sub = None, -1
        for s in group:
            if sub_anchor is None or sub_anchor.mcpk - s.mcpk > SPC.TIE_EPS:
                sub_anchor, sub = s, sub + 1
            sub_of[s.identity] = sub
    every_se = {}
    for s in ranked:
        key = (group_of[s.identity], sub_of[s.identity])
        every_se[key] = every_se.get(key, True) and s.mcpk_se is not None
    def key(s):
        g = (group_of[s.identity], sub_of[s.identity])
        return (g[0], g[1], s.mcpk_se if every_se[g] else 0.0, s.identity.encode("utf-8"))
    return [(s.identity, group_of[s.identity]) for s in sorted(ranked, key=key)]


class SeatPackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data(pack_id="cal_2027_01_l8l12")
        cls.pack = PP.load_pack(PACK)
        cls.routes = PF.load_routes(ROUTES)
        cls.table = _json(TREE / "ui" / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json")
        cls.records = cls.table["calibrations"]["releases"][1]["rows"]

    def _seats_at(self, level):
        return sorted((s for s in self.data.seats.values() if s.level == level), key=lambda s: s.rank_within_order)

    def _check_fails(self, pack=None, routes=None):
        with self.assertRaises(SPC.SeatPackError) as caught:
            SPC.check_pack(pack if pack is not None else self.pack, routes if routes is not None else self.routes,
                           self.data)
        return caught.exception

    def _renamed(self, old, new):
        """The pack, the routes and the data with one identity renamed everywhere; its model id follows the rule."""
        seats = {}
        for s in self.data.seats.values():
            if s.identity == old:
                s = dataclasses.replace(s, identity=new)
            seats[(s.identity, s.level)] = s
        pack = json.loads(json.dumps(self.pack).replace(json.dumps(old), json.dumps(new)))
        routes = {(new if k == old else k): dict(v) for k, v in self.routes.items()}
        routes[new]["model_id"] = DATE_SUFFIX.sub("", new)
        return pack, routes, dataclasses.replace(self.data, seats=seats)

    def test_pack_loads_with_the_existing_loader(self):
        pack = PP.load_pack(PACK)
        self.assertEqual(pack["schema"], PP.PACK_SCHEMA)
        rules = PP.rules_from_pack(pack)
        self.assertEqual(rules["offered_levels"], list(sd.LEVELS))
        self.assertEqual(rules["min_seated_per_order"], 1)
        self.assertEqual(sorted(self.routes), sorted(row["id"] for row in pack["judges"]))
        listed = PF.listing_from_file(LISTING)
        for level in sd.LEVELS:
            design = PF.build_design(pack, [level], self.routes, seats=1, rules=rules)
            members = [m["judge_id"] for m in design["judge_pool"]["orders"][str(level)]["members"]]
            self.assertEqual(members, pack["judge_pool"][str(level)])
            for identity in members:
                self.assertIsNone(listed(self.routes[identity]["model_id"]))
        SPC.check_pack(pack, self.routes, self.data)
        for path, value in ((("schema",), "aim.deploy.other_pack.v1"),
                            (("pool_seating", "seat_rules", "offered_levels"), [8, 9, 10, 11]),
                            (("pool_seating", "seat_rules", "min_seated_per_order"), 2),
                            (("pool_seating", "seat_rules", "min_seated_per_order"), True)):
            changed = copy.deepcopy(pack)
            inner = changed
            for key in path[:-1]:
                inner = inner[key]
            inner[path[-1]] = value
            self.assertEqual(str(self._check_fails(pack=changed)), PC_1, path)

    def test_pack_sha256sums(self):
        lines = SUMS.read_text(encoding="utf-8").splitlines()
        named = {}
        for line in lines:
            digest, name = line.split("  ")
            named[name] = digest
        self.assertEqual(sorted(named), sorted(p.name for p in (PACK, ROUTES, LISTING, POOL_NOTE, PROVENANCE)))
        for name, digest in named.items():
            self.assertEqual(_sha(PACK_DIR / name), digest, name)
        # MANIFEST.json is checked through packs/INDEX.json (tests/test_pack_index.py), not through SHA256SUMS
        self.assertEqual(sorted(p.name for p in PACK_DIR.iterdir()), sorted(list(named) + [SUMS.name, MANIFEST_NAME]))
        # each of the six files is the published file, byte for byte, not only a file that agrees with SHA256SUMS
        self.assertEqual(sorted(PACK_SHA256), sorted(p.name for p in PACK_DIR.iterdir() if p.name != MANIFEST_NAME))
        for name, digest in PACK_SHA256.items():
            self.assertEqual(_sha(PACK_DIR / name), digest, name)

    def test_pack_pins_equal_step_file_and_table(self):
        pins = self.pack["pins"]
        self.assertEqual(list(pins), ["published_table_sha256", "step_values_sha256"])
        table_file = "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json"
        step_file = "data/step_values_cal_2027_01.json"
        self.assertEqual(pins["published_table_sha256"], _sha(TREE / table_file))
        self.assertEqual(pins["step_values_sha256"], _sha(TREE / step_file))
        self.assertEqual(pins["published_table_sha256"], self.data.table_sha256)
        self.assertEqual(pins["step_values_sha256"], self.data.step_values_sha256)
        self.assertEqual(self.pack["pool_seating"]["seat_rules"]["pcm_frame"],
                         step_file + " sha256 " + self.data.step_values_sha256)
        self.assertEqual(self.pack["source_sha256"],
                         self.table["calibrations"]["releases"][1]["upstream_files_sha256"]["manifest_sha256"])
        provenance = PROVENANCE.read_text(encoding="utf-8")
        self.assertIn(self.data.table_sha256 + "  " + table_file, provenance)
        self.assertIn(self.data.step_values_sha256 + "  " + step_file, provenance)
        for name in pins:
            changed = copy.deepcopy(self.pack)
            changed["pins"][name] = "0" * 64
            self.assertEqual(str(self._check_fails(pack=changed)), PC_1)
        changed = copy.deepcopy(self.pack)
        changed["pool_seating"]["seat_rules"]["pcm_frame"] = "data/step_values_cal_2027_01.json sha256 " + "0" * 64
        self.assertEqual(str(self._check_fails(pack=changed)), PC_1)

    def test_pool_is_the_seatable_set_at_every_level(self):
        seatable = {}
        for rec in self.records:
            if rec["seatable"]:
                seatable.setdefault(rec["order"], set()).add(rec["identity"])
        self.assertEqual(list(self.pack["judge_pool"]), [str(level) for level in sd.LEVELS])
        for level in sd.LEVELS:
            pool = self.pack["judge_pool"][str(level)]
            self.assertEqual(len(pool), SIZES[level])
            self.assertEqual(len(set(pool)), len(pool))
            self.assertEqual(set(pool), seatable[level])
        changed = copy.deepcopy(self.pack)
        changed["judge_pool"]["9"] = changed["judge_pool"]["9"][:-1]
        self.assertEqual(self._check_fails(pack=changed).code, SPC.SEAT_PACK_INVALID)

    def test_pack_order_equals_expected_order_at_every_level(self):
        rows = {row["id"]: row for row in self.pack["judges"]}
        for level in sd.LEVELS:
            seats = self._seats_at(level)
            want = SPC.expected_order(seats)
            self.assertEqual(want, _second_statement(seats))
            self.assertEqual([i for i, _g in want], [s.identity for s in seats])
            self.assertEqual(self.pack["judge_pool"][str(level)], [i for i, _g in want])
            for position, (identity, group) in enumerate(want, start=1):
                cell = rows[identity]["levels"][str(level)]
                self.assertEqual(cell["tie_group"], group)
                self.assertEqual(cell["pool_position"], position)
                self.assertEqual(cell["tie_group"], position - 1)

    def test_expected_order_tie_rule(self):
        a = -0.25
        cases = {}
        # (a) MCpk 5e-10 apart, the smaller standard error on the lower MCpk: the standard error decides
        cases["a"] = ([_seat("m-high", a, 0.30), _seat("m-low", a - 5e-10, 0.10)],
                      [("m-low", 0), ("m-high", 0)])
        # (b) the same two with one standard error missing: byte order for the whole sub-group; with a third member
        # the two standard errors that are there are ignored too
        cases["b"] = ([_seat("m-high", a, 0.30), _seat("m-low", a - 5e-10, None)],
                      [("m-high", 0), ("m-low", 0)])
        cases["b3"] = ([_seat("z-wide", a, 0.30), _seat("y-narrow", a - 3e-10, 0.10), _seat("x-none", a - 6e-10, None)],
                       [("x-none", 0), ("y-narrow", 0), ("z-wide", 0)])
        # (c) a chain: the third member is cut from the first group though it is close to the second
        cases["c"] = ([_seat("c1", a, 0.2), _seat("c2", a - 0.8e-9, 0.1), _seat("c3", a - 1.6e-9, 0.05)],
                      [("c2", 0), ("c1", 0), ("c3", 1)])
        # (d) exactly equal MCpk and equal standard errors: byte order
        cases["d"] = ([_seat("zeta", a, 0.2), _seat("alpha", a, 0.2)], [("alpha", 0), ("zeta", 0)])
        # (e) 2e-9 apart: no tie, MCpk order, groups 0 and 1
        cases["e"] = ([_seat("lower", a - 2e-9, 0.01), _seat("upper", a, 0.9)], [("upper", 0), ("lower", 1)])
        # (f) the group number is shared by every member of a group
        cases["f"] = ([_seat("f1", a, 0.3), _seat("f2", a - 0.5e-9, 0.2), _seat("f3", a - 0.9e-9, 0.1),
                       _seat("f4", a - 3e-9, 0.1)],
                      [("f3", 0), ("f2", 0), ("f1", 0), ("f4", 1)])
        # (g) exactly TIE_EPS apart: still one group, so the standard error decides
        cases["g"] = ([_seat("g-high", 0.0, 0.30), _seat("g-low", -1e-9, 0.10)], [("g-low", 0), ("g-high", 0)])
        self.assertEqual(abs(0.0 - -1e-9), SPC.TIE_EPS)
        for name, (seats, want) in cases.items():
            for perm in itertools.permutations(seats):
                self.assertEqual(SPC.expected_order(list(perm)), want, name)
                self.assertEqual(_second_statement(list(perm)), want, name)
        groups = [g for _i, g in SPC.expected_order(cases["f"][0])]
        self.assertEqual(groups.count(0), 3)

    def test_reordered_pack_is_refused_with_pool_ranking_mismatch(self):
        changed = copy.deepcopy(self.pack)
        pool = changed["judge_pool"]["10"]
        pool[0], pool[1] = pool[1], pool[0]
        caught = self._check_fails(pack=changed)
        self.assertEqual(caught.code, SPC.POOL_RANKING_MISMATCH)
        self.assertEqual(str(caught), PC_2)
        self.assertEqual(caught.detail, PC_2)

    def test_wrong_tie_group_is_refused(self):
        changed = copy.deepcopy(self.pack)
        identity = changed["judge_pool"]["10"][1]
        row = next(r for r in changed["judges"] if r["id"] == identity)
        row["levels"]["10"]["tie_group"] = 0
        caught = self._check_fails(pack=changed)
        self.assertEqual((caught.code, caught.detail), (SPC.POOL_RANKING_MISMATCH, PC_2))
        changed = copy.deepcopy(self.pack)
        row = next(r for r in changed["judges"] if r["id"] == identity)
        row["levels"]["10"]["pool_position"] = 1
        self.assertEqual(self._check_fails(pack=changed).code, SPC.POOL_RANKING_MISMATCH)

    def test_mcpk_numbers_equal_the_table(self):
        by_cell = {(r["identity"], r["order"]): r for r in self.records if r["seatable"]}
        cells = 0
        for row in self.pack["judges"]:
            for level, cell in row["levels"].items():
                rec = by_cell[(row["id"], int(level))]
                self.assertEqual(cell["mcpk"], rec["mcpk"])
                self.assertEqual(cell["mcpk_se"], rec["mcpk_se"])
                self.assertEqual(cell["seat_scoring"], rec["seat_scoring"])
                self.assertEqual(cell["pool_position"], rec["rank_within_order"])
                cells += 1
        self.assertEqual(cells, len(by_cell))
        changed = copy.deepcopy(self.pack)
        changed["judges"][0]["levels"][next(iter(changed["judges"][0]["levels"]))]["mcpk"] += 1e-12
        self.assertEqual(self._check_fails(pack=changed).code, SPC.SEAT_PACK_INVALID)
        changed = copy.deepcopy(self.pack)
        cell = next(c for row in changed["judges"] for c in row["levels"].values() if c["seat_scoring"] == "SCORED")
        cell["seat_scoring"] = "REFUSED"
        self.assertEqual(self._check_fails(pack=changed).code, SPC.SEAT_PACK_INVALID)

    def test_pack_lists_no_pair_terms_and_says_not_measured(self):
        ps = self.pack["pool_seating"]
        self.assertEqual(self.pack["rater_pair_terms"], [])
        self.assertEqual(ps["dependence_unknown_pairs"], {str(level): [] for level in sd.LEVELS})
        self.assertEqual(ps["dependence_note"], PK_DEP)
        self.assertEqual(ps["dependence_unknown_label"], PP.UNKNOWN_LABEL)
        for level in sd.LEVELS:
            design = PF.build_design(self.pack, [level], self.routes, seats=1, rules=PP.rules_from_pack(self.pack))
            self.assertEqual(design["judge_pool"]["orders"][str(level)]["never_together"], [])
        changed = copy.deepcopy(self.pack)
        changed["rater_pair_terms"] = [{"judges": self.pack["judge_pool"]["10"][:2]}]
        self.assertEqual(self._check_fails(pack=changed).code, SPC.SEAT_PACK_INVALID)
        changed = copy.deepcopy(self.pack)
        changed["pool_seating"]["dependence_unknown_pairs"]["10"] = [self.pack["judge_pool"]["10"][:2]]
        self.assertEqual(self._check_fails(pack=changed).code, SPC.SEAT_PACK_INVALID)

    def test_no_cut_and_no_claimed_level(self):
        rules = self.pack["pool_seating"]["seat_rules"]
        self.assertEqual(rules[SCHEMA_FIELD_NAME], [])
        keys = set(_keys_at_any_depth(self.pack))
        for barred in ("cuts", "cut_se", "level_claim"):
            self.assertNotIn(barred, keys)
        self.assertEqual(self.pack["levels_shown"], list(sd.LEVELS))
        self.assertEqual(self.pack["level_zones"], {str(level): PK_ZONE for level in sd.LEVELS})
        changed = copy.deepcopy(self.pack)
        changed["pool_seating"]["seat_rules"][SCHEMA_FIELD_NAME] = [10]
        self.assertEqual(self._check_fails(pack=changed).code, SPC.SEAT_PACK_INVALID)

    def test_routes_provider_hosted_and_model_id_rule(self):
        doc = _json(ROUTES)
        self.assertEqual(list(doc), ["schema", "routes"])
        identities = list(doc["routes"])
        self.assertEqual(identities, sorted(identities))
        self.assertEqual(set(identities), {s.identity for s in self.data.seats.values()})
        for identity, route in doc["routes"].items():
            self.assertEqual(route["provider"], "hosted")
            self.assertEqual(route["model_id"], DATE_SUFFIX.sub("", identity))
            self.assertNotIn("@", route["model_id"])
        changed = copy.deepcopy(self.routes)
        changed[identities[0]]["provider"] = "elsewhere"
        self.assertEqual(self._check_fails(routes=changed).code, SPC.SEAT_PACK_INVALID)

    def test_routes_removes_at_equals_table_instant(self):
        doc = _json(ROUTES)
        cutoff = {r["identity"]: r["not_pickable_after"] for r in self.records if r["seatable"]}
        with_instant = {i for i, c in cutoff.items() if c is not None}
        self.assertEqual(len(with_instant), 3)
        self.assertEqual({i for i, r in doc["routes"].items() if "removes_at" in r}, with_instant)
        for identity in with_instant:
            text = doc["routes"][identity]["removes_at"]
            table_instant = datetime.fromisoformat(cutoff[identity])
            self.assertEqual(datetime.fromisoformat(text.replace("Z", "+00:00")), table_instant)
            self.assertEqual(text, table_instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        changed = copy.deepcopy(self.routes)
        identity = sorted(with_instant)[0]
        changed[identity]["removes_at"] = (datetime.fromisoformat(cutoff[identity]).astimezone(timezone.utc)
                                           .replace(second=1).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(self._check_fails(routes=changed).code, SPC.SEAT_PACK_INVALID)
        # a cutoff the table has is left out; a cutoff is added where the table has none
        changed = copy.deepcopy(self.routes)
        changed[identity]["removes_at"] = None
        self.assertEqual(self._check_fails(routes=changed).code, SPC.SEAT_PACK_INVALID)
        changed = copy.deepcopy(self.routes)
        without = sorted(set(cutoff) - with_instant)[0]
        changed[without]["removes_at"] = self.routes[identity]["removes_at"]
        self.assertEqual(self._check_fails(routes=changed).code, SPC.SEAT_PACK_INVALID)

    def test_utc_literals_in_public_files_equal_table_instants(self):
        instants = {datetime.fromisoformat(r["not_pickable_after"]).astimezone(timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ") for r in self.records if r["not_pickable_after"] is not None}
        self.assertEqual(len(instants), 3)
        routes_text = ROUTES.read_text(encoding="utf-8")
        for path in (POOL_NOTE, ROUTES):
            for literal in seat_checks.utc_literals(path.read_text(encoding="utf-8")):
                self.assertIn(literal, instants, path.name)
        for instant in instants:
            self.assertIn(instant, seat_checks.utc_literals(routes_text))

    def test_pool_note_has_the_mcpk_sentences(self):
        note = POOL_NOTE.read_text(encoding="utf-8")
        sentences = seat_checks.mcpk_sentences(self.data)
        self.assertEqual(len(sentences), 3)
        for sentence in sentences:
            self.assertIn(sentence, note)
        self.assertEqual(sentences, seat_checks.mcpk_sentences(self.table))

    def test_pack_files_have_no_barred_word_and_are_canonical(self):
        for path in TEN_FILES:
            text = path.read_text(encoding="utf-8")
            text = re.sub(r"\b" + SCHEMA_FIELD_NAME + r"\b", "", text)
            self.assertEqual(seat_checks.barred_word_hits(text), [], path.name)
            self.assertTrue(seat_checks.first_scale_mention_is_full(text), path.name)
            text.encode("ascii")
            if path.suffix == ".json":
                self.assertTrue(seat_checks.is_canonical_json(path.read_text(encoding="utf-8")), path.name)

    def test_no_shared_model_id_within_a_level(self):
        for level in sd.LEVELS:
            ids = [self.routes[i]["model_id"] for i in self.pack["judge_pool"][str(level)]]
            self.assertEqual(len(ids), len(set(ids)), level)
        changed = copy.deepcopy(self.routes)
        first, second = self.pack["judge_pool"]["8"][:2]
        changed[second]["model_id"] = changed[first]["model_id"]
        self.assertEqual(self._check_fails(routes=changed).code, SPC.SEAT_PACK_INVALID)
        # synthetic seats: a member renamed to another member's model id with a date after it keeps the model id rule,
        # and two members of the level then share one model id
        identities = {s.identity for s in self.data.seats.values()}
        suffix = next(DATE_SUFFIX.search(i).group(0) for i in sorted(identities) if DATE_SUFFIX.search(i))
        pool = self.pack["judge_pool"]["8"]
        first = next(i for i in pool if not DATE_SUFFIX.search(i) and i + suffix not in identities)
        second = next(i for i in pool if i != first)
        pack, routes, data = self._renamed(second, second + "-b")
        SPC.check_pack(pack, routes, data)
        pack, routes, data = self._renamed(second, first + suffix)
        self.assertEqual(routes[first + suffix]["model_id"], routes[first]["model_id"])
        with self.assertRaises(SPC.SeatPackError) as caught:
            SPC.check_pack(pack, routes, data)
        self.assertEqual(str(caught.exception), PC_1)

    def test_pcm_frame_judges_are_the_scored_identities(self):
        frame = self.pack["pool_seating"]["seat_rules"]["pcm_frame_judges"]
        scored = {r["identity"] for r in self.records if r["seat_scoring"] == "SCORED"}
        refused = {r["identity"] for r in self.records if r["seat_scoring"] == "REFUSED"}
        self.assertEqual(frame, sorted(frame))
        self.assertEqual(set(frame), scored)
        self.assertEqual(len(frame), 19)
        self.assertEqual(scored & refused, set())
        self.assertEqual(len(refused), 1)
        self.assertEqual(len([r for r in self.records if r["seat_scoring"] == "REFUSED"]), 3)
        self.assertTrue(refused.isdisjoint(frame))
        changed = copy.deepcopy(self.pack)
        changed["pool_seating"]["seat_rules"]["pcm_frame_judges"] = sorted(frame + sorted(refused))
        self.assertEqual(self._check_fails(pack=changed).code, SPC.SEAT_PACK_INVALID)
        # synthetic seats: one refused cell made SCORED in the data and in the pack, the identity put in the frame;
        # every other rule holds, and the identity has a SCORED and a REFUSED seat
        (identity,) = refused
        cells = sorted(s.level for s in self.data.seats.values() if s.identity == identity)
        seats = dict(self.data.seats)
        seats[(identity, cells[0])] = dataclasses.replace(seats[(identity, cells[0])], seat_scoring="SCORED")
        data = dataclasses.replace(self.data, seats=seats)
        changed = copy.deepcopy(self.pack)
        row = next(r for r in changed["judges"] if r["id"] == identity)
        row["levels"][str(cells[0])]["seat_scoring"] = "SCORED"
        changed["pool_seating"]["seat_rules"]["pcm_frame_judges"] = sorted(frame + [identity])
        with self.assertRaises(SPC.SeatPackError) as caught:
            SPC.check_pack(changed, self.routes, data)
        self.assertEqual(str(caught.exception), PC_1)

    def test_release_1_pack_bytes_unchanged(self):
        names = sorted(p.name for p in RELEASE_1_PACK_DIR.iterdir() if p.name != MANIFEST_NAME)
        self.assertEqual(names, sorted(RELEASE_1_PACK_SHA256))
        self.assertTrue((RELEASE_1_PACK_DIR / MANIFEST_NAME).is_file())
        for name, digest in RELEASE_1_PACK_SHA256.items():
            self.assertEqual(_sha(RELEASE_1_PACK_DIR / name), digest, name)
        for line in (RELEASE_1_PACK_DIR / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ")
            self.assertEqual(_sha(RELEASE_1_PACK_DIR / name), digest, name)

    def test_new_pack_does_not_list_the_bare_glm_string(self):
        seated = {s.identity for s in self.data.seats.values()}
        bare = {DATE_SUFFIX.sub("", i) for i in seated if DATE_SUFFIX.search(i)}
        never_seated = {i for i in bare if i in self.data.table_identities and i not in seated}
        self.assertEqual(len(never_seated), 1)
        listed = set(self.routes) | {row["id"] for row in self.pack["judges"]}
        listed |= set(self.pack["pool_seating"]["seat_rules"]["pcm_frame_judges"])
        for pool in self.pack["judge_pool"].values():
            listed |= set(pool)
        self.assertEqual(listed & never_seated, set())
        (glm,) = never_seated
        self.assertTrue(any(i.startswith(glm + "@") for i in seated))

    def test_listing_example_lists_each_model_id_once(self):
        doc = _json(LISTING)
        self.assertEqual(list(doc), ["note", "data"])
        ids = [m["id"] for m in doc["data"]]
        self.assertEqual(len(ids), 18)
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual(set(ids), {r["model_id"] for r in self.routes.values()})
        listed = PF.listing_from_file(LISTING)
        for model_id in ids:
            self.assertIsNone(listed(model_id))
        self.assertIn(doc["note"], POOL_NOTE.read_text(encoding="utf-8"))

    def test_pool_note_holds_no_identity_string(self):
        note = POOL_NOTE.read_text(encoding="utf-8")
        self.assertEqual(len(self.data.table_identities), 23)
        for identity in self.data.table_identities:
            self.assertNotIn(identity, note)
        for route in self.routes.values():
            self.assertNotIn(route["model_id"], note)


if __name__ == "__main__":
    unittest.main()
