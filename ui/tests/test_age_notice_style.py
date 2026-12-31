# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The calibration-age notice reads in both themes, is never red, and looks the same on every screen.

No browser: the colors are read from styles.css and the contrast ratio is computed as WCAG 2 defines it.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
NOTICE = ".calibration-age-notice"
NOTICE_CLASSES = ("calibration-age-notice", "freshness-stale", "freshness-aging")


def read_css(name):
    return re.sub(r"/\*.*?\*/", "", (STATIC / name).read_text(encoding="utf-8"), flags=re.S)


CSS = read_css("styles.css")
ALL_CSS = CSS + read_css("wizard.css")


def declarations(body):
    pairs = (part.split(":", 1) for part in body.split(";") if ":" in part)
    return {name.strip(): value.strip() for name, value in pairs}


def rules(css):
    """Every innermost rule: (selectors, declarations)."""
    return [([s.strip() for s in head.split(",")], declarations(body))
            for head, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def tokens():
    light = declarations(re.search(r":root\s*\{([^}]*)\}", CSS).group(1))
    dark = declarations(re.search(r"@media \(prefers-color-scheme: dark\)\s*\{\s*:root\s*\{([^}]*)\}", CSS).group(1))
    return {"light": light, "dark": dict(light, **dark)}


def rgb(value, theme):
    token = re.fullmatch(r"var\((--[\w-]+)\)", value)
    if token:
        value = theme[token.group(1)]
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        raise AssertionError("not a color this test can read: %r" % value)
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def luminance(color):
    channels = [c / 255 for c in color]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one, other):
    high, low = sorted((luminance(one), luminance(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def notice_rules():
    return [(selectors, body) for selectors, body in rules(ALL_CSS)
            if any("." + name in selector for selector in selectors for name in NOTICE_CLASSES)]


class TestAgeNoticeStyle(unittest.TestCase):
    def own_rule(self):
        found = [body for selectors, body in rules(CSS) if NOTICE in selectors]
        self.assertEqual(len(found), 1, "one rule styles the notice wherever it is placed")
        return found[0]

    def test_contrast_formula(self):
        self.assertAlmostEqual(contrast((0, 0, 0), (255, 255, 255)), 21.0, places=2)
        self.assertAlmostEqual(contrast((0x9B, 0x2C, 0x2C), (0x2C, 0x2C, 0x2E)), 1.85, places=2)

    def test_notice_reads_at_4_5_to_1_in_both_themes(self):
        own = self.own_rule()
        self.assertEqual(own.get("color"), "var(--warning)")
        self.assertIn("background-color", own, "the notice carries its own background on every screen")
        for name, theme in tokens().items():
            for selectors, body in notice_rules():
                if "color" not in body:
                    continue
                back = body.get("background-color", own["background-color"])
                ratio = contrast(rgb(body["color"], theme), rgb(back, theme))
                self.assertGreaterEqual(ratio, 4.5, "%s theme: %s" % (name, selectors))

    def test_notice_is_never_red_or_a_fixed_color(self):
        found = notice_rules()
        self.assertTrue(found)
        for selectors, body in found:
            for prop, value in body.items():
                self.assertNotRegex(value, r"#[0-9A-Fa-f]{3,8}\b|rgb|hsl|--error|\bred\b", "%s %s" % (selectors, prop))
            self.assertNotIn("font-weight", body, "%s: age alone is not an alarm" % selectors)

    def test_notice_has_a_cue_besides_color(self):
        self.assertRegex(self.own_rule().get("border-left", ""), r"^[34]px solid var\(--warning\)$")


RESULT_HARNESS = r"""
var document = {createElement: function (tag) {
  return {tag: tag, className: "", textContent: "", attrs: {}, kids: [],
    setAttribute: function (k, v) { this.attrs[k] = v; }, appendChild: function (n) { this.kids.push(n); }};
}};
var root = document.createElement("div"), P = {labels: {seat_copy_note: "copy"}};
function byId() { return root; }
function empty(n) { n.kids = []; return n; }
function line(p, t) { p.appendChild(make("p", t)); }
function suppliedResult(t) { return t; }
function documentLines(d) { return d.block_lines; }
function resultControls() {}
%s
function show(notice) {
  showDocument({status: 200, text: "{}",
    data: {scored: true, block_lines: ["block"], calibration_age: {notice: notice}}}, null);
  return root.kids.map(function (n) { return [n.textContent, n.className, n.attrs]; });
}
console.log(JSON.stringify([show(%s), show(null)]));
"""


class TestSeatScorerNotice(unittest.TestCase):
    SRC = (STATIC / "seats.js").read_text(encoding="utf-8")

    def test_no_call_passes_a_class_the_helper_drops(self):
        self.assertIn("function make(tag, text) {", self.SRC)
        self.assertNotRegex(self.SRC, r'make\("\w+", [\w.]+, ')

    def test_level_notice_box_has_the_notice_class(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<div id="seatCalibrationNotice" class="calibration-age-notice"', html)
        self.assertIn('noticeBox.className = "calibration-age-notice freshness-stale";', self.SRC)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_result_notice_keeps_its_class_and_words_without_a_second_live_region(self):
        code = (self.SRC[self.SRC.index("  function make("):self.SRC.index("  function empty(")]
                + self.SRC[self.SRC.index("  function showDocument("):self.SRC.index("  function readRatings(")])
        words = "Notice: calibration pack x was created 2026-12-22, 101 days ago (older than 100 days)."
        out = subprocess.run(["node", "-e", RESULT_HARNESS % (code, json.dumps(words))],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        aged, fresh = json.loads(out.stdout)
        self.assertEqual([row[0] for row in aged], [words, "block", "copy"])
        self.assertIn("calibration-age-notice", aged[0][1].split())
        self.assertNotIn("role", aged[0][2], "the result box is already a polite live region")
        self.assertEqual([row[0] for row in fresh], ["block", "copy"])


if __name__ == "__main__":
    unittest.main()
