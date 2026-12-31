# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline UI and API tests for Domain DIF filtering."""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub
from aim.deploy import passive_runtime_bank as runtime
from aimui.adapter import MockProvider
from aimui.server import App

FIELDS = ("domain_mode", "domain_detected", "domain_active", "items_active", "items_routed_around")
SAMPLES = {
    "general": "Summarize the meeting and compare the two proposals.",
    "banking_model_risk": "The bank reviews credit risk and capital adequacy during its annual stress test.",
    "clinical_protocols": "The physician checks the patient's symptoms and adjusts the medication dosage.",
    "multi_agent_rfcs": "This RFC describes a multi-agent orchestrator that coordinates tool calling.",
    "robotics_control": "The robot uses lidar and inverse kinematics to move its gripper.",
}
COUNTS = {
    "general": (19, 5),
    "banking_model_risk": (21, 3),
    "clinical_protocols": (21, 3),
    "multi_agent_rfcs": (20, 4),
    "robotics_control": (21, 3),
}


def js_function(src, name):
    start = src.index("  function " + name + "(")
    end = src.index("\n  }\n", start)
    return src[start:end + 4]


DOM = r"""
const assert = require('assert');
class Node {
 constructor(tag) {
   this.tagName=tag; this.children=[]; this.parentNode=null; this.attrs={};
   this.listeners={}; this._text=''; this.hidden=false; this.value=''; this.id=''; this.className='';
 }
 get nextSibling() {
   if(!this.parentNode) return null;
   const a=this.parentNode.children; return a[a.indexOf(this)+1] || null;
 }
 get firstChild(){return this.children[0] || null;}
 appendChild(c){
   if(c.parentNode)c.parentNode.removeChild(c);
   this.children.push(c);c.parentNode=this;return c;
 }
 removeChild(c){this.children.splice(this.children.indexOf(c),1);c.parentNode=null;return c;}
 insertBefore(c,ref){
   if(!ref)return this.appendChild(c);
   if(c.parentNode)c.parentNode.removeChild(c);
   this.children.splice(this.children.indexOf(ref),0,c);c.parentNode=this;return c;
 }
 replaceChild(c,old){this.insertBefore(c,old);this.removeChild(old);return old;}
 setAttribute(k,v){this.attrs[k]=String(v);}
 getAttribute(k){return Object.prototype.hasOwnProperty.call(this.attrs,k)?this.attrs[k]:null;}
 removeAttribute(k){delete this.attrs[k];}
 addEventListener(k,f){(this.listeners[k]||(this.listeners[k]=[])).push(f);}
 dispatch(k){(this.listeners[k]||[]).forEach(f=>f.call(this,{target:this}));}
 focus(){document.activeElement=this;}
 set textContent(v){this.children.forEach(c=>c.parentNode=null);this.children=[];this._text=String(v);}
 get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
 all(){return [this].concat(...this.children.map(c=>c.all()));}
}
const root=new Node('root');
const document={
 activeElement:null,
 createElement(tag){return new Node(tag);},
 createTextNode(t){const n=new Node('#text');n._text=String(t);return n;},
 getElementById(id){return root.all().find(n=>n.id===id)||null;},
 querySelectorAll(){return [];}
};
function add(id,tag,parent){const n=new Node(tag||'div');n.id=id;(parent||root).appendChild(n);return n;}
const single=add('singleSampleBox');
add('ratedText','textarea',single);
const dif=add('domainDif','div',single);
const row=add('difRow','div',dif);
add('domainSelect','select',row);
add('domainDetected','span',row);
add('domainManual','span',row);
add('domainReset','button',row);
const counts=add('domainDifCounts','span',row);
add('domainDifSummary','span',counts);
const portfolio=add('portfolioSampleBox');
add('portfolioPaste','textarea',portfolio);
['reads','cmpReads','readsNote','reviewSummary','contextList','runMsg','runBtn','standardName','passiveBankMeta','autoPanelNote'].forEach(id=>add(id));
function byId(id){return document.getElementById(id);}
function make(tag,text,cls){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined&&text!==null)n.textContent=String(text);return n;}
function empty(n){if(n)n.textContent='';return n;}
const S={cfg:CFG,live:true,level:'L10',screen:2,measureMode:'standard',sampleMode:'single',picked:[],panelSeats:[],packsApiAvailable:false,report:null};
function portfolioSampleCount(){return collectPortfolioTexts().length;}
function formatPackLabel(x){return x||'Cal-2027.01 r5';}
function getScaleDisplay(){return {fullName:'MHC',shortName:'MHC'};}
function connectedProviderList(){return [];}
function stoppingSummaryText(){return 'Scale certainty';}
function validateCostInput(){return true;}
function validateTimeInput(){return true;}
function updateCostEstimate(){}
function hasAnyLiveKey(){return true;}
"""


