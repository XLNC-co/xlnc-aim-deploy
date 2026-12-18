"""XLNC brand strings and marks for the local demo UI: the one brand file.

The two PNGs in static/ are byte-identical copies of the XLNC Plumb Line v8 finals (never redrawn or recolored):
  xlnc-plumbline-v8.png       wordmark with the plumb line
  xlnc-plumbline-v8-mark.png  mark only; also the favicon

The names and marks are trademarks of XLNC LLC (see TRADEMARK.md). They are used here for the local demo page, which
binds 127.0.0.1 only. The Apache License does not grant any right to use them.
"""
from __future__ import annotations

PRODUCT = "AIM Deploy"
SUBTITLE = "AIM Deploy, a measurement harness for AI evaluation"
TRADEMARK_LINE = "XLNC, AIM and AIM Deploy are trademarks of XLNC LLC."
LOGO_ALT = "XLNC"

LOGO_FILE = "xlnc-plumbline-v8.png"
MARK_FILE = "xlnc-plumbline-v8-mark.png"
LOGO_SHA256 = {
    LOGO_FILE: "01fa47df7c852a42d440d21465fefd794882c755ac936d4204af018db569875d",
    MARK_FILE: "83f613efdbf803bb7c23fa5be53125765bf87dd52d25e4c698e93c5b4950143d",
}

# XLNC Platinum (light) color tokens; styles.css :root carries the same values.
TOKENS = {
    "bg": "#F7F8FA",
    "surface": "#FFFFFF",
    "surface-2": "#F0F3F7",
    "border": "#CDD5DF",
    "text": "#12161C",
    "text-muted": "#4A5462",
    "accent": "#1D5FA8",
    "accent-hover": "#17497F",
    "success": "#0F7A3D",
    "warning": "#8A5D0A",
    "danger": "#C4383E",
}

# Placeholders in static/index.html, filled when the page is served.
PLACEHOLDERS = {
    "{{BRAND_SUBTITLE}}": SUBTITLE,
    "{{BRAND_TRADEMARK}}": TRADEMARK_LINE,
    "{{BRAND_LOGO}}": "/static/" + LOGO_FILE,
    "{{BRAND_MARK}}": "/static/" + MARK_FILE,
    "{{BRAND_LOGO_ALT}}": LOGO_ALT,
}


def fill(html: str) -> str:
    for key, value in PLACEHOLDERS.items():
        html = html.replace(key, value)
    return html
