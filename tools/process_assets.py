#!/usr/bin/env python3
"""Asset pipeline for the Oil Tycoon sim.

1. Chroma-key raw AI sprites (magenta bg) -> transparent PNG, autocrop,
   downscale onto fixed-size canvases -> assets/sprites/.
2. Procedurally build 32x32 ground tiles + sky gradient -> assets/tiles/.
3. Build a contact-sheet preview -> assets/preview_assets.png.
Run:  .venv/bin/python tools/process_assets.py
"""
from __future__ import annotations

import os
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "assets", "sprites", "raw")
SPR = os.path.join(ROOT, "assets", "sprites")
TIL = os.path.join(ROOT, "assets", "tiles")

# name -> (target canvas w, h)
SPRITES = {
    "pumpjack":     (128, 96),
    "derrick":      (128, 160),
    "storage_tank": (112, 96),
    "refinery":     (160, 112),
    "tanker_truck": (160, 96),
    "oil_drop":     (32, 32),
}


def chroma_key(img: Image.Image) -> Image.Image:
    """Remove magenta background, despill pink fringes, return RGBA."""
    rgba = np.asarray(img.convert("RGBA")).astype(np.int16)
    r, g, b, a = rgba[..., 0], rgba[..., 1], rgba[..., 2], rgba[..., 3]
    bg = (r > g + 45) & (b > g + 45)
    a = np.where(bg, 0, 255)
    # despill remaining pinkish edge pixels
    pink = (~bg) & (r > g + 20) & (b > g + 20)
    r = np.where(pink, g + (r - g) // 3, r)
    b = np.where(pink, g + (b - g) // 3, b)
    out = np.stack([r, g, b, a], axis=-1).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def process_sprite(name: str, tw: int, th: int) -> Image.Image:
    img = chroma_key(Image.open(os.path.join(RAW, f"{name}_raw.png")))
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    # integer-ish downscale that fits the canvas
    w, h = img.size
    k = max(max(1, -(-w // tw)), -(-h // th))  # smallest k so w/k<=tw, h/k<=th
    if k > 1:
        img = img.resize((max(1, round(w / k)), max(1, round(h / k))), Image.LANCZOS)
    a = np.asarray(img).copy()
    a[..., 3] = np.where(a[..., 3] > 127, 255, 0)
    # kill rgb halo on fully transparent pixels
    a[a[..., 3] == 0] = 0
    img = Image.fromarray(a, "RGBA").quantize(colors=48, method=Image.FASTOCTREE).convert("RGBA")
    canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    canvas.paste(img, ((tw - img.width) // 2, (th - img.height) // 2), img)
    return canvas


# ---------------------------------------------------------------- tiles
def speckle(w: int, h: int, base, dark, light, seed: int, p=(0.72, 0.14, 0.14)) -> np.ndarray:
    rng = np.random.default_rng(seed)
    choice = rng.choice(3, size=(h, w), p=p)
    pal = np.array([base, dark, light], dtype=np.uint8)
    return pal[choice]


def blobs(arr: np.ndarray, seed: int, colors, n: int, size=(1, 3)) -> None:
    rng = np.random.default_rng(seed)
    h, w = arr.shape[:2]
    for _ in range(n):
        y = rng.integers(0, h); x = rng.integers(0, w)
        s = int(rng.integers(size[0], size[1] + 1))
        y2, x2 = min(h, y + s), min(w, x + s)
        arr[y:y2, x:x2] = colors[int(rng.integers(0, len(colors)))]


def crack_lines(arr: np.ndarray, seed: int, color, n: int) -> None:
    rng = np.random.default_rng(seed)
    h, w = arr.shape[:2]
    for _ in range(n):
        y, x = int(rng.integers(0, h)), int(rng.integers(0, w))
        for _ in range(int(rng.integers(6, 14))):
            arr[y % h, x % w] = color
            dy, dx = rng.integers(-1, 2), rng.integers(-1, 2)
            y, x = y + dy, x + dx


def make_tiles() -> dict[str, Image.Image]:
    T = 32
    tiles: dict[str, Image.Image] = {}

    dirt = speckle(T, T, (122, 82, 48), (98, 62, 36), (146, 104, 64), 1)
    tiles["dirt"] = dirt

    grass = dirt.copy()
    rng = np.random.default_rng(2)
    top = np.array([94, 158, 58], dtype=np.uint8)
    dark = np.array([70, 124, 44], dtype=np.uint8)
    light = np.array([122, 184, 76], dtype=np.uint8)
    for x in range(T):
        d = int(rng.integers(5, 9))
        grass[:d, x] = top
        grass[d, x] = dark if rng.random() < 0.6 else light
    blades = rng.random((T, T)) < 0.05
    grass[:6][blades[:6]] = light
    tiles["grass"] = grass

    clay = speckle(T, T, (163, 74, 42), (138, 58, 32), (186, 96, 58), 3)
    tiles["clay"] = clay

    sed = speckle(T, T, (192, 122, 60), (166, 98, 46), (214, 148, 80), 4)
    blobs(sed, 5, [(150, 90, 50), (222, 166, 100)], 12, (2, 3))
    tiles["sediment"] = sed

    rock = speckle(T, T, (138, 141, 146), (110, 113, 118), (162, 166, 172), 6)
    crack_lines(rock, 7, (86, 89, 94), 3)
    tiles["bedrock"] = rock

    oil = speckle(T, T, (70, 66, 72), (52, 50, 56), (92, 88, 96), 8)
    blobs(oil, 9, [(22, 20, 26)], 10, (2, 4))
    rng = np.random.default_rng(10)
    for _ in range(6):  # glossy highlight dots on oil blobs
        y, x = int(rng.integers(0, 30)), int(rng.integers(0, 30))
        if (oil[y, x] == (22, 20, 26)).all():
            oil[y, x] = (190, 200, 214)
    tiles["oil_rock"] = oil

    return {k: Image.fromarray(v, "RGB") for k, v in tiles.items()}


def make_sky(w: int = 960, h: int = 160) -> Image.Image:
    top = np.array([58, 45, 85], dtype=float)      # dusk purple
    bot = np.array([232, 162, 92], dtype=float)    # warm horizon
    t = np.linspace(0.0, 1.0, h)[:, None, None]
    grad = (top[None, None, :] * (1 - t) + bot[None, None, :] * t)
    grad = np.repeat(grad, w, axis=1).astype(np.uint8)
    return Image.fromarray(grad, "RGB")


# ------------------------------------------------------------ contact sheet
def contact_sheet(sprites: dict[str, Image.Image], tiles: dict[str, Image.Image]) -> Image.Image:
    BG = (24, 20, 28)
    pad = 16
    row1_h = 128
    row2_h = 208
    W = pad + sum(t.width * 4 + pad for t in tiles.values()) + 8
    row2_w = pad + sum(s.width + pad for s in sprites.values()) + 8
    W = max(W, row2_w)
    H = pad + row1_h + pad + row2_h + pad
    sheet = Image.new("RGB", (W, H), BG)
    x = pad
    for t in tiles.values():
        up = t.resize((t.width * 4, t.height * 4), Image.NEAREST)
        sheet.paste(up, (x, pad))
        x += up.width + pad
    x = pad
    for s in sprites.values():
        k = min(1.0, row2_h / s.height)
        im = s.resize((max(1, int(s.width * k)), max(1, int(s.height * k))), Image.NEAREST)
        sheet.paste(im, (x, pad + row1_h + pad + (row2_h - im.height) // 2), im)
        x += im.width + pad
    return sheet


def main() -> None:
    os.makedirs(SPR, exist_ok=True)
    os.makedirs(TIL, exist_ok=True)
    sprites = {}
    for name, (tw, th) in SPRITES.items():
        img = process_sprite(name, tw, th)
        img.save(os.path.join(SPR, f"{name}.png"))
        sprites[name] = img
        print(f"sprite {name}.png  {tw}x{th}")
    tiles = make_tiles()
    for name, img in tiles.items():
        img.save(os.path.join(TIL, f"{name}.png"))
        print(f"tile   {name}.png  32x32")
    sky = make_sky()
    sky.save(os.path.join(TIL, "sky.png"))
    print(f"tile   sky.png  {sky.width}x{sky.height}")
    contact_sheet(sprites, tiles).save(os.path.join(ROOT, "assets", "preview_assets.png"))
    print("preview assets/preview_assets.png written")


if __name__ == "__main__":
    main()
