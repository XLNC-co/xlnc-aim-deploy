# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Opt-in anonymous "first score completed" count. Off by default.

AIM Deploy asks once, plainly, whether it may send one anonymous count after the first score is completed on this
install. Nothing is sent unless the answer is yes. The count is one POST with the body
{"event": "first_score_completed", "version": "<AIM Deploy version>"} and nothing else: no install id, no text, no
scores, no keys, no model names, no host names. It is sent at most once per install, in the background, with a short
timeout, and a failure is silent and never changes a run.

The answer and the sent flag are kept in one local file, telemetry.json, in the AIM Deploy folder of the user
(~/.aim-deploy, or AIM_DEPLOY_HOME when that names a folder).

Switch it with: python3 -B -m aim.deploy.tools.telemetry on | off | status
Environment opt-outs, which always win: AIM_DEPLOY_TELEMETRY=0 and DO_NOT_TRACK=1.
Standard library only.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

EVENT = "first_score_completed"
# Placeholder. It is replaced with the real address only after the counting service is approved and deployed.
# While PLACEHOLDER is true, nothing is sent, even after a yes.
ENDPOINT = "https://ping.xlnc.co/v1/first-score"
PLACEHOLDER = True
TIMEOUT_SECONDS = 2.0
STATE_FILE = "telemetry.json"
HOME_ENV = "AIM_DEPLOY_HOME"
OPT_OUT_ENV = "AIM_DEPLOY_TELEMETRY"
MAX_ANSWER = 20

# Names that build and test systems set. Any of them set to anything but empty, 0 or false means no question and no send.
CI_ENV_NAMES = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "BUILDKITE", "CIRCLECI", "TRAVIS", "JENKINS_URL", "TEAMCITY_VERSION",
                "TF_BUILD", "APPVEYOR", "CODEBUILD_BUILD_ID", "BITBUCKET_BUILD_NUMBER", "DRONE", "CONTINUOUS_INTEGRATION")
_FALSE = ("", "0", "false", "no", "off")

PROMPT_LINES = (
    "AIM Deploy: optional anonymous count (off unless you say yes)",
    "May AIM Deploy send one anonymous count after the first score is completed on this install?",
    "If you say yes, it sends this once, and nothing else:",
    '  {"event": "first_score_completed", "version": "%s"}',
    "It sends no text, no scores, no keys, no model names and no install id.",
    "The receiving server keeps only a count per day and version. XLNC's counting server does not store your IP address.",
    "If you say no, nothing is sent. You can change this later with:",
    "  python3 -B -m aim.deploy.tools.telemetry on|off|status",
    "Send the anonymous count? Type yes to allow it. No is the default: pressing Enter, or any other answer, means no.",
    "Send the anonymous count? [y/N]: ",
)


def app_version() -> str:
    try:
        from aim.deploy._build import VERSION
        return str(VERSION)
    except Exception:
        return "unknown"


def payload() -> dict:
    """The only thing that is ever sent: exactly these two fields."""
    return {"event": EVENT, "version": app_version()}


def payload_bytes() -> bytes:
    return json.dumps(payload(), separators=(", ", ": "), ensure_ascii=True).encode("ascii")


# ---- local state ---------------------------------------------------------------------------------------------

def state_dir(environ=None) -> Path:
    env = os.environ if environ is None else environ
    named = (env.get(HOME_ENV) or "").strip()
    if named:
        return Path(named).expanduser()
    home = (env.get("HOME") or "").strip()
    return (Path(home) if home else Path.home()) / ".aim-deploy"


def state_path(environ=None) -> Path:
    return state_dir(environ) / STATE_FILE


