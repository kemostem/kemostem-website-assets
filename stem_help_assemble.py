#!/usr/bin/env python3
"""
Particles swarm together until your image is formed, then export to MP4.

Usage:
    python3 stem_help_assemble.py Website_animation.jpg stem_help.mp4

Requires:  pip install pillow numpy     and     ffmpeg on your PATH
"""
import subprocess
import sys

import numpy as np
from PIL import Image

SRC = sys.argv[1] if len(sys.argv) > 1 else "Website_animation.jpg"
OUT = sys.argv[2] if len(sys.argv) > 2 else "stem_help.mp4"

FPS = 30
ASSEMBLE_S = 3.6   # seconds for the swarm to settle
HOLD_S = 1.8       # seconds the finished image stays on screen
FADE_S = 0.6       # crossfade from particles to the crisp image
STEP = 3           # sampling grid (smaller = more particles, slower)
SEED = 7

rng = np.random.default_rng(SEED)

img = Image.open(SRC).convert("RGB")
W, H = img.size
W2, H2 = W + (W % 2), H + (H % 2)          # h264 needs even dimensions
base = np.zeros((H2, W2, 3), np.uint8)
base[:H, :W] = np.asarray(img)

# ---- sample bright pixels as particle targets -------------------------------
ys, xs = np.mgrid[0:H:STEP, 0:W:STEP]
ys, xs = ys.ravel(), xs.ravel()
cols = base[ys, xs].astype(np.float32)
keep = cols.sum(axis=1) > 150
ys, xs, cols = ys[keep], xs[keep], cols[keep]
n = len(xs)

# ---- per-particle start position, curve, delay ------------------------------
ang = rng.uniform(0, 2 * np.pi, n)
rad = rng.uniform(300, 1200, n)
sx = W / 2 + np.cos(ang) * rad * 1.3
sy = H / 2 + np.sin(ang) * rad * 0.7
sw = rng.uniform(-1.1, 1.1, n)
delay = rng.uniform(0, 0.45, n)
dx, dy = xs - sx, ys - sy


def ease(t):
    return 1 - (1 - t) ** 4


def render(t):
    """Return one RGB frame at time t (seconds)."""
    k = np.clip((t / ASSEMBLE_S - delay) / (1 - 0.45), 0, 1)
    e = ease(k)
    curve = (1 - e) * e * 4 * sw
    x = sx + dx * e - dy * curve * 0.25
    y = sy + dy * e + dx * curve * 0.25
    alpha = (0.25 + 0.75 * e)[:, None]
    c = (cols * alpha).astype(np.uint8)

    frame = np.zeros((H2, W2, 3), np.uint8)
    xi, yi = np.round(x).astype(int), np.round(y).astype(int)
    for oy in range(STEP):
        for ox in range(STEP):
            px, py = xi + ox - 1, yi + oy - 1
            ok = (px >= 0) & (px < W2) & (py >= 0) & (py < H2)
            frame[py[ok], px[ok]] = c[ok]

    # crossfade to the crisp original once everything has landed
    f = np.clip((t - ASSEMBLE_S) / FADE_S, 0, 1)
    if f > 0:
        frame = (frame * (1 - f) + base * f).astype(np.uint8)
    return frame


total = int((ASSEMBLE_S + FADE_S + HOLD_S) * FPS)

ff = subprocess.Popen(
    [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W2}x{H2}", "-r", str(FPS),
        "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-preset", "medium",
        "-movflags", "+faststart", OUT,
    ],
    stdin=subprocess.PIPE,
)

for i in range(total):
    ff.stdin.write(render(i / FPS).tobytes())
ff.stdin.close()
ff.wait()
print(f"Wrote {OUT}  ({total} frames, {W2}x{H2}, {FPS} fps)")