class TestDomainDifUi(unittest.TestCase):
    def setUp(self):
        self.js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    def app(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        return app, lv

    def node(self, body, cfg=None):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        if cfg is None:
            cfg = App(provider=MockProvider(), environ={}).config()
        start = self.js.index("  /* Domain DIF filtering for the Passive MHC v3.0 bank */")
        end = self.js.index("  function updateContextRail() {")
        script = DOM.replace("CFG", json.dumps(cfg))
        script += "\nconst SAMPLES=" + json.dumps(SAMPLES) + ";\n"
        script += "\nconst COUNTS=" + json.dumps(COUNTS) + ";\n"
        script += "\n".join(js_function(self.js, name) for name in (
            "isPortfolioMode", "splitPortfolioPaste", "collectPortfolioTexts",
            "positiveCount", "readsDimensions", "readsMax", "applyReadsCap", "updateReadsNote",
            "certaintyOff", "fixedJudgeCount", "fixedCallsText", "upToReadsText", "judgeCountsText",
            "packSummaryInfo", "poolItemSuffix", "judgeCountText", "packSummaryLine",
            "updatePackSummaryDisplays", "updateContextRail", "drawReview",
        ))
        script += "\n" + self.js[start:end] + "\n" + body
        result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_frontend_detection_and_dynamic_reads_for_all_domains(self):
        self.node(r"""
updateContextRail();
assert.strictEqual(byId('domainDif').hidden,false);
assert.strictEqual(byId('domainSelect').value,'auto');
assert.strictEqual(byId('domainDetected').hidden,true);
assert.strictEqual(byId('reads').value,'418');
for (const domain of Object.keys(SAMPLES)) {
 byId('ratedText').value=SAMPLES[domain];
 updateContextRail();
 const d=difCurrent();
 const [m,n]=COUNTS[domain];
 assert.strictEqual(d.domain_mode,'auto');
 assert.strictEqual(d.domain_detected,domain);
 assert.strictEqual(d.domain_active,domain);
 assert.deepStrictEqual(d.items_active,S.cfg.domain_filter.breakdowns[domain].items_active);
 assert.strictEqual(d.items_active.length,m);
 assert.strictEqual(d.items_routed_around.length,n);
 assert.strictEqual(byId('domainDetected').textContent,'Detected: '+difLabel(domain));
 assert.strictEqual(byId('reads').value,String(m*22));
 assert.strictEqual(byId('reads').getAttribute('max'),String(m*22));
 assert.ok(byId('readsNote').textContent.includes(m+' active items x 22 judges = '+(m*22)));
 assert.ok(packSummaryLine('L10').includes(m+' items (Passive v3.0)'));
 const expected=domain==='general'
   ? 'Using 19 of 24 items · 5 routed around (domain not specified)'
   : 'Using '+m+' of 24 items · '+n+' routed around for Domain DIF';
 assert.strictEqual(byId('domainDifSummary').textContent,expected);
 drawReview();
 for(const id of ['reviewSummary','contextList']){
   const text=byId(id).textContent;
   assert.ok(text.includes('Domain DIF'),id);
   assert.ok(text.includes(difLabel(domain)+' (auto) · '+m+' used, '+n+' routed around'),text);
 }
 const breakdown=byId('difBreakdown-sample').textContent;
 assert.ok(breakdown.includes('v3.0 Passive MHC Bank · 24 calibrated items'));
 assert.ok(breakdown.indexOf('Routed around ('+n+')')<breakdown.indexOf('Active items ('+m+')'));
 assert.ok(breakdown.includes('Core items (19 unconditional)'));
 assert.ok(breakdown.includes('Conditional items ('+(m-19)+' active)'));
 assert.ok(breakdown.includes('Used'));
 d.items_routed_around.forEach(item=>{
   assert.ok(breakdown.includes(item.id+' · Routed around · '+item.reason));
 });
}
const zero=JSON.parse(JSON.stringify(difCurrent()));
zero.domain_active='clinical_protocols';
zero.items_active=zero.items_active.concat(zero.items_routed_around.map(x=>({id:x.id,tier:x.tier})));
zero.items_routed_around=[];
assert.strictEqual(difSummary(zero),'Using all 24 items (19 core, 5 conditional) · 0 routed around');
assert.ok(difBreakdown(zero).textContent.includes('No items routed around. All 5 conditional items are active.'));
for(const text of ['', 'patient patient', 'patient symptoms robot lidar', 'A roboticist described embankments.']){
 assert.strictEqual(difDetect(text,S.cfg.domain_filter.detector),'general');
}
""")

    def test_manual_override_reset_and_disclosures(self):
        self.node(r"""
byId('ratedText').value=SAMPLES.clinical_protocols;
updateContextRail();
const select=byId('domainSelect');
for(const domain of Object.keys(COUNTS)){
 select.value=domain;select.dispatch('change');
 const [m,n]=COUNTS[domain];
 assert.strictEqual(difCurrent().domain_mode,'manual');
 assert.strictEqual(difCurrent().domain_active,domain);
 assert.strictEqual(difCurrent().domain_detected,'clinical_protocols');
 assert.strictEqual(byId('domainManual').hidden,false);
 assert.strictEqual(byId('domainReset').hidden,false);
 assert.strictEqual(byId('domainDetected').hidden,true);
 assert.strictEqual(select.getAttribute('title'),domain);
 assert.strictEqual(byId('reads').value,String(m*22));
 assert.ok(byId('contextList').textContent.includes(difLabel(domain)+' (manual) · '+m+' used, '+n+' routed around'));
}
select.value='general';select.dispatch('change');
byId('ratedText').value=SAMPLES.robotics_control;
updateContextRail();
assert.strictEqual(difCurrent().domain_active,'general');
byId('domainReset').dispatch('click');
assert.strictEqual(select.value,'auto');
assert.strictEqual(difCurrent().domain_mode,'auto');
assert.strictEqual(difCurrent().domain_active,'robotics_control');
assert.strictEqual(byId('domainManual').hidden,true);
assert.strictEqual(byId('domainReset').hidden,true);
assert.strictEqual(byId('reads').value,'462');
assert.strictEqual(document.activeElement,select);

drawReview();
for(const where of ['sample','review','context']){
 const region=byId('difBreakdown-'+where);
 const button=root.all().find(n=>n.getAttribute('aria-controls')==='difBreakdown-'+where);
 assert.ok(button,where);
 assert.strictEqual(region.hidden,true);
 assert.strictEqual(button.getAttribute('aria-expanded'),'false');
 button.dispatch('click');
 assert.strictEqual(region.hidden,false);
 assert.strictEqual(button.getAttribute('aria-expanded'),'true');
 updateContextRail();
 const again=root.all().find(n=>n.getAttribute('aria-controls')==='difBreakdown-'+where);
 assert.strictEqual(again.getAttribute('aria-expanded'),'true');
 again.dispatch('click');
 assert.strictEqual(byId('difBreakdown-'+where).hidden,true);
 assert.strictEqual(again.getAttribute('aria-expanded'),'false');
}

byId('reads').value='1000';
byId('reads').setAttribute('data-reads-manual','1');
select.value='general';select.dispatch('change');
assert.strictEqual(byId('reads').value,'418');

byId('reads').removeAttribute('data-reads-manual');
S.sampleMode='portfolio';
byId('portfolioPaste').value=SAMPLES.clinical_protocols+'\n---\n'+SAMPLES.clinical_protocols;
byId('domainReset').dispatch('click');
assert.strictEqual(byId('domainDif').parentNode,portfolio);
assert.strictEqual(difCurrent().domain_active,'clinical_protocols');
assert.strictEqual(byId('reads').value,String(21*22*2));
S.sampleMode='single';
updateContextRail();
assert.strictEqual(byId('domainDif').parentNode,single);

S.cfg.item_bank={present:true,bank_id:'mhc_canonical_items_v1',item_count:8,legacy:true};
S.cfg.domain_filter=null;
updateContextRail();
assert.strictEqual(byId('domainDif').hidden,true);
assert.ok(!byId('contextList').textContent.includes('Domain DIF'));
assert.strictEqual(readsMax(),176);
""")

    def test_api_audit_fields_for_auto_and_manual_domains(self):
        app, lv = self.app()
        cases = [("auto", domain, SAMPLES[domain]) for domain in SAMPLES]
        cases += [("manual", domain, SAMPLES["clinical_protocols"]) for domain in SAMPLES]
        for mode, domain, text in cases:
            with self.subTest(mode=mode, domain=domain):
                body = test_stub.good_run(reads=2, text=text, domain_mode=mode, domain=domain)
                st, run = lv.j("POST", "/api/run", body)
                self.assertEqual(st, 200, run)
                snap = lv.wait(run["job"])
                self.assertEqual(snap["status"], "done", snap)
                report = snap["report"]
                exported = json.loads(report["exports"]["json"])
                expected = runtime.domain_breakdown(domain)
                m, n = COUNTS[domain]
                self.assertEqual(run["domain_mode"], mode)
                self.assertEqual(run["domain_active"], domain)
                self.assertEqual(run["domain_detected"], runtime.detect_domain(text))
                self.assertEqual(run["items_active"], expected["items_active"])
                self.assertEqual(run["items_routed_around"], expected["items_routed_around"])
                for field in FIELDS:
                    self.assertEqual(snap[field], run[field])
                    self.assertEqual(report[field], run[field])
                    self.assertEqual(exported[field], run[field])
                    for kind in ("text", "markdown", "html"):
                        self.assertIn(field, report["exports"][kind])
                job = app.jobs.get(run["job"])
                self.assertEqual(job.reads_cap, m * 22)
                self.assertEqual(report["item_count"], m)
                self.assertEqual(report["max_usable_reads"], m * 22)
                active = {row["id"] for row in run["items_active"]}
                self.assertTrue(all(read.get("item_id") in active for read in job.item_reads))

    def test_api_recomputes_auto_and_rejects_invalid_domains(self):
        app, lv = self.app()
        st, run = lv.j("POST", "/api/run", test_stub.good_run(
            reads=2, text=SAMPLES["robotics_control"], domain_mode="auto", domain="clinical_protocols"))
        self.assertEqual(st, 200, run)
        self.assertEqual(run["domain_active"], "robotics_control")
        lv.wait(run["job"])
        st, run = lv.j("POST", "/api/run", test_stub.good_run(
            reads=2, text=SAMPLES["robotics_control"], domain_mode="manual", domain=""))
        self.assertEqual(st, 200, run)
        self.assertEqual(run["domain_active"], "general")
        lv.wait(run["job"])
        st, run = lv.j("POST", "/api/run", test_stub.good_run(
            reads=2, texts=[SAMPLES["clinical_protocols"], SAMPLES["clinical_protocols"]],
            domain_mode="auto", domain="general"))
        self.assertEqual(st, 200, run)
        self.assertEqual(run["domain_active"], "clinical_protocols")
        lv.wait(run["job"])
        for extra in (
            {"domain_mode": "manual", "domain": "unknown"},
            {"domain_mode": "invalid", "domain": "general"},
            {"domain_mode": None, "domain": "general"},
            {"domain_mode": ["auto"], "domain": "general"},
        ):
            st, _ = lv.j("POST", "/api/run", test_stub.good_run(reads=2, **extra))
            self.assertEqual(st, 400, extra)

    def test_live_start_resolves_domain_and_returns_audit(self):
        from types import SimpleNamespace
        from test_live_failover import PACK
        app, _ = self.app()
        captured = {}

        def start(**kwargs):
            captured.update(kwargs)
            return SimpleNamespace(id="test-live-job", run_id="test-run-id", domain_audit=kwargs.get("domain_audit"))

        for mode, domain in (("auto", "clinical_protocols"), ("manual", "general")):
            with self.subTest(mode=mode), mock.patch.object(app.jobs, "start", side_effect=start):
                body = {
                    "level": "L10", "pack": PACK, "text": SAMPLES["clinical_protocols"],
                    "reads": 10000, "domain_mode": mode, "domain": domain,
                }
                run = app._live_run(body)
                m, _n = COUNTS[domain]
                self.assertEqual((run["job"], run["run_id"]), ("test-live-job", "test-run-id"))
                self.assertEqual(run["domain_mode"], mode)
                self.assertEqual(run["domain_detected"], "clinical_protocols")
                self.assertEqual(run["domain_active"], domain)
                self.assertEqual(captured["item_bank"]["item_count"], m)
                self.assertEqual(captured["reads_cap"], m * 22)
                for field in FIELDS:
                    self.assertEqual(run[field], captured["domain_audit"][field])

    def test_results_audit_and_request_wiring(self):
        audit = {
            "domain_mode": "manual",
            "domain_detected": "clinical_protocols",
            "domain_active": "general",
            **runtime.domain_breakdown("general"),
        }
        self.node("const audit=" + json.dumps(audit) + r""";
const box=make('details');
difRenderAudit(box,audit);
for(const key of Object.keys(audit)){assert.ok(box.textContent.includes(key),key);}
assert.ok(box.textContent.includes('Conditional item held back (domain undetected)'));
S.screen=4;
S.report=Object.assign({item_bank_id:'mhc_passive_narrowband_v3'},audit);
byId('ratedText').value=SAMPLES.robotics_control;
updateContextRail();
assert.ok(byId('contextList').textContent.includes('General / undetected (manual) · 19 used, 5 routed around'));
""")
        self.assertIn("body.domain_mode = difRun.domain_mode;", self.js)
        self.assertIn("body.domain = difRun.domain_active;", self.js)
        self.assertIn("difRenderAudit(audit, r);", self.js)

    def test_markup_and_styles(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
        start = html.index('<div id="domainDif"')
        end = html.index('<div class="button-group">', start)
        markup = html[start:end]
        self.assertIn('<textarea id="ratedText"', html[html.rfind("<textarea", 0, start):start])
        self.assertIn("Domain (DIF filter)", markup)
        options = re.findall(r'<option value="([^"]+)" title="([^"]+)"[^>]*>([^<]+)</option>', markup)
        self.assertEqual(options, [
            ("auto", "auto", "Auto-detect"),
            ("general", "general", "General / undetected"),
            ("banking_model_risk", "banking_model_risk", "Banking Model Risk"),
            ("clinical_protocols", "clinical_protocols", "Clinical Protocols"),
            ("multi_agent_rfcs", "multi_agent_rfcs", "Multi-Agent RFCs"),
            ("robotics_control", "robotics_control", "Robotics Control"),
        ])
        self.assertNotIn("style=", markup)
        self.assertNotIn("\u2014", markup)
        start = self.js.index("  /* Domain DIF filtering for the Passive MHC v3.0 bank */")
        end = self.js.index("  function updateContextRail() {")
        self.assertNotIn("\u2014", self.js[start:end])
        styles = css[css.index("/* Domain DIF filtering */"):]
        self.assertNotIn("\u2014", styles)
        self.assertIn("min-height: 44px", styles)
        self.assertIn("tabular-nums", styles)
        self.assertEqual(set(re.findall(r"box-shadow:\s*([^;]+);", styles)), {"none"})


if __name__ == "__main__":
    unittest.main()