def read_state(environ=None) -> dict:
    """{"consent": "yes"|"no"|None, "asked": bool, "sent": bool}. An unreadable file counts as no answer."""
    state = {"consent": None, "asked": False, "sent": False}
    try:
        raw = json.loads(state_path(environ).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if isinstance(raw, dict):
        if raw.get("consent") in ("yes", "no"):
            state["consent"] = raw["consent"]
        state["asked"] = raw.get("asked") is True
        state["sent"] = raw.get("sent") is True
    return state


def write_state(state: dict, environ=None) -> bool:
    try:
        folder = state_dir(environ)
        folder.mkdir(parents=True, exist_ok=True)
        path = state_path(environ)
        tmp = path.with_name(STATE_FILE + ".tmp")
        tmp.write_text(json.dumps({"consent": state.get("consent"), "asked": bool(state.get("asked")),
                                   "sent": bool(state.get("sent"))}, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


# ---- rules ---------------------------------------------------------------------------------------------------

def _set(env, name) -> bool:
    return (env.get(name) or "").strip().lower() not in _FALSE


def opt_out_reason(environ=None):
    """Why the environment forbids asking and sending, or None."""
    env = os.environ if environ is None else environ
    value = env.get(OPT_OUT_ENV)
    if value is not None and value.strip().lower() in ("0", "false", "no", "off"):
        return OPT_OUT_ENV + "=" + value.strip()
    dnt = env.get("DO_NOT_TRACK")
    if dnt is not None and dnt.strip().lower() not in _FALSE:
        return "DO_NOT_TRACK=" + dnt.strip()
    for name in CI_ENV_NAMES:
        if _set(env, name):
            return name + " is set"
    return None


def sending_allowed(environ=None) -> bool:
    if opt_out_reason(environ) is not None:
        return False
    state = read_state(environ)
    return state["consent"] == "yes" and not state["sent"]


# ---- sending -------------------------------------------------------------------------------------------------

def _post(url: str, body: bytes, timeout: float) -> None:
    """The one network call this module makes. Tests replace it."""
    import urllib.request
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        reply.read(0)


def _claim_send(environ=None) -> bool:
    """Mark the count as sent before sending, so it is tried at most once even if two runs finish together."""
    try:
        folder = state_dir(environ)
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(folder / (STATE_FILE + ".sent")), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except OSError:
        return False
    state = read_state(environ)
    state["sent"] = True
    write_state(state, environ)
    return True


def send_in_background(environ=None, sender=None):
    """Send the count once, in a thread, if consent is yes and it was not sent before. Never raises.

    Returns the thread, or None when nothing is sent. The caller may wait for it for at most TIMEOUT_SECONDS."""
    try:
        if PLACEHOLDER and sender is None:
            return None
        if not sending_allowed(environ):
            return None
        if not _claim_send(environ):
            return None
        body = payload_bytes()
        post = _post if sender is None else sender

        def run():
            try:
                post(ENDPOINT, body, TIMEOUT_SECONDS)
            except BaseException:
                pass  # silent: a failed count never changes a run

        thread = threading.Thread(target=run, name="aim-deploy-count", daemon=True)
        thread.start()
        return thread
    except Exception:
        return None


def note_score_completed(environ=None, sender=None, wait=True) -> None:
    """Call after a score is completed. Never raises, never changes the result, waits at most TIMEOUT_SECONDS."""
    try:
        thread = send_in_background(environ, sender)
        if thread is not None and wait:
            thread.join(TIMEOUT_SECONDS)
    except Exception:
        pass


# ---- the first-run question (command line) -------------------------------------------------------------------

# The local app starts its scoring child with only these names (ui/aimui/seats.py, CHILD_ENV_NAMES), plus
# PYTHONDONTWRITEBYTECODE. That child cannot see AIM_DEPLOY_TELEMETRY or DO_NOT_TRACK, so it never asks and never sends;
# the app itself counts a completed seat score.
_UI_CHILD_ENV_NAMES = frozenset(("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "HOME", "SYSTEMROOT", "AIM_PACKS_DIR",
                                 "PYTHONDONTWRITEBYTECODE"))


def _ui_child(environ=None) -> bool:
    """True when this score_order run is the local app's own scoring child."""
    env = os.environ if environ is None else environ
    try:
        if "--order" in sys.argv and "-" in sys.argv and set(env) <= _UI_CHILD_ENV_NAMES:
            return True
        if os.name == "posix" and Path("/proc/%d/cmdline" % os.getppid()).exists():
            cmd = Path("/proc/%d/cmdline" % os.getppid()).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        else:
            import subprocess
            cmd = subprocess.run(["ps", "-o", "command=", "-p", str(os.getppid())], capture_output=True,
                                 timeout=2).stdout.decode("utf-8", "replace")
        return "aimui" in cmd
    except Exception:
        return False


def _open_tty():
    """(reader, writer) of the terminal, or None when there is no terminal to ask on."""
    try:
        if not sys.stderr.isatty():
            return None
        if os.name == "posix":
            reader = open("/dev/tty", "r", encoding="utf-8", errors="replace")
            writer = open("/dev/tty", "w", encoding="utf-8", errors="replace")
            return reader, writer
        if sys.stdin.isatty():
            return sys.stdin, sys.stderr
    except Exception:
        return None
    return None


def ask_on_first_run(environ=None, tty=None) -> None:
    """Ask once, on a terminal, before the first score. Never raises. Anything but yes means no."""
    try:
        if opt_out_reason(environ) is not None:
            return
        state = read_state(environ)
        if state["asked"] or state["consent"] is not None:
            return
        pair = _open_tty() if tty is None else tty
        if pair is None:
            return  # not interactive: no question, and the answer stays no
        reader, writer = pair
        version = app_version()
        writer.write("\n".join(line % version if "%s" in line else line for line in PROMPT_LINES[:-1]) + "\n")
        writer.write(PROMPT_LINES[-1])
        writer.flush()
        answer = reader.readline(MAX_ANSWER + 1)
        yes = answer.strip().lower() in ("y", "yes")
        state["asked"] = True
        state["consent"] = "yes" if yes else "no"
        write_state(state, environ)
        writer.write("Thank you. The anonymous count is on. It will be sent once, after the first score.\n" if yes
                     else "The anonymous count stays off. Nothing will be sent.\n")
        writer.flush()
    except Exception:
        pass


def before_cli_score(environ=None) -> None:
    try:
        if _ui_child():
            return
        ask_on_first_run(environ)
    except Exception:
        pass


def after_cli_score(scored: bool, environ=None) -> None:
    try:
        if not scored or _ui_child():
            return
        note_score_completed(environ)
    except Exception:
        pass


# ---- the local app ------------------------------------------------------------------------------------------------

def ui_status(environ=None) -> dict:
    """What the local app needs to decide whether to show the question. Stays on this computer."""
    state = read_state(environ)
    reason = opt_out_reason(environ)
    return {
        "ask": reason is None and not state["asked"] and state["consent"] is None,
        "enabled": reason is None and state["consent"] == "yes",
        "answer": state["consent"],
        "sent": state["sent"],
        "kept_off_by": reason,
        "version": app_version(),
        "payload": payload(),
    }


def ui_answer(choice, environ=None) -> dict:
    """Record the answer from the local app's question or its setting. choice is "yes" or "no"."""
    if choice not in ("yes", "no"):
        raise ValueError("choice")
    state = read_state(environ)
    state["consent"] = choice
    state["asked"] = True
    if not write_state(state, environ):
        raise OSError("not written")
    return ui_status(environ)


def note_ui_score_completed(environ=None) -> None:
    """After a score is completed in the local app. Background only; never raises, never waits."""
    try:
        send_in_background(environ)
    except Exception:
        pass


# ---- the command: python3 -B -m aim.deploy.tools.telemetry on | off | status ---------------------------------

USAGE = """Usage: python3 -B -m aim.deploy.tools.telemetry on | off | status

  on       allow the one anonymous count after the first score is completed on this install
  off      do not send it (the default)
  status   show whether it is on or off, whether it was sent, and the local file that keeps the answer

When it is on, AIM Deploy sends this once, and nothing else:
  {"event": "first_score_completed", "version": "<AIM Deploy version>"}
It sends no text, no scores, no keys, no model names and no install id.
AIM_DEPLOY_TELEMETRY=0 or DO_NOT_TRACK=1 in the environment keeps it off, whatever the saved answer is.
See docs/PRIVACY.md.
"""


def status_lines(environ=None) -> list:
    state = read_state(environ)
    reason = opt_out_reason(environ)
    on = state["consent"] == "yes" and reason is None
    lines = ["Anonymous first-score count: " + ("on" if on else "off")]
    if state["consent"] is None:
        lines.append("Saved answer: none (off by default)")
    else:
        lines.append("Saved answer: " + state["consent"])
    if reason is not None:
        lines.append("Kept off by the environment: " + reason)
    lines.append("Sent: " + ("yes" if state["sent"] else "no"))
    lines.append("What is sent, once: " + payload_bytes().decode("ascii"))
    lines.append("Address: " + ENDPOINT + (" (placeholder: nothing is sent until the counting service is deployed)"
                                           if PLACEHOLDER else ""))
    lines.append("Local file: " + str(state_path(environ)))
    return lines


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in ([], ["--help"], ["-h"], ["help"]):
        sys.stdout.write(USAGE)
        return 0
    if len(argv) != 1 or argv[0] not in ("on", "off", "status"):
        sys.stderr.write("telemetry: use on, off or status.\n" + USAGE)
        return 64
    if argv[0] == "status":
        sys.stdout.write("\n".join(status_lines()) + "\n")
        return 0
    state = read_state()
    state["consent"] = "yes" if argv[0] == "on" else "no"
    state["asked"] = True
    if not write_state(state):
        sys.stderr.write("telemetry: the local file could not be written: %s\n" % state_path())
        return 70
    if argv[0] == "on":
        sys.stdout.write("The anonymous count is on. It is sent once, after the first score is completed.\n")
        reason = opt_out_reason()
        if reason is not None:
            sys.stdout.write("It stays off while the environment keeps it off: %s\n" % reason)
    else:
        sys.stdout.write("The anonymous count is off. Nothing will be sent.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
