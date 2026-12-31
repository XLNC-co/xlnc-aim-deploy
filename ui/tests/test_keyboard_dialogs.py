# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Keyboard and dialog rules of the page (WCAG 2.2 AA).

No browser: the page source is read, and the shared helpers run in node against a small stand-in page.
"""
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_age_notice_style as STYLE  # noqa: E402
import test_performer_measure_ui as PM  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "static"
BACKGROUND = ("topbar", "workbenchMain", "pageFooter")
VOID = {"meta", "link", "input", "br", "hr", "img", "path", "line", "circle", "ellipse", "polygon", "rect"}

# The shared page stand-in, with the parts of focus the browser owns.
PAGE = PM.DOM + r"""
document.body = root;
document.activeElement = root;
document.addEventListener = (name, fn) => { document.key = fn; };
const window = { scrollTo() {} };
function shut(n) { for (; n; n = n.parentNode) { if (n.hidden || n.getAttribute('inert') !== null) return true; } return false; }
function attached(n) { for (; n; n = n.parentNode) { if (n === root) return true; } return false; }
Node.prototype.focus = function () { if (attached(this) && !this.disabled && !shut(this)) document.activeElement = this; };
Node.prototype.contains = function (n) { return this.all().includes(n); };
Node.prototype.click = function () { (this.listeners.click || []).forEach(f => f.call(this)); };
function at() { return document.activeElement.id; }
"""


class Tree(HTMLParser):
    """The ids that enclose each element, and the order in which the ids appear."""

    def __init__(self, text):
        super().__init__()
        self.open, self.parents, self.order = [], {}, []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        name = dict(attrs).get("id")
        if name:
            self.parents[name] = [i for _, i in self.open if i]
            self.order.append(name)
        if tag not in VOID:
            self.open.append((tag, name))

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        while self.open and self.open.pop()[0] != tag:
            pass


class Page(PM.TestPerformerMeasureUi):
    def setUp(self):
        self.js = (STATIC / "app.js").read_text(encoding="utf-8")
        self.help = (STATIC / "help.js").read_text(encoding="utf-8")
        self.html = (STATIC / "index.html").read_text(encoding="utf-8")

    def handler(self, element):
        start = self.js.index('  byId("%s").addEventListener("click"' % element)
        return self.js[start:self.js.index("\n  });", start) + 6]

    def dialog_helper(self):
        start = self.js.index("  var DIALOG_BACKGROUND")
        end = "  window.aimDialog = { open: openDialog, close: closeDialog };\n"
        return self.js[start:self.js.index(end, start) + len(end)]


class TestDialogs(Page):
    def test_both_dialogs_sit_outside_the_parts_that_go_inert(self):
        tree = Tree(self.html)
        for name in ("helpDrawer", "helpDrawerBackdrop", "packImportOverlay"):
            self.assertEqual(tree.parents[name], [], name)
        for name in BACKGROUND:
            self.assertIn(name, tree.parents)
        self.assertEqual(self.html.count('aria-modal="true"'), 2)

    def test_the_paid_update_terms_stay_inside_the_sheet_as_a_native_disclosure(self):
        self.assertIn("packImportOverlay", Tree(self.html).parents["packSheetCalibrationUpdates"])
        self.assertRegex(self.html, r'<details id="packSheetCalibrationUpdates" class="help-copy">\s*'
                                    r"<summary>Free annual snapshot and paid calibration updates</summary>")

    def test_no_hand_written_tab_trap_is_left(self):
        for name, src in (("app.js", self.js), ("help.js", self.help)):
            self.assertNotIn('"Tab"', src, name)
            self.assertNotIn("focusables", src, name)
            self.assertNotIn("shiftKey", src, name)

    def test_open_makes_the_background_inert_and_close_clears_it_before_focus_returns(self):
        self.node(PAGE + "".join("add('%s');\n" % name for name in BACKGROUND) + r"""
const opener = new Node('button'); opener.id = 'opener'; byId('topbar').appendChild(opener);
const heading = new Node('h1'); heading.id = 'heading'; byId('workbenchMain').appendChild(heading);
const sheet = add('sheet'); sheet.hidden = true;
const first = new Node('button'); first.id = 'first'; sheet.appendChild(first);
function viewHeading() { return heading; }
""" + self.extract("focusView") + self.dialog_helper() + r"""
const inert = () => ['topbar', 'workbenchMain', 'pageFooter'].map(id => byId(id).getAttribute('inert') !== null);
let closed = 0;
function close() { closed += 1; window.aimDialog.close(sheet); }
function press(key) { let stopped = false; document.key({ key: key, preventDefault() { stopped = true; } }); return stopped; }

