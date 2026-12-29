"""Crop the official lockup and emit favicon/app icon assets."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "public" / "muju-rocket-logo.png"
PUBLIC = ROOT / "public"
APP = ROOT / "app"


def bbox_nonblack(im: Image.Image, threshold: int = 18) -> tuple[int, int, int, int]:
    rgba = im.convert("RGBA")
    pixels = rgba.load()
    w, h = rgba.size
    min_x, min_y, max_x, max_y = w, h, 0, 0
    found = False
    for y in range(h):
        for x in range(w):
            r, g, b, a = pixels[x, y]
            if a > 8 and (r > threshold or g > threshold or b > threshold):
                found = True
                if x < min_x:
                    min_x = x
                if y < min_y:
                    min_y = y
                if x > max_x:
                    max_x = x
                if y > max_y:
                    max_y = y
    if not found:
        return (0, 0, w, h)
    pad = 12
    return (
        max(0, min_x - pad),
        max(0, min_y - pad),
        min(w, max_x + 1 + pad),
        min(h, max_y + 1 + pad),
    )


def square_pad(im: Image.Image, fill=(0, 0, 0, 255)) -> Image.Image:
    w, h = im.size
    side = max(w, h)
    canvas = Image.new("RGBA", (side, side), fill)
    canvas.paste(im, ((side - w) // 2, (side - h) // 2), im)
    return canvas


def emblem_crop(im: Image.Image) -> Image.Image:
    """Keep the shield/rocket (upper ~62% of the cropped lockup)."""
    w, h = im.size
    return im.crop((0, 0, w, int(h * 0.62)))


def main() -> None:
    src = Image.open(SRC).convert("RGBA")
    cropped = src.crop(bbox_nonblack(src))
    emblem = square_pad(emblem_crop(cropped))

    PUBLIC.mkdir(exist_ok=True)
    APP.mkdir(exist_ok=True)

    icon = emblem.resize((192, 192), Image.Resampling.LANCZOS)
    icon.save(APP / "icon.png", "PNG")
    apple = emblem.resize((180, 180), Image.Resampling.LANCZOS)
    apple.save(APP / "apple-icon.png", "PNG")

    ico_sizes = [(16, 16), (32, 32), (48, 48)]
    ico_frames = [emblem.resize(size, Image.Resampling.LANCZOS) for size in ico_sizes]
    ico_frames[0].save(
        PUBLIC / "favicon.ico",
        format="ICO",
        sizes=ico_sizes,
        append_images=ico_frames[1:],
    )
    print("wrote", APP / "icon.png", APP / "apple-icon.png", PUBLIC / "favicon.ico")
    print("source", SRC.stat().st_size, "icon", (APP / "icon.png").stat().st_size)


if __name__ == "__main__":
    main()
