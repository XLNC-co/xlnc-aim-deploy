"""Regenerate the recorded example outputs for the DeepEval and promptfoo add-ons, offline.

    PYTHONDONTWRITEBYTECODE=1 python3 -B examples/regenerate_example_outputs.py

Uses the recorded example ratings in examples/deepeval and examples/promptfoo/orders and the existing
seat scorer. No key, no judge call, no network. When promptfoo (Node.js) is on PATH, or PROMPTFOO_BIN
names its executable, the promptfoo example is run too; otherwise the assertion is called directly and
the output says so. The outputs are example output, not a calibration.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "YES"
os.environ["PROMPTFOO_DISABLE_TELEMETRY"] = "1"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aim_deepeval import AimMhcMetric, AimNotScored  # noqa: E402
import aim_promptfoo.assert_aim as promptfoo_assertion  # noqa: E402

HEAD = "example output"
NOTE = ("example output. Made offline from recorded example ratings with the existing seat scorer. "
        "Not a calibration. COMMUNITY / UNSIGNED. Not a credential.")
THRESHOLD = -1.0


class ExampleCase:
    def __init__(self, actual_output):
        self.input = "recorded example ratings"
        self.actual_output = actual_output
        self.metadata = None


def deepeval_output():
    lines = [HEAD, NOTE, "", "DeepEval add-on: aim_deepeval.AimMhcMetric, example threshold -1.0 (not a pass mark)."]
    metric = AimMhcMetric(threshold=THRESHOLD)
    folder = ROOT / "examples" / "deepeval"
    metric.measure(ExampleCase((folder / "order_l10.json").read_text(encoding="utf-8")))
    lines += [
        "",
        "order_l10.json (recorded example ratings):",
        "  score (location, logits): %r" % metric.score,
        "  standard error: %r" % metric.standard_error,
        "  is_successful (at or above your threshold): %r" % metric.is_successful(),
        "  reason: " + metric.reason,
    ]
    try:
        metric.measure(ExampleCase((folder / "order_refused.json").read_text(encoding="utf-8")))
        lines.append("  order_refused.json: unexpected score %r" % metric.score)
    except AimNotScored as exc:
        lines += [
            "",
            "order_refused.json (the scorer refuses it):",
            "  raised: AimNotScored",
            "  score: %r (never a number)" % metric.score,
            "  error: " + str(metric.error),
            "  is_successful: %r" % metric.is_successful(),
        ]
    return "\n".join(lines) + "\n"


def promptfoo_output():
    lines = [HEAD, NOTE, "", "promptfoo add-on: aim_promptfoo/assert_aim.py, example threshold -1.0 (not a pass mark)."]
    folder = ROOT / "examples" / "promptfoo"
    binary = os.environ.get("PROMPTFOO_BIN") or shutil.which("promptfoo")
    if binary:
        out = folder / "promptfoo_results.json"
        env = dict(os.environ, PROMPTFOO_DISABLE_TELEMETRY="1")
        subprocess.run([binary, "eval", "-c", "promptfooconfig.yaml", "--no-cache", "-o", str(out)],
                       cwd=str(folder), env=env, capture_output=True, text=True)
        data = json.loads(out.read_text(encoding="utf-8"))
        out.unlink()
        lines.append("Run with promptfoo eval.")
        for row in data["results"]["results"]:
            grading = row.get("gradingResult") or {}
            comps = grading.get("componentResults") or [{}]
            lines += [
                "",
                "test: " + str((row.get("testCase") or {}).get("description")),
                "  success: %r  score: %r" % (row.get("success"), row.get("score")),
                "  reason: " + str(comps[0].get("reason")).splitlines()[0],
            ]
            if row.get("error"):
                lines.append("  error: " + str(row.get("error")).splitlines()[0])
        lines += [
            "",
            "Note: when the assertion raises on a refusal, promptfoo 0.128.0 stores the row as a failed",
            "assertion with score 0 and puts the exception text in the error field. That stored 0 is",
            "promptfoo's record of the exception, not an AIM Deploy location. A refusal is not scored.",
        ]
    else:
        lines.append("promptfoo (Node.js) was not found; the assertion was called directly.")
        for name in ("order_l10.json", "order_refused.json"):
            order = (folder / "orders" / name).read_text(encoding="utf-8")
            lines += ["", name + ":"]
            try:
                result = promptfoo_assertion.get_assert(order, {"config": {"threshold": THRESHOLD}})
                lines += ["  " + json.dumps({k: result[k] for k in ("pass", "score", "reason", "namedScores")}, sort_keys=True)]
            except AimNotScored as exc:
                lines += ["  raised: AimNotScored: " + str(exc), "  no score returned (never a number)"]
    return "\n".join(lines) + "\n"


def main():
    for tool, render in (("deepeval", deepeval_output), ("promptfoo", promptfoo_output)):
        folder = ROOT / "examples" / tool
        saved = (folder / (tool + "_live_example_output.txt")).read_text(encoding="utf-8")
        # The saved live result is copied as recorded; regenerating makes no judge calls.
        text = saved + "\n" + render()
        (folder / "example_output.txt").write_text(text, encoding="utf-8")
    print("wrote examples/deepeval/example_output.txt and examples/promptfoo/example_output.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