opener.focus();
window.aimDialog.open(sheet, first, close);
assert.deepStrictEqual(inert(), [true, true, true]);
assert.strictEqual(sheet.hidden, false);
assert.strictEqual(at(), 'first');
assert.strictEqual(press('Tab'), false, 'Tab is left to the browser');
assert.strictEqual(press('Escape'), true);
assert.strictEqual(closed, 1);
assert.deepStrictEqual(inert(), [false, false, false]);
assert.strictEqual(sheet.hidden, true);
assert.strictEqual(at(), 'opener');
assert.strictEqual(press('Escape'), false, 'nothing is open');

window.aimDialog.open(sheet, first, close);
opener.disabled = true;
close();
assert.strictEqual(at(), 'heading', 'the opener is gone, so focus goes to the view');
""")

    def test_help_and_pack_sheet_share_the_helper_and_show_a_backdrop(self):
        opened, closed = PM.js_function(self.help, "openDrawer"), PM.js_function(self.help, "closeDrawer")
        self.assertIn('dialog.open(drawer, byId("helpDrawerClose"), closeDrawer);', opened)
        self.assertIn('byId("helpDrawerBackdrop").hidden = false;', opened)
        self.assertIn("dialog.close(drawer);", closed)
        self.assertIn('byId("helpDrawerBackdrop").hidden = true;', closed)
        self.assertIn("var dialog = window.aimDialog;", self.help)
        self.assertIn('openDialog(byId("packImportOverlay"), byId("packSheetClose"), closePackSheet);',
                      PM.js_function(self.js, "openPackSheet"))
        self.assertIn('closeDialog(byId("packImportOverlay"));', PM.js_function(self.js, "closePackSheet"))
        backdrop = [body for heads, body in STYLE.rules(STYLE.CSS) if ".help-drawer-backdrop" in heads]
        self.assertEqual((backdrop[0]["position"], backdrop[0]["inset"]), ("fixed", "0"))


class TestFocus(Page):
    def test_every_change_of_view_or_step_moves_focus_to_a_heading(self):
        self.assertIn("if (!keepFocus) { focusView(viewHeading()); }", PM.js_function(self.js, "setView"))
        go = PM.js_function(self.js, "go")
        compare, measure = go.split("return;", 1)
        self.assertIn("focusView(stepHeading());", compare)
        self.assertIn("focusView(stepHeading());", measure)
        run = PM.js_function(self.js, "runComparison")
        self.assertIn("focusView(stepHeading());", run[run.index("S.cmpStep = 2;"):run.index("}).catch(")])
        self.assertEqual(self.js.count("S.cmpStep = 2;"), 1)
        self.assertIn("focusView(stepHeading());", self.handler("jumpToCompareBtn"))
        self.assertIn('byId("cmpNewRunBtn").addEventListener("click", function () { go(0); });', self.js)

    def test_the_page_load_does_not_move_focus(self):
        first = PM.js_function(self.js, "openFirstView")
        self.assertEqual(re.findall(r"setView\([^)]*\)", first), ['setView("simulation", true)', 'setView("measure", true)'])

    def test_view_headings(self):
        self.node(PAGE + r"""
const S = { view: 'panel', measureMode: 'compare', cmpStep: 2, screen: 3 };
['h1', 'seatHeading', 'accessHeading'].forEach(id => add(id));
document.querySelector = sel => sel;
""" + self.extract("stepHeading", "viewHeading") + r"""
assert.strictEqual(viewHeading().id, 'h1');
S.view = 'seats'; assert.strictEqual(viewHeading().id, 'seatHeading');
S.view = 'access'; assert.strictEqual(viewHeading().id, 'accessHeading');
S.view = 'measure';
assert.strictEqual(viewHeading(), '#compareFlow .compare-screen[data-cmp-step="2"] h1');
S.measureMode = 'standard';
assert.strictEqual(viewHeading(), '#standardFlow .screen[data-screen="3"] h1');
""")

    def test_back_returns_focus_to_the_control_that_opened_the_view(self):
        self.node(PAGE + r"""
