import math
import random

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SRC = "/mnt/vibefs/uploads/eeb45fff-12cb-4662-9a66-df41fbe448aa/f2ajOe6J-Website animation.jpg"
OUT = "/workspace/puzzle_animation.mp4"

W, H = 2022, 538
COLS, ROWS = 6, 2
PW, PH = W // COLS, H // ROWS
FPS = 30
STAGGER = 0.28
FLIGHT = 0.9
LEAD = 0.5
HOLD = 2.0
SEED = 42

M_UNIT = min(PW, PH)
A_NECK = 0.17 * M_UNIT
B_NECK = 0.10 * M_UNIT
L_NECK = 0.12 * M_UNIT
R_HEAD = 0.17 * M_UNIT
MARGIN = int(0.42 * M_UNIT) + 4


def ease_out_back(t):
    c1 = 1.70158
    c3 = c1 + 1
    u = t - 1
    return 1 + c3 * u**3 + c1 * u**2


def draw_tab(draw, cx, cy, nx, ny, color):
    px, py = -ny, nx
    a, b, ln, r = A_NECK, B_NECK, L_NECK, R_HEAD
    pts = [
        (cx + px * a, cy + py * a),
        (cx + px * b + nx * ln, cy + py * b + ny * ln),
        (cx - px * b + nx * ln, cy - py * b + ny * ln),
        (cx - px * a, cy - py * a),
    ]
    draw.polygon(pts, fill=color)
    hx, hy = cx + nx * (ln + 0.55 * r), cy + ny * (ln + 0.55 * r)
    draw.ellipse([hx - r, hy - r, hx + r, hy + r], fill=color)


def build_pieces(img):
    rng = random.Random(SEED)
    v_owner = {}
    for r in range(ROWS):
        for c in range(COLS - 1):
            v_owner[(r, c)] = rng.random() < 0.5
    h_owner = {}
    for r in range(ROWS - 1):
        for c in range(COLS):
            h_owner[(r, c)] = rng.random() < 0.5

    pieces = []
    for r in range(ROWS):
        for c in range(COLS):
            size2 = ((PW + 2 * MARGIN) * 2, (PH + 2 * MARGIN) * 2)
            mask = Image.new("L", size2, 0)
            d = ImageDraw.Draw(mask)
            d.rectangle(
                [2 * MARGIN, 2 * MARGIN, 2 * MARGIN + 2 * PW, 2 * MARGIN + 2 * PH],
                fill=255,
            )

            def add(ex, ey, nx, ny, owns_tab):
                cx = 2 * MARGIN + 2 * ex
                cy = 2 * MARGIN + 2 * ey
                color = 255 if owns_tab else 0
                draw_tab(d, cx, cy, nx, ny, color)

            if c > 0:
                owns = not v_owner[(r, c - 1)]
                add(0, PH / 2, -1, 0, owns)
            if c < COLS - 1:
                owns = v_owner[(r, c)]
                add(PW, PH / 2, 1, 0, owns)
            if r > 0:
                owns = not h_owner[(r - 1, c)]
                add(PW / 2, 0, 0, -1, owns)
            if r < ROWS - 1:
                owns = h_owner[(r, c)]
                add(PW / 2, PH, 0, 1, owns)

            mask = mask.resize((PW + 2 * MARGIN, PH + 2 * MARGIN), Image.LANCZOS)
            arr = np.asarray(mask).astype(np.float32) / 255.0

            crop = img.crop(
                (c * PW - MARGIN, r * PH - MARGIN, (c + 1) * PW + MARGIN, (r + 1) * PH + MARGIN)
            )
            crop_arr = np.asarray(crop).astype(np.float32)

            eroded = (
                np.asarray(mask.filter(ImageFilter.MinFilter(5))).astype(np.float32)
                / 255.0
            )
            band = np.clip(arr - eroded, 0, 1)[..., None]
            band_color = np.array([165, 165, 195], dtype=np.float32)
            k = band * 0.6
            crop_arr = crop_arr * (1 - k) + band_color * k

            rgba = np.dstack([crop_arr, arr[..., None] * 255]).astype(np.uint8)
            piece_img = Image.fromarray(rgba, "RGBA")

            pieces.append(
                {
                    "img": piece_img,
                    "target": (c * PW + PW / 2, r * PH + PH / 2),
                }
            )

    order = list(range(len(pieces)))
    rng.shuffle(order)
    diag = math.hypot(W / 2, H / 2)
    half = math.hypot(PW, PH) / 2 + MARGIN
    for i, idx in enumerate(order):
        p = pieces[idx]
        ang = rng.uniform(0, 2 * math.pi)
        dist = diag + half + 80 + rng.uniform(0, 260)
        sx = W / 2 + math.cos(ang) * dist
        sy = H / 2 + math.sin(ang) * dist * 0.6
        p["start"] = (sx, sy)
        p["rot0"] = rng.uniform(-70, 70)
        p["t0"] = LEAD + i * STAGGER
    return pieces


def build_background():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - W / 2) / (W / 2)
    dy = (yy - H / 2) / (H / 2)
    d = np.sqrt(dx * dx + dy * dy)
    v = np.clip(1 - d, 0, 1)[..., None]
    lo = np.array([7, 7, 11], dtype=np.float32)
    hi = np.array([24, 24, 34], dtype=np.float32)
    return Image.fromarray((lo + (hi - lo) * v).astype(np.uint8), "RGB")


def main():
    img = Image.open(SRC).convert("RGB").resize((W, H), Image.LANCZOS)
    img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
    pieces = build_pieces(img)
    bg = build_background()

    total = LEAD + len(pieces) * STAGGER + FLIGHT + HOLD
    n_frames = int(round(total * FPS))

    writer = imageio_ffmpeg.write_frames(
        OUT,
        (W, H),
        pix_fmt_in="rgb24",
        fps=FPS,
        codec="libx264",
        macro_block_size=1,
        output_params=["-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
    )
    writer.send(None)

    for f in range(n_frames):
        now = f / FPS
        frame = bg.copy()
        for p in pieces:
            t = (now - p["t0"]) / FLIGHT
            if t <= 0:
                continue
            t = min(t, 1.0)
            e = ease_out_back(t) if t < 1 else 1.0
            sx, sy = p["start"]
            tx, ty = p["target"]
            x = sx + (tx - sx) * e
            y = sy + (ty - sy) * e
            rot = p["rot0"] * (1 - e)
            alpha = min(1.0, t / 0.3)
            sprite = p["img"]
            if rot != 0:
                sprite = sprite.rotate(rot, expand=True, resample=Image.BICUBIC)
            if alpha < 1:
                a = sprite.getchannel("A").point(lambda v: int(v * alpha))
                sprite = sprite.copy()
                sprite.putalpha(a)
            frame.paste(sprite, (int(x - sprite.width / 2), int(y - sprite.height / 2)), sprite)
        writer.send(np.asarray(frame))
    writer.close()
    print("done", n_frames, "frames ->", OUT)


if __name__ == "__main__":
    main()
