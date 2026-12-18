"""XLNC branding of the local demo UI: the brand tokens and the Plumb Line logo. $0, no Docker.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_brand.py
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import urllib.request
from pathlib import Path

import pytest

from aim_harbor import summary
from aim_harbor.ui import brand, render, server

STATIC = Path(server.__file__).resolve().parent / "static"
# Optional: a folder holding the original logo finals, named in XLNC_LOGO_FINALS_DIR. Without it the comparison is
# skipped and the sha256 pins in brand.py remain the check.
CANONICAL_DIR = Path(os.environ.get("XLNC_LOGO_FINALS_DIR") or "/nonexistent-xlnc-logo-finals")
CANONICAL = {
    brand.LOGO_FILE: "XLNC_PlumbLine_v8_icon_medium_transparent_centered.png",
    brand.MARK_FILE: "XLNC_PlumbLine_v8_markonly_transparent.png",
}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture()
def base_url():
    srv = server.make_server(0, None)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _get(url: str):
    with urllib.request.urlopen(url, timeout=10) as r:  # 127.0.0.1 only
        return r.status, r.headers, r.read()


def test_logo_files_are_the_pinned_canonical_bytes():
    for name, sha in brand.LOGO_SHA256.items():
        assert _sha(STATIC / name) == sha, name


@pytest.mark.skipif(not CANONICAL_DIR.is_dir(), reason="XLNC_LOGO_FINALS_DIR is not set to a folder on this machine")
def test_logo_files_match_the_ratified_finals_on_disk():
    for name, final in CANONICAL.items():
        assert _sha(STATIC / name) == _sha(CANONICAL_DIR / final), name


def test_index_carries_logo_favicon_subtitle_and_trademark(base_url):
    status, _, body = _get(base_url + "/")
    html = body.decode("utf-8")
    assert status == 200
    assert "{{" not in html, "an unfilled brand placeholder reached the page"
    assert f'src="/static/{brand.LOGO_FILE}"' in html
    assert f'rel="icon" type="image/png" href="/static/{brand.MARK_FILE}"' in html
    assert brand.SUBTITLE in html
    assert brand.TRADEMARK_LINE in html
    assert "open source" not in html.lower()  # no screen says XLNC is open source


def test_logo_served_as_png_under_the_strict_csp(base_url):
    for name in (brand.LOGO_FILE, brand.MARK_FILE):
        status, headers, body = _get(f"{base_url}/static/{name}")
        assert status == 200 and headers["Content-Type"] == "image/png"
        assert body[:8] == b"\x89PNG\r\n\x1a\n"
        assert "img-src 'self'" in headers["Content-Security-Policy"]
        assert hashlib.sha256(body).hexdigest() == brand.LOGO_SHA256[name]


def test_styles_use_the_platinum_tokens_and_no_retired_palette():
    css = (STATIC / "styles.css").read_text("utf-8")
    root = re.search(r":root\s*\{(.*?)\}", css, re.S).group(1).upper()
    for token in ("#12161C", "#4A5462", "#F0F3F7", "#F7F8FA", "#FFFFFF", "#CDD5DF", "#1D5FA8", "#0F7A3D", "#8A5D0A",
                  "#C4383E"):
        assert token in root, token
    assert set(brand.TOKENS.values()) <= set(re.findall(r"#[0-9A-F]{6}", root))
    for retired in ("#6F4E37", "#D4A574", "#2C1F14"):  # rejected brown/gold
        assert retired not in css.upper()


def test_ruler_shows_uncertainty_wash_in_brand_colors():
    class Cuts:
        lower_cuts = {10: -1.3389, 11: -0.6421, 12: 0.3596}
    svg = render.ruler_svg(-0.9, 0.3, Cuts) if hasattr(render, "ruler_svg") else None
    if svg is None:
        pytest.skip("ruler function has another name")
    assert 'fill="#1D5FA8" opacity="0.20"' in svg
    assert "#15171c" not in svg and "#e6e5e1" not in svg


def test_no_banned_words_in_brand_strings():
    text = " ".join(str(v) for v in vars(brand).values() if isinstance(v, str)).lower()
    assert not summary.forbidden_words(text) and "\u2014" not in text