const S = { viewOpener: null };
const heading = add('heading'), link = add('link');
function setView(name) { S.view = name; heading.focus(); }
""" + self.extract("openView", "closeView") + r"""
openView('seats', link);
assert.deepStrictEqual([S.view, at()], ['seats', 'heading']);
closeView();
assert.deepStrictEqual([S.view, at()], ['measure', 'link']);
setView('seats'); closeView();
assert.strictEqual(at(), 'heading');
""")
        for back in ("panelBackBtn", "seatBackBtn"):
            self.assertIn('byId("%s").addEventListener("click", closeView);' % back, self.js)
        for opener, view in (("inspectPanelBtn", "panel"), ("openSeatScorerLink", "seats")):
            self.assertIn('byId("%s").addEventListener("click", function () { openView("%s", this); });' % (opener, view),
                          self.js)

    def test_a_redraw_keeps_focus_on_the_matching_control(self):
        self.node(PAGE + self.extract("redrawKeepingFocus") + r"""
const box = add('box'), other = add('other');
let names = ['a', 'b'];
function draw() {
  empty(box);
  names.forEach(n => { const b = make('button'); b.id = n; b.setAttribute('data-focus-else', 'top'); box.appendChild(b); });
  const top = make('button'); top.id = 'top'; box.appendChild(top);
}
draw();
const before = byId('b'); before.focus();
redrawKeepingFocus(box, draw);
assert.strictEqual(at(), 'b');
assert.notStrictEqual(document.activeElement, before, 'the list was rebuilt');
names = ['a'];
redrawKeepingFocus(box, draw);
assert.strictEqual(at(), 'top', 'the control is gone, so its neighbor takes focus');
other.focus();
redrawKeepingFocus(box, draw);
assert.strictEqual(at(), 'other', 'focus outside the list is left alone');
""")
        for outer, inner, key in (("drawJudges", "drawJudgeGrid", 'sw.id = "judgeSwitch:" + row.identity;'),
                                  ("drawLevels", "drawLevelGrid", 'btn.id = "level:" + lv.id;'),
                                  ("renderScaleSwitcher", "drawScaleList", 'useBtn.id = "packUse:" + pk.pack_id;'),
                                  ("renderCompareModels", "drawCompareModels", 'addSampleBtn.id = "cmpAddSample:" + mIdx;')):
            self.assertIn("redrawKeepingFocus(", PM.js_function(self.js, outer), outer)
            self.assertIn(key, PM.js_function(self.js, inner), inner)

    def test_a_run_moves_focus_to_stop_and_a_failed_run_gives_it_back(self):
        self.node(PAGE + r"""
['runBtn', 'stopRunLabel', 'elsewhere'].forEach(id => add(id));
function syncPackSwitch() {}
const bar = add('runStopBar'); bar.hidden = true;
const stop = new Node('button'); stop.id = 'stopRunBtn'; bar.appendChild(stop);
""" + self.extract("moveFocus", "holdButton", "setRunStopState") + r"""
byId('runBtn').focus();
setRunStopState(true);
assert.strictEqual(at(), 'stopRunBtn');
byId('elsewhere').focus();
setRunStopState(true);
assert.strictEqual(at(), 'elsewhere', 'a later poll does not take focus');
stop.focus();
holdButton(stop, true);
assert.strictEqual(stop.getAttribute('aria-disabled'), 'true');
setRunStopState(false);
assert.strictEqual(stop.getAttribute('aria-disabled'), null);
moveFocus(['stopRunBtn', 'cancelBtn'], 'runBtn');
assert.strictEqual(at(), 'runBtn');
""")
        self.assertIn('moveFocus(["stopRunBtn", "cancelBtn"], "runBtn");', PM.js_function(self.js, "poll"))
        run = PM.js_function(self.js, "runComparison")
        self.assertIn('moveFocus(["cmpRunBtn"], "cmpStopRunBtn");', run)
        self.assertIn('moveFocus(["cmpStopRunBtn"], "cmpRunBtn");', run[run.index("}).catch("):])

    def test_a_stop_button_keeps_focus_and_works_once(self):
        for body in (PM.js_function(self.js, "cancelCurrentRun"), self.handler("cmpStopRunBtn"),
                     self.handler("activeStopBtn")):
            self.assertIn("isHeld(", body)
            self.assertRegex(body, r"holdButton\(.*, true\);")
            self.assertNotIn("disabled = true", body)


class TestSteps(Page):
    PAGE_S = PAGE + r"""
