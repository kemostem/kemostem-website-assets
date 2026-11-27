import math
import re

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

SRC = "/mnt/vibefs/uploads/eeb45fff-12cb-4662-9a66-df41fbe448aa/f2ajOe6J-Website animation.jpg"
OUT = "/workspace/writing_reveal.mp4"

FPS = 30
LEAD = 0.3
WRITE_S = 5.0
LIFT_S = 0.07
HOLD_S = 1.8
GRID = 3
BRUSH_R = 14
SEED = 3


def glyph_runs(colmask):
    runs = []
    x = 0
    W = len(colmask)
    while x < W:
        if colmask[x]:
            x0 = x
            while x < W and colmask[x]:
                x += 1
            if x - x0 >= 3:
                runs.append((x0, x))
        else:
            x += 1
    return runs


def nn_path(pts):
    n = len(pts)
    visited = np.zeros(n, bool)
    order = []
    cur = int(np.lexsort((pts[:, 0], pts[:, 1]))[0])
    for _ in range(n):
        order.append(cur)
        visited[cur] = True
        d = ((pts - pts[cur]) ** 2).sum(axis=1)
        d[visited] = np.inf
        nxt = int(np.argmin(d))
        if not np.isfinite(d[nxt]):
            break
        cur = nxt
    return np.array(order, dtype=int)


def main():
    img1 = Image.open(SRC).convert("RGB")
    a1 = np.asarray(img1).astype(np.int16)
    R, G, B = a1[..., 0], a1[..., 1], a1[..., 2]
    mask = ((B > 80) & (B > R + 25)) | ((R > 80) & (R > B + 25))

    img2 = img1.resize((img1.width * 2, img1.height * 2), Image.LANCZOS)
    src = np.asarray(img2).astype(np.float32)
    H2, W2 = src.shape[:2]

    runs = glyph_runs(mask.any(axis=0))
    paths = []
    for x0, x1 in runs:
        sub = mask[:, x0:x1]
        ys, xs = np.nonzero(sub[::GRID, ::GRID])
        if len(ys) == 0:
            continue
        pts = np.stack([x0 + xs * GRID, ys * GRID], axis=1).astype(np.float32)
        paths.append(pts[nn_path(pts)])

    all_pts = np.concatenate(paths, axis=0)
    n = len(all_pts)
    speed = n / WRITE_S
    bounds = np.cumsum([0] + [len(p) for p in paths])

    tau = np.empty(n, dtype=np.float32)
    t = LEAD
    for i in range(len(paths)):
        i0, i1 = bounds[i], bounds[i + 1]
        tau[i0:i1] = t + np.arange(i1 - i0) / speed
        t = tau[i1 - 1] + LIFT_S
    T_WRITE = t

    px = (all_pts[:, 0] * 2).astype(int)
    py = (all_pts[:, 1] * 2).astype(int)

    dy, dx = np.mgrid[-BRUSH_R : BRUSH_R + 1, -BRUSH_R : BRUSH_R + 1]
    dist = np.sqrt(dy * dy + dx * dx)
    kern = np.clip(1.4 * (1 - dist / BRUSH_R), 0, 1)
    kdy, kdx, kw = dy[kern > 0], dx[kern > 0], kern[kern > 0]

    reveal = np.zeros((H2, W2), np.float32)
    starts_t = tau[bounds[:-1]]
    ends_t = tau[bounds[1:] - 1] + 1.0 / speed

    total = int(round((T_WRITE + HOLD_S) * FPS))
    writer = imageio_ffmpeg.write_frames(
        OUT,
        (W2, H2),
        pix_fmt_in="rgb24",
        fps=FPS,
        codec="libx264",
        macro_block_size=1,
        output_params=["-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
    )
    writer.send(None)

    pointer = 0
    for f in range(total):
        now = f / FPS
        if pointer < n and tau[pointer] <= now:
            new_end = int(np.searchsorted(tau, now, side="right"))
            for i in range(pointer, new_end):
                yy = py[i] + kdy
                xx = px[i] + kdx
                ok = (yy >= 0) & (yy < H2) & (xx >= 0) & (xx < W2)
                reveal[yy[ok], xx[ok]] = np.maximum(
                    reveal[yy[ok], xx[ok]], kw[ok]
                )
            pointer = new_end

        frame = (src * reveal[..., None]).astype(np.uint8)

        lift = bool(np.any((now >= ends_t[:-1]) & (now < starts_t[1:])))
        if now < T_WRITE and pointer < n and not lift:
            cxi, cyi = int(px[min(pointer, n - 1)]), int(py[min(pointer, n - 1)])
            col = tuple(int(v) for v in src[cyi, cxi])
            overlay = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
            d = ImageDraw.Draw(overlay)
            d.ellipse([cxi - 30, cyi - 30, cxi + 30, cyi + 30], fill=col + (75,))
            d.ellipse([cxi - 10, cyi - 10, cxi + 10, cyi + 10], fill=(255, 255, 255, 215))
            frame = np.asarray(
                Image.alpha_composite(
                    Image.fromarray(frame, "RGB").convert("RGBA"), overlay
                ).convert("RGB")
            )

        writer.send(frame)
    writer.close()
    print(f"done {total} frames, {n} pen samples, write ends {T_WRITE:.2f}s -> {OUT}")


if __name__ == "__main__":
    main()
