import math
import random

import imageio_ffmpeg
import numpy as np
from PIL import Image

SRC = "/mnt/vibefs/uploads/eeb45fff-12cb-4662-9a66-df41fbe448aa/f2ajOe6J-Website animation.jpg"
OUT = "/workspace/atoms_animation.mp4"

W, H = 2016, 540
STEP = 6
GW, GH = W // STEP, H // STEP
N = GW * GH
FPS = 30
LEAD = 0.4
SPREAD = 2.8
FLIGHT = 1.3
TOTAL = 7.0
SEED = 7


def ease_out_cubic(t):
    return 1 - (1 - t) ** 3


def build_background():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - W / 2) / (W / 2)
    dy = (yy - H / 2) / (H / 2)
    d = np.sqrt(dx * dx + dy * dy)
    v = np.clip(1 - d, 0, 1)[..., None]
    lo = np.array([7, 7, 11], dtype=np.float32)
    hi = np.array([24, 24, 34], dtype=np.float32)
    return lo + (hi - lo) * v


def main():
    rng = random.Random(SEED)
    img = Image.open(SRC).convert("RGB").resize((W, H), Image.LANCZOS)
    arr = np.asarray(img, dtype=np.float32)
    blocks = arr.reshape(GH, STEP, GW, STEP, 3).mean(axis=(1, 3))
    X, Y = np.meshgrid(np.arange(GW) * STEP + STEP // 2, np.arange(GH) * STEP + STEP // 2)
    targets = np.stack([X.ravel(), Y.ravel()], axis=-1).astype(np.float32)
    colors = blocks.reshape(-1, 3)

    cx, cy = W / 2, H / 2
    diag = math.hypot(cx, cy)
    ang = np.random.RandomState(SEED).uniform(0, 2 * math.pi, N)
    outside = np.random.RandomState(SEED + 1).uniform(0, 1, N) < 0.65
    rad = np.where(outside, diag + 60 + np.random.RandomState(SEED + 2).uniform(0, 420, N), 0)
    sx = np.where(outside, cx + np.cos(ang) * rad, np.random.RandomState(SEED + 3).uniform(0, W, N))
    sy = np.where(outside, cy + np.sin(ang) * rad * 0.7, np.random.RandomState(SEED + 4).uniform(0, H, N))
    starts = np.stack([sx, sy], axis=-1).astype(np.float32)

    t0 = LEAD + np.random.RandomState(SEED + 5).uniform(0, SPREAD, N)
    glow = np.clip(colors * 0.35 + 0.65 * 235 + 45, 0, 255)

    bg = build_background()
    full = blocks.repeat(STEP, 0).repeat(STEP, 1)
    n_frames = int(round(TOTAL * FPS))

    writer = imageio_ffmpeg.write_frames(
        OUT,
        (W, H),
        pix_fmt_in="rgb24",
        fps=FPS,
        codec="libx264",
        macro_block_size=1,
        output_params=["-crf", "28", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
    )
    writer.send(None)

    frame = bg.copy()
    for f in range(n_frames):
        now = f / FPS
        frame[:] = bg
        t = (now - t0) / FLIGHT
        active = (t > 0) & (t < 1.15)

        landed = t >= 1
        if landed.any():
            grid = landed.reshape(GH, GW)[..., None].astype(np.float32)
            mask = grid.repeat(STEP, 0).repeat(STEP, 1)
            frame[:] = bg + (full - bg) * mask

        mov = active & (t > 0)
        if mov.any():
            idx = np.nonzero(mov)[0]
            tt = np.clip(t[idx], 0, 1)
            e = ease_out_cubic(tt)
            hx = np.rint(starts[idx, 0] + (targets[idx, 0] - starts[idx, 0]) * e).astype(int)
            hy = np.rint(starts[idx, 1] + (targets[idx, 1] - starts[idx, 1]) * e).astype(int)
            flash = np.clip((tt - 0.88) / 0.12, 0, 1)[:, None]
            c_main = np.clip(glow[idx] + flash * (255 - glow[idx]), 0, 255)

            for dy in (0, 1):
                for dx in (0, 1):
                    yy = hy + dy
                    xx = hx + dx
                    ok = (xx >= 0) & (xx < W) & (yy >= 0) & (yy < H)
                    frame[yy[ok], xx[ok]] = c_main[ok]

            for dt_w, alpha in ((0.09, 0.45), (0.18, 0.22)):
                ee = ease_out_cubic(np.clip(tt - dt_w / FLIGHT, 0, 1))
                tx = np.rint(starts[idx, 0] + (targets[idx, 0] - starts[idx, 0]) * ee).astype(int)
                ty = np.rint(starts[idx, 1] + (targets[idx, 1] - starts[idx, 1]) * ee).astype(int)
                ok = (tx >= 0) & (tx < W) & (ty >= 0) & (ty < H)
                frame[ty[ok], tx[ok]] = (
                    frame[ty[ok], tx[ok]] * (1 - alpha) + c_main[ok] * alpha
                )

        writer.send(np.clip(frame, 0, 255).astype(np.uint8))
    writer.close()
    print("done", n_frames, "frames ->", OUT)


if __name__ == "__main__":
    main()