const S = { measureMode: 'standard', screen: 2, cmpStep: 0, report: null, cmpResults: null };
const went = [];
let sample = false, inputs = false;
function go(n) { went.push(n); }
function sampleReady() { return sample; }
function compareInputsReady() { return inputs; }
"""

    def test_reachable_steps_are_buttons_and_the_rest_is_text(self):
        self.node(self.PAGE_S + self.extract("stepReachable", "goToStep", "drawStep") + r"""
const lis = [0, 1, 2].map(() => { const li = make('li'); root.appendChild(li); return li; });
const draw = active => lis.forEach((li, i) => drawStep(li, i, 'Step ' + i, active));
const kinds = () => lis.map(li => li.querySelector('button') ? 'button' : 'text');
draw(0);
assert.deepStrictEqual(kinds(), ['button', 'text', 'text']);
assert.deepStrictEqual(lis.map(li => li.textContent), ['Step 0', 'Step 1', 'Step 2']);
assert.strictEqual(lis[0].querySelector('button').getAttribute('aria-current'), 'step');
sample = true; S.report = {}; draw(2);
assert.deepStrictEqual(kinds(), ['button', 'button', 'button']);
assert.deepStrictEqual(lis.map(li => li.querySelector('button').getAttribute('aria-current')), [null, null, 'step']);
assert.deepStrictEqual(lis.map(li => li.className), ['done', 'done', 'on']);
const kept = lis[0].querySelector('button'); draw(2);
assert.strictEqual(lis[0].querySelector('button'), kept, 'a redraw keeps the button, and so its focus');
lis.forEach(li => li.querySelector('button').click());
assert.deepStrictEqual(went, [2, 3, 4]);

S.measureMode = 'compare'; draw(0);
assert.deepStrictEqual(kinds(), ['button', 'text', 'text']);
inputs = true; S.cmpResults = {}; draw(2); went.length = 0;
lis.forEach(li => li.querySelector('button').click());
assert.deepStrictEqual(went, [0, 1, 2]);
inputs = false; S.cmpResults = null; draw(1);
assert.strictEqual(lis[1].getAttribute('aria-current'), 'step', 'a step shown as text still says where the user is');
""")

    def test_no_click_handler_sits_on_a_list_item(self):
        self.assertNotIn("li.addEventListener(", self.js)
        self.assertNotIn("cursor", [k for heads, body in STYLE.rules(STYLE.CSS) if heads == ["#steps li"] for k in body])

    def test_back_works_on_the_result_screen(self):
        self.assertIn('byId("back").disabled = S.screen <= 2;', PM.js_function(self.js, "refresh"))


class TestControlBorder(unittest.TestCase):
    TOKEN = "var(--control-border)"

    def test_contrast_is_at_least_3_to_1_in_both_themes(self):
        for name, theme in STYLE.tokens().items():
            for surface in ("--surface", "--surface-sunken", "--canvas"):
                ratio = STYLE.contrast(STYLE.rgb(self.TOKEN, theme), STYLE.rgb("var(%s)" % surface, theme))
                self.assertGreaterEqual(ratio, 3.0, "%s on %s" % (name, surface))

    def test_controls_use_the_token(self):
        rules = STYLE.rules(STYLE.ALL_CSS)
        for selector, prop in (('input[type="text"]', "border"), ('input[type="password"]', "border"), ("textarea", "border"),
                               ("select", "border"), (".pack-drop-zone", "border"), ("button.choice::before", "border"),
                               ('.judge-enable-switch[aria-checked="false"]', "border-color"),
                               (".judge-enable-knob", "background")):
            found = [body[prop] for heads, body in rules if selector in heads and prop in body]
            self.assertEqual(len(found), 1, selector)
            self.assertIn(self.TOKEN, found[0], selector)


# Keep only the tests named in these class bodies, so the performer tests do not run again.
for _case in (Page, TestDialogs, TestFocus, TestSteps):
    for _name in dir(PM.TestPerformerMeasureUi):
        if _name.startswith("test"):
            setattr(_case, _name, None)
del _case


if __name__ == "__main__":
    unittest.main()
