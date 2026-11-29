"""Generate the KINSHIP PWA icons (public/icons) with Pillow.

The mark is two overlapping rings on the brand teal: two people linked. Maskable icons keep the
mark inside the 80% safe zone. Run with the backend virtualenv, which already has Pillow:
``../.venv/bin/python scripts/make_icons.py``.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

TEAL = (21, 112, 115, 255)
CREAM = (252, 251, 247, 255)
OUT = Path(__file__).resolve().parent.parent / "public" / "icons"


def mark(size: int, *, maskable: bool) -> Image.Image:
    scale = 4
    big = size * scale
    image = Image.new("RGBA", (big, big), TEAL if maskable else (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if not maskable:
        draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=big // 5, fill=TEAL)
    safe = 0.62 if maskable else 0.74
    radius = big * safe / 4
    stroke = max(scale, round(big * 0.055))
    cy = big / 2
    for cx in (big / 2 - radius * 0.62, big / 2 + radius * 0.62):
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius), outline=CREAM, width=stroke
        )
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        mark(size, maskable=False).save(OUT / f"icon-{size}.png", optimize=True)
        mark(size, maskable=True).save(OUT / f"maskable-{size}.png", optimize=True)
    mark(180, maskable=True).convert("RGB").save(OUT / "apple-touch-icon.png", optimize=True)
    mark(48, maskable=False).save(OUT.parent / "favicon.png", optimize=True)


if __name__ == "__main__":
    main()
