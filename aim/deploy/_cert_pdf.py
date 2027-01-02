# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Deterministic one-page PDF 1.4 renderer and pure-Python ISO/IEC 18004 QR encoder for AIM certificates.

Zero external dependencies: keeps xlnc-aim-deploy core install numpy-only.
- Fixed PDF /CreationDate and /ModDate from certificate issued_at_utc.
- Fixed PDF /ID from certificate_sha256.
- Embeds canonical certificate JSON as an uncompressed PDF attachment named certificate.json.
- Renders a crisp vector QR code (ISO/IEC 18004, Byte mode, ECC Level M, Versions 1-12).
- Renders a diagonal "SAMPLE — not a certificate" watermark when certificate["sample"] is True.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Mapping, Sequence

from aim.deploy import certificate as CERT

# ---------------------------------------------------------------------------
# Pure-Python ISO/IEC 18004 QR Code Encoder (Byte Mode, ECC Level M, V1-V12)
# ---------------------------------------------------------------------------

# (version, total_codewords, ec_per_block, g1_blocks, g1_data, g2_blocks, g2_data)
_QR_M_SPECS: tuple[tuple[int, int, int, int, int, int, int], ...] = (
    (1, 26, 10, 1, 16, 0, 0),
    (2, 44, 16, 1, 28, 0, 0),
    (3, 70, 26, 1, 44, 0, 0),
    (4, 100, 18, 2, 32, 0, 0),
    (5, 134, 24, 2, 43, 0, 0),
    (6, 172, 16, 4, 27, 0, 0),
    (7, 196, 18, 4, 31, 0, 0),
    (8, 242, 22, 2, 38, 2, 39),
    (9, 292, 22, 3, 36, 2, 37),
    (10, 346, 26, 4, 43, 1, 44),
    (11, 404, 30, 1, 50, 4, 51),
    (12, 466, 22, 6, 36, 2, 37),
)

_QR_ALIGN: dict[int, tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
}

# GF(256) with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        factor = _GF_EXP[i]
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, factor)
        poly = nxt
    return poly


def _rs_remainder(data: Sequence[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    rem = list(data) + [0] * degree
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data):]


def _bch_format_bits(ec_bits: int, mask_id: int) -> int:
    # ECC Level M -> 00 (0)
    data = (ec_bits << 3) | mask_id
    d = data << 10
    for i in range(14, 9, -1):
        if (d >> i) & 1:
            d ^= 0x537 << (i - 10)
    return ((data << 10) | d) ^ 0x5412


def _bch_version_bits(version: int) -> int:
    d = version << 12
    for i in range(17, 11, -1):
        if (d >> i) & 1:
            d ^= 0x1F25 << (i - 12)
    return (version << 12) | d


