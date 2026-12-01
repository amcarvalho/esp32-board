"""Live preview: screenshots uploaded by the board."""

import io

from PIL import Image

# ================= LIVE PREVIEW =================
# The form asks for a screenshot; the board sees "screenshot": true in its
# next /display reply (within 15s) and uploads its screen buffer here.
SCREEN_W, SCREEN_H = 320, 170
_PREVIEW = {"requested": False, "requested_at": 0, "png": None, "taken_at": 0, "screen": None}


def rgb565_to_png(raw, width=SCREEN_W, height=SCREEN_H):
    """Raw little-endian RGB565 pixels -> PNG bytes."""
    rgb = bytearray(width * height * 3)
    for p in range(width * height):
        v = raw[2 * p] | (raw[2 * p + 1] << 8)
        r, g, b = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
        rgb[3 * p] = (r << 3) | (r >> 2)
        rgb[3 * p + 1] = (g << 2) | (g >> 4)
        rgb[3 * p + 2] = (b << 3) | (b >> 2)
    out = io.BytesIO()
    Image.frombytes("RGB", (width, height), bytes(rgb)).save(out, "PNG")
    return out.getvalue()


def preview_status_body():
    return {
        "requested": _PREVIEW["requested"],
        "taken_at": _PREVIEW["taken_at"],
        "screen": _PREVIEW["screen"],
        "has_image": _PREVIEW["png"] is not None,
    }
