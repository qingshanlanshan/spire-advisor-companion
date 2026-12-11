"""Draw workshop/images/cover.png, the Steam Workshop picture (512 x 512, under 1 MB): the box as it looks in
the game. Needs Pillow (not needed by the companion itself):  python tools/make_workshop_cover.py"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "workshop" / "images" / "cover.png"
FONTS = Path("C:/Windows/Fonts")
S = 2  # drawn at twice the size, then scaled down for smooth edges
W = H = 512 * S

BG = (11, 12, 16)
PANEL = (21, 23, 29)  # the box's own colours (bridge/Box.cs)
BORDER = (58, 63, 75)
TEXT = (226, 229, 236)
DIM = (139, 146, 160)
LINE = (52, 57, 68)
GOOD = (88, 196, 120)
BAD = (226, 98, 92)
GOLD = (233, 196, 106)


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size * S)


def gear(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, col: tuple) -> None:
    pts = []
    for i in range(32):
        a = i * math.pi / 16
        rr = r if (i // 2) % 2 == 0 else r * 0.72
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=col)
    d.ellipse((cx - r * 0.32, cy - r * 0.32, cx + r * 0.32, cy + r * 0.32), fill=PANEL)


def main() -> None:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    title, sub = font("segoeuib.ttf", 40), font("msyh.ttc", 19)
    d.text((W / 2, 70 * S), "SpireAdvisor", font=font("segoeui.ttf", 26), fill=DIM, anchor="mm")
    d.text((W / 2, 110 * S), "Companion", font=title, fill=TEXT, anchor="mm")
    d.text((W / 2, 150 * S), "why it picks what it picks · 为什么这样选", font=sub, fill=GOLD, anchor="mm")

    x0, y0, x1, y1 = 56 * S, 186 * S, 456 * S, 470 * S  # the box
    d.rounded_rectangle((x0, y0, x1, y1), radius=6 * S, fill=PANEL, outline=BORDER, width=2 * S)
    pad = 20 * S
    d.text((x0 + pad, y0 + 26 * S), "Card reward", font=font("segoeuib.ttf", 18), fill=TEXT, anchor="lm")
    gear(d, x1 - pad - 9 * S, y0 + 26 * S, 10 * S, DIM)
    d.line((x0 + pad, y0 + 48 * S, x1 - pad, y0 + 48 * S), fill=LINE, width=S)

    mid = x0 + 250 * S  # zero line of the bars
    rows = [("+2.1", 2.1, True, (150, 120)), ("+0.8", 0.8, False, (130,)), ("−1.4", -1.4, False, (110,))]
    y = y0 + 74 * S
    for label, v, pick, reasons in rows:
        if pick:
            d.polygon([(x0 + pad, y - 8 * S), (x0 + pad, y + 8 * S), (x0 + pad + 12 * S, y)], fill=GOLD)
        d.rounded_rectangle((x0 + pad + 22 * S, y - 7 * S, x0 + pad + 132 * S, y + 7 * S), radius=7 * S,
                            fill=TEXT if pick else DIM)  # the option's name, as a bar of text
        d.line((mid, y - 13 * S, mid, y + 13 * S), fill=LINE, width=S)
        L = abs(v) * 40 * S
        d.rectangle((mid, y - 8 * S, mid + L, y + 8 * S) if v > 0 else (mid - L, y - 8 * S, mid, y + 8 * S),
                    fill=GOOD if v > 0 else BAD)
        d.text((x1 - pad, y), label, font=font("segoeuib.ttf", 17), fill=GOOD if v > 0 else BAD, anchor="rm")
        y += 26 * S
        for w in reasons:
            d.ellipse((x0 + pad + 24 * S, y - 3 * S, x0 + pad + 30 * S, y + 3 * S), fill=DIM)
            d.rounded_rectangle((x0 + pad + 40 * S, y - 4 * S, x0 + pad + 40 * S + w * S, y + 4 * S),
                                radius=4 * S, fill=LINE)
            y += 20 * S
        y += 16 * S
    im = im.resize((512, 512), Image.LANCZOS)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    im.save(OUT, optimize=True)
    print(OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