def encode_qr_matrix(payload: str) -> list[list[bool]]:
    """Encode an ASCII/UTF-8 string into a QR Code boolean matrix (True = dark module)."""
    raw = payload.encode("utf-8")
    spec = None
    for row in _QR_M_SPECS:
        ver, _tot, _ec, g1b, g1d, g2b, g2d = row
        cap = g1b * g1d + g2b * g2d
        count_bits = 8 if ver <= 9 else 16
        # 4 mode bits + count_bits + 8*len(raw) <= cap*8
        if 4 + count_bits + 8 * len(raw) <= cap * 8:
            spec = row
            break
    if spec is None:
        raise ValueError(f"QR payload too long ({len(raw)} bytes)")

    ver, _tot, ec_len, g1b, g1d, g2b, g2d = spec
    data_cap = g1b * g1d + g2b * g2d
    count_bits = 8 if ver <= 9 else 16

    bits: list[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(len(raw), count_bits)
    for b in raw:
        push(b, 8)

    # Terminator (up to 4 zero bits)
    term = min(4, data_cap * 8 - len(bits))
    push(0, term)
    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    data_bytes = [0] * (len(bits) // 8)
    for i in range(len(data_bytes)):
        byte_val = 0
        for j in range(8):
            byte_val = (byte_val << 1) | bits[i * 8 + j]
        data_bytes[i] = byte_val

    pad_cycle = (0xEC, 0x11)
    idx = 0
    while len(data_bytes) < data_cap:
        data_bytes.append(pad_cycle[idx & 1])
        idx += 1

    # Split into blocks and compute RS ECC
    blocks: list[list[int]] = []
    ecc_blocks: list[list[int]] = []
    pos = 0
    for _ in range(g1b):
        blk = data_bytes[pos : pos + g1d]
        pos += g1d
        blocks.append(blk)
        ecc_blocks.append(_rs_remainder(blk, ec_len))
    for _ in range(g2b):
        blk = data_bytes[pos : pos + g2d]
        pos += g2d
        blocks.append(blk)
        ecc_blocks.append(_rs_remainder(blk, ec_len))

    # Interleave data then ECC
    codewords: list[int] = []
    max_d = max(len(b) for b in blocks)
    for i in range(max_d):
        for blk in blocks:
            if i < len(blk):
                codewords.append(blk[i])
    for i in range(ec_len):
        for eblk in ecc_blocks:
            codewords.append(eblk[i])

    # Build matrix
    size = 17 + 4 * ver
    grid: list[list[bool]] = [[False] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = dark
            reserved[r][c] = True

    # Finder patterns + separators
    def draw_finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    dark = in_outer and (
                        dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    set_func(r, c, dark)

    draw_finder(0, 0)
    draw_finder(0, size - 7)
    draw_finder(size - 7, 0)

    # Alignment patterns
    centers = _QR_ALIGN[ver]
    for r0 in centers:
        for c0 in centers:
            if reserved[r0][c0]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) != 1
                    set_func(r0 + dr, c0 + dc, dark)

    # Timing patterns
    for i in range(8, size - 8):
        dark = (i % 2) == 0
        if not reserved[6][i]:
            set_func(6, i, dark)
        if not reserved[i][6]:
            set_func(i, 6, dark)

    # Dark module & format info reservation
    set_func(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Version info for V7+
    if ver >= 7:
        vbits = _bch_version_bits(ver)
        for i in range(18):
            dark = bool((vbits >> i) & 1)
            r = i // 3
            c = size - 11 + (i % 3)
            set_func(r, c, dark)
            set_func(c, r, dark)

    # Place data bits (right-to-left, 2-col zig-zag, skipping col 6)
    cw_bits: list[bool] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            cw_bits.append(bool((cw >> shift) & 1))

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    val = cw_bits[bit_idx] if bit_idx < len(cw_bits) else False
                    bit_idx += 1
                    grid[r][c] = val
        col -= 2
        upward = not upward

    def apply_format(m: list[list[bool]], mask_id: int) -> None:
        fbits = _bch_format_bits(0b00, mask_id)  # ECC Level M = 00
        coords1 = [
            (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
            (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
        ]
        coords2 = [
            (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
            (size - 5, 8), (size - 6, 8), (size - 7, 8),
            (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
            (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
        ]
        for i in range(15):
            bit = bool((fbits >> (14 - i)) & 1)
            r1, c1 = coords1[i]
            r2, c2 = coords2[i]
            m[r1][c1] = bit
            m[r2][c2] = bit

    masks = (
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
        lambda r, c: ((r // 2) + (c // 3)) % 2 == 0,
        lambda r, c: ((r * c) % 2) + ((r * c) % 3) == 0,
        lambda r, c: (((r * c) % 2) + ((r * c) % 3)) % 2 == 0,
        lambda r, c: (((r + c) % 2) + ((r * c) % 3)) % 2 == 0,
    )

    def penalty(m: list[list[bool]]) -> int:
        score = 0
        # Rule 1: adjacent runs >= 5
        for r in range(size):
            run = 1
            for c in range(1, size):
                if m[r][c] == m[r][c - 1]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        for c in range(size):
            run = 1
            for r in range(1, size):
                if m[r][c] == m[r - 1][c]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        # Rule 2: 2x2 blocks
        for r in range(size - 1):
            for c in range(size - 1):
                v = m[r][c]
                if v == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                    score += 3
        # Rule 4: dark/light balance
        dark = sum(1 for row in m for cell in row if cell)
        pct = (dark * 100) // (size * size)
        score += (abs(pct - 50) // 5) * 10
        return score

    best_mat = None
    best_score = 10 ** 9
    for mid, mfn in enumerate(masks):
        cand = [row[:] for row in grid]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and mfn(r, c):
                    cand[r][c] = not cand[r][c]
        apply_format(cand, mid)
        sc = penalty(cand)
        if sc < best_score:
            best_score = sc
            best_mat = cand

    assert best_mat is not None
    return best_mat


# ---------------------------------------------------------------------------
# Minimal Deterministic PDF 1.4 Writer (Single Page + Embedded JSON)
# ---------------------------------------------------------------------------

PAGE_W = 612.0  # US Letter width in pt
PAGE_H = 792.0  # US Letter height in pt
EMBEDDED_FILENAME = "certificate.json"


def _pdf_escape_winansi(text: str) -> bytes:
    """Encode text as WinAnsi PDF literal string bytes inside parentheses."""
    # Map common Unicode punctuation to WinAnsi bytes; replace others cleanly.
    mapped = (
        text.replace("\u2014", "\x97")  # em dash
        .replace("\u2013", "\x96")      # en dash
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u00b1", "\xb1")      # +/-
    )
    out = bytearray()
    for ch in mapped:
        code = ord(ch)
        if ch in ("(", ")", "\\"):
            out.extend(b"\\" + ch.encode("ascii"))
        elif 32 <= code <= 126:
            out.append(code)
        elif code in (0x96, 0x97, 0xB1):
            out.extend(f"\\{code:03o}".encode("ascii"))
        else:
            out.append(ord("?"))
    return bytes(out)


def _wrap_text(text: str, max_chars: int) -> list[str]:
    """Deterministic word wrapper."""
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        if len(cur) + 1 + len(w) <= max_chars:
            cur = cur + " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


# Helvetica and Helvetica-Bold character widths (units of 1/1000 em), ASCII 32..126.
_W_REG = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)
_W_BOLD = (
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
    975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
    333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584,
)


def _text_width(text: str, font: str, size: float) -> float:
    """Width of text in points for the base-14 Helvetica fonts used here."""
    table = _W_BOLD if font == "F2" else _W_REG
    total = 0
    for ch in text:
        code = ord(ch)
        total += table[code - 32] if 32 <= code <= 126 else 556
    return total * size / 1000.0


def _wrap_width(text: str, font: str, size: float, max_w: float) -> list[str]:
    """Deterministic word wrapper using real Helvetica widths."""
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        if _text_width(cur + " " + w, font, size) <= max_w:
            cur = cur + " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _wrap_width_hard(text: str, font: str, size: float, max_w: float) -> list[str]:
    """Greedy width wrapper that also breaks words wider than a whole line, adding no spaces."""
    lines: list[str] = []
    cur = ""
    for word in text.split():
        cand = cur + " " + word if cur else word
        if _text_width(cand, font, size) <= max_w:
            cur = cand
            continue
        if cur and _text_width(word, font, size) > max_w:
            # Fill the rest of the current line with the start of the long word.
            cut = len(word) - 1
            while cut > 0 and _text_width(cur + " " + word[:cut], font, size) > max_w:
                cut -= 1
            if cut > 0:
                lines.append(cur + " " + word[:cut])
                word = word[cut:]
            else:
                lines.append(cur)
            cur = ""
        elif cur:
            lines.append(cur)
            cur = ""
        while _text_width(word, font, size) > max_w and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and _text_width(word[:cut], font, size) > max_w:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        cur = word
    if cur or not lines:
        lines.append(cur)
    return lines


def _fmt2(value: Any) -> str:
    """Display a signed number to 2 decimals, matching the precision of the standard error."""
    if value is None or isinstance(value, bool):
        return "not recorded"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "not recorded"


RESULT_SCALE_SENTENCE = (
    "A higher location means the ratings place the outputs higher on the calibrated scale for that level."
)


def _pdf_date(iso_utc: str) -> str:
    """Convert ISO-8601 UTC timestamp to PDF D:YYYYMMDDHHmmSSZ format deterministically."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})", iso_utc or "")
    if not m:
        return "D:20270102000000Z"
    return "D:" + "".join(m.groups()) + "Z"


def _printed_statements(certificate: Mapping[str, Any]) -> tuple[str, list, list]:
    """Select printed disclosures without changing the signed certificate."""
    notices = certificate.get("notices") or {}
    top = str(notices.get("non_accreditation") or "")
    val = certificate.get("validity") or {}
    validity = str(val.get("summary") or "")
    validity = validity.replace("This certificate applies only to the LLM and version named on it. ", "", 1)
    scope = certificate.get("scope") or {}
    statements = [
        CERT.APPROVED_SCOPE_STATEMENT if st == CERT.LEGACY_APPROVED_SCOPE_STATEMENT else st
        for st in (scope.get("statements") or [])
    ]
    printed = []
    removed = False
    for nc in certificate.get("non_claims") or []:
        if not removed and nc == CERT.NON_ACCREDITATION_NOTICE and top == CERT.NON_ACCREDITATION_NOTICE:
            removed = True
            continue
        if nc == CERT.LEGACY_INDEPENDENT_EVALUATION_STATEMENT and top == CERT.NON_ACCREDITATION_NOTICE:
            nc = CERT.INDEPENDENT_EVALUATION_STATEMENT
        elif nc == CERT.LEGACY_EMPLOYMENT_USE_STATEMENT and CERT.APPROVED_SCOPE_STATEMENT in statements:
            nc = CERT.EMPLOYMENT_USE_STATEMENT
        printed.append(nc)
    return validity, statements, printed


def render_certificate_pdf(certificate: Mapping[str, Any]) -> bytes:
    """Render a deterministic one-page PDF with vector QR code and embedded certificate.json."""
    # Validate scope and non_claims presence before rendering.
    scope = certificate.get("scope")
    non_claims = certificate.get("non_claims")
    if not isinstance(scope, Mapping) or not scope.get("statements") or not scope.get("judge_endpoints"):
        raise CERT.CertificateError("Cannot render PDF: certificate scope is empty")
    if not isinstance(non_claims, list) or not non_claims:
        raise CERT.CertificateError("Cannot render PDF: certificate non_claims is empty")

    if certificate.get("sample"):
        sig0 = certificate.get("signature")
        if isinstance(sig0, Mapping) and sig0.get("public_key_sha256") == CERT.XLNC_CERT_PUBLIC_KEY_SHA256:
            raise CERT.CertificateError("Refusing to render a SAMPLE signed with the production certificate key")
        if isinstance(sig0, Mapping) and sig0.get("key_id") == CERT.XLNC_CERT_KEY_ID:
            raise CERT.CertificateError("Refusing to render a SAMPLE signed with the production certificate key")

    cert_json_bytes = CERT.canonical_json(certificate)
    cert_sha = CERT.certificate_sha256(certificate)
    verify_url = CERT.verify_url_for(certificate)
    qr_matrix = encode_qr_matrix(verify_url)

    cmds: list[bytes] = []

    def add(cmd: str) -> None:
        cmds.append(cmd.encode("ascii"))

    def draw_rect(x: float, y: float, w: float, h: float, fill_rgb: tuple[float, float, float], stroke_rgb=None) -> None:
        add(f"q {fill_rgb[0]:.3f} {fill_rgb[1]:.3f} {fill_rgb[2]:.3f} rg")
        if stroke_rgb:
            add(f"{stroke_rgb[0]:.3f} {stroke_rgb[1]:.3f} {stroke_rgb[2]:.3f} RG 0.6 w")
            add(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re B Q")
        else:
            add(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re f Q")

    def draw_line(x1: float, y1: float, x2: float, y2: float, rgb=(0.80, 0.83, 0.88), width=0.5) -> None:
        add(f"q {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} RG {width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q")

    def draw_text(x: float, y: float, text: str, font: str = "F1", size: float = 8.0, rgb=(0.10, 0.13, 0.18)) -> None:
        esc = _pdf_escape_winansi(text)
        cmds.append(
            f"q {rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg BT /{font} {size:.1f} Tf {x:.2f} {y:.2f} Td (".encode("ascii")
            + esc
            + b") Tj ET Q"
        )

    def draw_wrapped(
        x: float,
        y: float,
        text: str,
        max_chars: int,
        font: str = "F1",
        size: float = 7.3,
        leading: float = 9.0,
        rgb=(0.12, 0.15, 0.20),
    ) -> float:
        for line in _wrap_text(text, max_chars):
            draw_text(x, y, line, font=font, size=size, rgb=rgb)
            y -= leading
        return y

    margin = 30.0
    content_w = PAGE_W - 2 * margin

    # --- Header Band ---
    header_h = 52.0
    header_y = PAGE_H - margin - header_h
    draw_rect(margin, header_y, content_w, header_h, (0.10, 0.16, 0.28))

    title = str(certificate.get("title") or CERT.CERTIFICATE_TITLE)
    status_label = str(certificate.get("status_label") or "")
    cert_id = str(certificate.get("certificate_id") or "")
    issued_utc = str(certificate.get("issued_at_utc") or "")
    version = str(certificate.get("aim_deploy_version") or "")

    draw_text(margin + 12, header_y + 31, f"XLNC  |  {title}", font="F2", size=14.0, rgb=(1.0, 1.0, 1.0))
    draw_text(
        margin + 12,
        header_y + 17,
        f"ID: {cert_id}   |   Issued: {issued_utc}   |   AIM Deploy v{version}",
        font="F1",
        size=7.6,
        rgb=(0.82, 0.88, 0.96),
    )
    draw_text(
        margin + 12,
        header_y + 6,
        "NOT ACCREDITED  |  Self-declared XLNC measurement certificate  |  No calendar expiry",
        font="F2",
        size=6.8,
        rgb=(0.98, 0.84, 0.55),
    )

    # Status badge in top-right of header
    badge_w = 132.0
    badge_h = 22.0
    badge_x = margin + content_w - badge_w - 10
    badge_y = header_y + 22
    if certificate.get("sample"):
        badge_bg = (0.72, 0.16, 0.16)
    elif status_label == CERT.STATUS_SIGNED:
        badge_bg = (0.28, 0.32, 0.40)
    else:
        badge_bg = (0.65, 0.38, 0.08)
    draw_rect(badge_x, badge_y, badge_w, badge_h, badge_bg)
    draw_text(badge_x + 8, badge_y + 7.5, status_label[:22], font="F2", size=8.0, rgb=(1.0, 1.0, 1.0))

    y = header_y - 6.0

    # --- Result panel (result first, directly under the header) ---
    meas = certificate.get("measurement") or {}
    unc = certificate.get("uncertainty") or {}
    surv = certificate.get("surveillance") or {}
    mm = certificate.get("measured_model") or {}
    model_name = str(mm.get("name") or CERT.MEASURED_MODEL_NOT_RECORDED)
    model_version = str(mm.get("version") or CERT.MEASURED_MODEL_NOT_RECORDED)
    units = str(meas.get("units") or "")

    # Each entry: list of (text, font, size, rgb, x offset) drawn on one baseline, then leading.
    panel_text_w = content_w - 16.0
    panel_rows: list[tuple[list[tuple[str, str, float, tuple[float, float, float], float]], float]] = []
    navy = (0.10, 0.16, 0.28)
    dark = (0.06, 0.10, 0.20)
    panel_rows.append(([("RESULT", "F2", 8.0, navy, 0.0)], 10.0))
    model_row: list[tuple[str, str, float, tuple[float, float, float], float]] = []
    model_text = f"Measured LLM: {model_name}      Model version: {model_version}"
    model_size = 10.5
    model_parts = _wrap_width_hard(model_text, "F2", model_size, panel_text_w)
    # Long names: first shrink toward 8 pt to stay within 2 lines, then toward 6.5 pt to stay within 3.
    while len(model_parts) > 2 and model_size > 8.0:
        model_size -= 0.5
        model_parts = _wrap_width_hard(model_text, "F2", model_size, panel_text_w)
    while len(model_parts) > 3 and model_size > 6.5:
        model_size -= 0.5
        model_parts = _wrap_width_hard(model_text, "F2", model_size, panel_text_w)
    for part in model_parts:
        panel_rows.append(([(part, "F2", model_size, dark, 0.0)], model_size + 2.5))
    scale_txt = (f"Scale: {units}. " if units else "Scale: not recorded. ") + RESULT_SCALE_SENTENCE
    scale_size = 7.8
    scale_parts = _wrap_width(scale_txt, "F1", scale_size, panel_text_w)
    if len(scale_parts) == 2 and _text_width(scale_txt, "F1", 7.3) <= panel_text_w:
        scale_size = 7.3
        scale_parts = [scale_txt]
    for part in scale_parts:
        panel_rows.append(([(part, "F1", scale_size, (0.12, 0.15, 0.20), 0.0)], 9.6))

    loc_txt = _fmt2(meas.get("location"))
    se_txt = _fmt2(unc.get("se"))
    lo, hi = unc.get("recorded_range_low"), unc.get("recorded_range_high")
    range_txt = "not recorded" if lo is None and hi is None else f"[{_fmt2(lo)}, {_fmt2(hi)}]"
    big = 12.5
    pieces = [
        ("Location: ", "F1", 9.0, navy),
        (loc_txt, "F2", big, dark),
        ("Standard error (SE): ", "F1", 9.0, navy),
        (se_txt, "F2", big, dark),
        ("Partial range: ", "F1", 9.0, navy),
        (range_txt, "F2", big, dark),
    ]
    value_row: list[tuple[str, str, float, tuple[float, float, float], float]] = []
    xoff = 0.0
    for text, font, size, rgb in pieces:
        value_row.append((text, font, size, rgb, xoff))
        xoff += _text_width(text, font, size) + (12.0 if font == "F2" else 1.0)
    if xoff - 12.0 > panel_text_w:
        shrink = max(0.7, panel_text_w / (xoff - 12.0))
        value_row = []
        xoff = 0.0
        for text, font, size, rgb in pieces:
            size = size * shrink
            value_row.append((text, font, size, rgb, xoff))
            xoff += _text_width(text, font, size) + (12.0 if font == "F2" else 1.0) * shrink
    panel_rows.append((value_row, 15.5))
    if unc.get("u_c") is None:
        unc_status = "Uncertainty status: combined uncertainty not yet measured."
    else:
        unc_status = f"Uncertainty status: combined uncertainty {_fmt2(unc.get('u_c'))}."
    label = str(unc.get("recorded_range_label") or "")
    if label:
        label_parts = _wrap_width(label, "F1", 6.9, panel_text_w)
        status_w = _text_width(unc_status, "F1", 7.4)
        last_w = _text_width(label_parts[-1], "F1", 6.9)
        share = last_w + 18.0 + status_w <= panel_text_w
        for i, part in enumerate(label_parts):
            row = [(part, "F1", 6.9, (0.18, 0.20, 0.26), 0.0)]
            if share and i == len(label_parts) - 1:
                row.append((unc_status, "F1", 7.4, (0.18, 0.18, 0.22), panel_text_w - status_w))
            panel_rows.append((row, 8.3))
        if not share:
            panel_rows.append(([(unc_status, "F1", 7.4, (0.18, 0.18, 0.22), 0.0)], 9.2))
    else:
        panel_rows.append(([(unc_status, "F1", 7.4, (0.18, 0.18, 0.22), 0.0)], 9.2))

    panel_h = 5.0 + sum(ld for _, ld in panel_rows) + 1.0
    draw_rect(margin, y - panel_h, content_w, panel_h, (0.95, 0.97, 0.99), (0.62, 0.70, 0.82))
    base = y - 5.0
    for row, ld in panel_rows:
        size_max = max(item[2] for item in row)
        base -= ld - (ld - size_max) / 2.0
        for text, font, size, rgb, dx in row:
            draw_text(margin + 8 + dx, base, text, font=font, size=size, rgb=rgb)
        base -= (ld - size_max) / 2.0
    y -= panel_h + 6.0

    # --- Non-Accreditation & Sample/Unsigned Notice Box ---
    notices = certificate.get("notices") or {}
    notice_lines = _wrap_text(str(notices.get("non_accreditation") or ""), 138)
    if certificate.get("sample"):
        notice = certificate.get("sample_notice") or CERT.SAMPLE_NOTICE
        notice_lines.insert(0, f"NOTICE: {notice} (synthetic inputs only).")
    elif notices.get("unsigned_warning"):
        notice_lines.insert(0, str(notices["unsigned_warning"]))
    box_h = 8.0 + len(notice_lines) * 9.1
    draw_rect(margin, y - box_h, content_w, box_h, (0.99, 0.96, 0.91), (0.85, 0.72, 0.48))
    ny = y - 10.5
    for idx, line in enumerate(notice_lines):
        is_alert = idx == 0 and (certificate.get("sample") or notices.get("unsigned_warning"))
        draw_text(
            margin + 8,
            ny,
            line,
            font="F2" if is_alert else "F1",
            size=7.5,
            rgb=(0.58, 0.12, 0.10) if is_alert else (0.28, 0.20, 0.08),
        )
        ny -= 8.4
    y -= box_h + 7.0

    # --- Two-Column Middle: Left = Attestation + Measurement + Uncertainty; Right = QR Code ---
    qr_box_w = 114.0
    left_w = content_w - qr_box_w - 10.0
    qr_x = margin + left_w + 10.0
    top_mid_y = y

    # Left column. The attestation is printed once, in the non-claims block.
    y = draw_wrapped(
        margin,
        y,
        "This certificate applies only to this LLM and version, on the scale and at the time stated here.",
        104,
        font="F2",
        size=7.4,
        leading=9.2,
        rgb=(0.08, 0.12, 0.22),
    )
    y -= 4.0

    ratings_source = str((certificate.get("run_record_ref") or {}).get("ratings_source") or "")
    if ratings_source == "live":
        ratings_line = "Ratings: collected live."
    elif ratings_source == "supplied":
        ratings_line = "Ratings: supplied by the customer."
    elif ratings_source:
        ratings_line = f"Ratings source: {ratings_source}."
    else:
        ratings_line = ""

    draw_text(margin, y, "MEASUREMENT & UNCERTAINTY", font="F2", size=8.2, rgb=(0.10, 0.16, 0.28))
    y -= 10.3
    y = draw_wrapped(margin, y, str(meas.get("measurand") or ""), 104, size=7.0, leading=8.6, rgb=(0.18, 0.18, 0.22))
    y = draw_wrapped(margin, y, "Method: " + str(meas.get("method_name") or ""), 104, size=7.0, leading=8.6, rgb=(0.18, 0.18, 0.22))
    y = draw_wrapped(margin, y, str(meas.get("scale_reference") or ""), 104, size=7.0, leading=8.6, rgb=(0.18, 0.18, 0.22))
    y -= 2.0
    draw_text(
        margin,
        y,
        f"Level requested: L{meas.get('level_named_by_caller')}   |   "
        f"Ratings: {meas.get('n_ratings')}   |   "
        f"Location: {_fmt2(meas.get('location'))} {meas.get('units', '')}",
        font="F2",
        size=7.8,
    )
    y -= 9.9
    if ratings_line:
        draw_text(margin, y, ratings_line, font="F1", size=7.3, rgb=(0.18, 0.18, 0.22))
        y -= 9.3
    draw_text(
        margin,
        y,
        "Standard error (SE), corrected for dependence between ratings and judges: " + _fmt2(unc.get("se")),
        font="F1",
        size=7.5,
    )
    y -= 8.6
    if all(unc.get(k) is None for k in ("u_c", "k", "expanded_uncertainty_95_logit", "interval_95")):
        gum_line = (
            f"Combined uncertainty: u_c = not yet measured, k = not yet measured, "
            f"U95 = not yet measured ({unc.get('status', unc.get('method_status', ''))})."
        )
    else:
        interval = unc.get("interval_95")
        interval_txt = (
            f"[{interval[0]}, {interval[1]}]" if isinstance(interval, list) and len(interval) == 2 else "not yet measured"
        )
        gum_line = (
            f"Combined uncertainty: u_c = {unc.get('u_c')}, k = {unc.get('k')}, "
            f"U95 = {unc.get('expanded_uncertainty_95_logit')}, 95% interval = {interval_txt} "
            f"({unc.get('status', unc.get('method_status', ''))})."
        )
    y = draw_wrapped(
        margin,
        y,
        gum_line,
        104,
        font="F1",
        size=7.1,
        leading=8.9,
        rgb=(0.25, 0.28, 0.34),
    )
    y -= 3.0

    # Exact Redline 6 statements (required verbatim in PDF)
    draw_text(margin, y, "LINKING ERROR & DECISION RULE", font="F2", size=8.2, rgb=(0.10, 0.16, 0.28))
    y -= 9.9
    y = draw_wrapped(margin, y, str(surv.get("statement") or ""), 104, font="F2", size=7.3, leading=9.1, rgb=(0.18, 0.18, 0.22))
    y -= 2.0
    y = draw_wrapped(margin, y, CERT.displayed_decision_rule(certificate), 104, font="F2", size=7.3, leading=9.1, rgb=(0.18, 0.18, 0.22))

    # Right column: QR box
    qr_size_pt = 94.0
    qr_sig = certificate.get("signature")
    qr_key_label = str(qr_sig["key_id"]) if isinstance(qr_sig, Mapping) else "unsigned"
    key_caption = f"Key: {qr_key_label}"
    key_lines = []
    rest = key_caption
    while len(rest) > 23:
        cut = rest.rfind("-", 0, 23) + 1
        if cut < 6:
            cut = 23
        key_lines.append(rest[:cut])
        rest = rest[cut:]
    key_lines.append(rest)
    qr_panel_h = max(136.0, 100.0 + 12.0 + 9.0 * (len(key_lines) + 1) + 5.0)
    qr_panel_y = top_mid_y - qr_panel_h + 6.0
    draw_rect(qr_x, qr_panel_y, qr_box_w, qr_panel_h, (0.97, 0.98, 0.99), (0.80, 0.84, 0.90))

    n_mod = len(qr_matrix)
    quiet = 4
    cell = qr_size_pt / (n_mod + 2 * quiet)
    q_origin_x = qr_x + (qr_box_w - qr_size_pt) / 2.0
    q_origin_y = qr_panel_y + qr_panel_h - 6.0 - qr_size_pt
    draw_rect(q_origin_x, q_origin_y, qr_size_pt, qr_size_pt, (1.0, 1.0, 1.0))
    add("q 0.050 0.070 0.120 rg")
    for r, row in enumerate(qr_matrix):
        py = q_origin_y + qr_size_pt - (r + quiet + 1) * cell
        for c, dark in enumerate(row):
            if dark:
                px = q_origin_x + (c + quiet) * cell
                add(f"{px:.2f} {py:.2f} {cell + 0.04:.2f} {cell + 0.04:.2f} re f")
    add("Q")

    sig = certificate.get("signature")
    caption_y = q_origin_y - 12.0
    draw_text(qr_x + 7, caption_y, "Verify: xlnc.co/verify", font="F2", size=7.0, rgb=(0.10, 0.16, 0.28))
    for caption in key_lines:
        caption_y -= 9.0
        draw_text(qr_x + 7, caption_y, caption, font="F3", size=7.0, rgb=(0.15, 0.15, 0.15))
    caption_y -= 9.0
    draw_text(qr_x + 7, caption_y, f"SHA: {cert_sha[:16]}...", font="F1", size=7.0, rgb=(0.15, 0.15, 0.15))

    y = min(y, qr_panel_y) - 6.0
    draw_line(margin, y, margin + content_w, y)
    y -= 7.6

    # --- Calibration Pack & SHA-256 Record Links ---
    pack = certificate.get("pack") or {}
    ref = certificate.get("run_record_ref") or {}
    links = certificate.get("record_links") or {}
    draw_text(margin, y, "CALIBRATION PACK & SHA-256 RECORD LINKS", font="F2", size=8.2, rgb=(0.10, 0.16, 0.28))
    y -= 10.3
    link_rows = [
        f"Pack: {pack.get('pack_id')}  ({pack.get('signature_status')})   |   Calibrated: {pack.get('calibration_created')}",
        f"Pack manifest SHA-256: {pack.get('manifest_sha256')}",
        f"Run record SHA-256: {ref.get('record_sha256')}",
        f"Run ID: {ref.get('run_id')}",
        *([f"Compressed record SHA-256: {ref.get('compressed_record_sha256')}"]
          if "compressed_record_sha256" in ref else []),
        f"Certificate SHA-256: {cert_sha}",
        f"Order SHA-256: {links.get('order_sha256')}   |   Judges: {', '.join(links.get('judge_identities') or [])}",
    ]
    for row in link_rows:
        for line in _wrap_text(row, 118):
            draw_text(margin, y, line, font="F3", size=6.1, rgb=(0.15, 0.18, 0.24))
            y -= 7.1

    y -= 1.5
    draw_line(margin, y, margin + content_w, y)
    y -= 4.5

    # --- Validity (Evidence-Based, No Calendar Expiry) ---
    val = certificate.get("validity") or {}
    draw_text(margin, y, "VALIDITY", font="F2", size=7.6, rgb=(0.10, 0.16, 0.28))
    y -= 9.0
    printed_validity, printed_scope, printed_non_claims = _printed_statements(certificate)
    y = draw_wrapped(margin, y, printed_validity, 138, size=6.8, leading=8.2)
    y -= 1.5
    draw_line(margin, y, margin + content_w, y)
    y -= 4.5

    # --- Scope (ALWAYS printed) ---
    draw_text(margin, y, "SCOPE", font="F2", size=8.2, rgb=(0.10, 0.16, 0.28))
    y -= 9.7
    y = draw_wrapped(
        margin,
        y,
        f"Calibrated range: {scope.get('calibrated_range')}  |  Pack: {scope.get('pack_id')}  |  "
        f"Judge endpoints: {', '.join(scope.get('judge_endpoints') or [])}",
        138,
        size=7.3,
        leading=9.1,
    )
    for st in printed_scope:
        y = draw_wrapped(margin, y, f"- {st}", 138, size=6.8, leading=8.2)

    y -= 1.5
    draw_line(margin, y, margin + content_w, y)
    y -= 4.5

    # --- What This Certificate Does Not Claim (ALWAYS printed) ---
    draw_text(margin, y, "WHAT THIS CERTIFICATE DOES NOT CLAIM", font="F2", size=7.6, rgb=(0.10, 0.16, 0.28))
    y -= 9.0
    for nc in printed_non_claims:
        y = draw_wrapped(margin, y, f"- {nc}", 138, size=6.5, leading=7.05)

    y -= 1.5
    draw_line(margin, y, margin + content_w, y)
    y -= 4.5

    # --- Signature & Notices Footer ---
    draw_text(margin, y, "SIGNATURE & NOTICES", font="F2", size=8.2, rgb=(0.10, 0.16, 0.28))
    y -= 9.7
    if isinstance(sig, Mapping):
        draw_text(
            margin,
            y,
            f"Algorithm: {sig.get('algorithm')}  |  Key ID: {sig.get('key_id')}  |  "
            f"Public key SHA-256: {sig.get('public_key_sha256')}",
            font="F3",
            size=6.2,
        )
        y -= 8.4
        draw_text(margin, y, f"Signature (hex): {sig.get('signature_hex')}", font="F3", size=6.2, rgb=(0.20, 0.23, 0.28))
        y -= 9.1
    else:
        draw_text(
            margin,
            y,
            f"Signature: NONE ({CERT.STATUS_UNSIGNED} — not a credential).",
            font="F2",
            size=7.3,
            rgb=(0.58, 0.12, 0.10),
        )
        y -= 9.1

    y = draw_wrapped(margin, y, str(notices.get("signature_meaning") or ""), 138, size=7.1, leading=8.7, rgb=(0.22, 0.25, 0.30))
    y = draw_wrapped(margin, y, str(notices.get("reproduction") or ""), 138, font="F2", size=7.2, leading=8.9, rgb=(0.10, 0.16, 0.28))

    draw_text(margin + content_w - 48.0, 18.0, "Page 1 of 1", font="F1", size=7.0, rgb=(0.25, 0.28, 0.34))

    # --- Diagonal Watermark for Sample Certificates ---
    if certificate.get("sample"):
        angle = math.radians(38.0)
        ca, sa = math.cos(angle), math.sin(angle)
        wm_bytes = _pdf_escape_winansi(CERT.SAMPLE_NOTICE)
        cmds.append(
            f"q 0.84 0.45 0.45 rg 0.84 0.45 0.45 RG 0.7 w 1 Tr BT /F2 36.0 Tf "
            f"{ca:.4f} {sa:.4f} {-sa:.4f} {ca:.4f} 115.00 230.00 Tm (".encode("ascii")
            + wm_bytes
            + b") Tj ET Q"
        )

    stream_data = b"\n".join(cmds) + b"\n"
    pdf_date = _pdf_date(issued_utc)
    doc_id_hex = cert_sha[:32]

    # Assemble PDF 1.4 objects deterministically:
    # 1: Catalog (with /Names /EmbeddedFiles)
    # 2: Pages
    # 3: Page (single page)
    # 4: Page Content Stream
    # 5: Font F1 (Helvetica)
    # 6: Font F2 (Helvetica-Bold)
    # 7: Font F3 (Courier)
    # 8: EmbeddedFile Stream (uncompressed canonical certificate.json)
    # 9: FileSpec for certificate.json
    # 10: Info dict
    objects: list[bytes] = []

    objects.append(
        b"<< /Type /Catalog /Pages 2 0 R "
        b"/Names << /EmbeddedFiles << /Names [ (certificate.json) 9 0 R ] >> >> >>"
    )
    objects.append(b"<< /Type /Pages /Kids [ 3 0 R ] /Count 1 >>")
    objects.append(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [ 0 0 {PAGE_W:.0f} {PAGE_H:.0f} ] "
        f"/Resources << /Font << /F1 5 0 R /F2 6 0 R /F3 7 0 R >> >> "
        f"/Contents 4 0 R >>".encode("ascii")
    )
    objects.append(
        f"<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
        + stream_data
        + b"endstream"
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    objects.append(
        f"<< /Type /EmbeddedFile /Subtype /application#2Fjson /Length {len(cert_json_bytes)} >>\nstream\n".encode("ascii")
        + cert_json_bytes
        + b"\nendstream"
    )
    objects.append(
        b"<< /Type /Filespec /F (certificate.json) /UF (certificate.json) "
        b"/Desc (Canonical XLNC AIM certificate JSON) /EF << /F 8 0 R >> >>"
    )
    objects.append(
        (
            f"<< /Title ({_pdf_escape_winansi(title).decode('ascii')}) "
            f"/Author (XLNC LLC) "
            f"/Creator (XLNC AIM Deploy) "
            f"/Producer (XLNC AIM Deploy deterministic PDF writer) "
            f"/CreationDate ({pdf_date}) /ModDate ({pdf_date}) >>"
        ).encode("ascii")
    )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 10 0 R "
            f"/ID [ <{doc_id_hex}> <{doc_id_hex}> ] >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


_EF_RE = re.compile(
    rb"/Type\s*/EmbeddedFile\s*/Subtype\s*/application#2Fjson\s*/Length\s*(\d+)\s*>>\s*stream\r?\n",
    re.DOTALL,
)


def extract_certificate_from_pdf(pdf_bytes: bytes) -> dict[str, Any]:
    """Extract the embedded canonical certificate JSON from a PDF produced by render_certificate_pdf."""
    m = _EF_RE.search(pdf_bytes)
    if not m:
        raise CERT.CertificateError("PDF does not contain an embedded XLNC AIM certificate JSON stream")
    length = int(m.group(1))
    start = m.end()
    payload = pdf_bytes[start : start + length]
    if len(payload) != length:
        raise CERT.CertificateError("Embedded certificate JSON stream is truncated")
    try:
        doc = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CERT.CertificateError(f"Embedded certificate JSON is invalid: {exc}") from exc
    if not isinstance(doc, dict):
        raise CERT.CertificateError("Embedded certificate JSON must be an object")
    return doc


_PDF_STRING = re.compile(rb"\((?:\\.|[^\\)])*\)\s*Tj")


def _decode_pdf_literal(token: bytes) -> str:
    inner = token[1:-1]
    out = bytearray()
    i = 0
    while i < len(inner):
        if inner[i] == 0x5C and i + 1 < len(inner):
            nxt = inner[i + 1]
            if 0x30 <= nxt <= 0x37:
                j = i + 1
                octal = bytearray()
                while j < len(inner) and len(octal) < 3 and 0x30 <= inner[j] <= 0x37:
                    octal.append(inner[j])
                    j += 1
                out.append(int(octal.decode("ascii"), 8))
                i = j
                continue
            mapping = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
            out.append(mapping.get(nxt, nxt))
            i += 2
            continue
        out.append(inner[i])
        i += 1
    return out.decode("latin-1")


def extract_printed_page_text(pdf_bytes: bytes) -> str:
    """Return the visible text drawn on the page, from uncompressed Tj operators.

    The embedded JSON attachment is not included. Used to bind the printed page
    to the signed certificate JSON.
    """
    # Page content is object 4, the first stream that is not the embedded file.
    marker = b"/Length "
    pos = 0
    chunks: list[str] = []
    while True:
        start = pdf_bytes.find(b"stream\n", pos)
        if start < 0:
            break
        # Look backward a little for EmbeddedFile
        header = pdf_bytes[max(0, start - 180):start]
        end = pdf_bytes.find(b"endstream", start)
        if end < 0:
            break
        body = pdf_bytes[start + len(b"stream\n"):end]
        pos = end + 9
        if b"/EmbeddedFile" in header:
            continue
        for m in _PDF_STRING.finditer(body):
            token = m.group(0)
            lit = token[: token.rfind(b")") + 1]
            chunks.append(_decode_pdf_literal(lit))
    return "\n".join(chunks)


def check_pdf_page_binding(pdf_bytes: bytes, certificate: Mapping[str, Any]) -> list[str]:
    """Errors when the printed page does not show the signed certificate ID and compressed record hash."""
    errors: list[str] = []
    printed = extract_printed_page_text(pdf_bytes)
    cert_id = str(certificate.get("certificate_id") or "")
    ref = certificate.get("run_record_ref") or {}
    legacy = "compressed_record_sha256" in ref
    comp = str(ref.get("compressed_record_sha256" if legacy else "record_sha256") or "")
    if not cert_id or cert_id not in printed:
        errors.append("Printed page does not show the certificate ID from the embedded JSON")
    if not comp or comp not in printed:
        field = "compressed_record_sha256" if legacy else "record_sha256"
        errors.append(f"Printed page does not show {field} from the embedded JSON")
    return errors


def check_pdf_matches_rerender(pdf_bytes: bytes, certificate: Mapping[str, Any]) -> list[str]:
    """Re-render the deterministic PDF from the embedded signed JSON and compare bytes exactly."""
    expected = render_certificate_pdf(certificate)
    if expected == pdf_bytes:
        return []
    # PDFs issued with the 2.2.0 layout stay checkable: accept an exact match to that layout too.
    from aim.deploy import _cert_pdf_layout_v1 as LEGACY

    if LEGACY.render_certificate_pdf(certificate) == pdf_bytes:
        return []
    return ["Printed PDF does not match a deterministic re-render of the embedded signed JSON"]
