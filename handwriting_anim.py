import math

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

SRC = "/mnt/vibefs/uploads/eeb45fff-12cb-4662-9a66-df41fbe448aa/f2ajOe6J-Website animation.jpg"
OUT = "/workspace/handwriting_animation.mp4"

FPS = 30
LEAD = 0.3
WRITE_S = 5.0
LIFT_S = 0.07
FADE_S = 0.45
HOLD_S = 1.6
GRID = 3
BRUSH_R = 13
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
    start = np.lexsort((pts[:, 0], pts[:, 1]))[0]
    cur = int(start)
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
    a2 = np.asarray(img2).astype(np.float32)
    H2, W2 = a2.shape[:2]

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

    pos2 = (all_pts * 2).astype(np.float32)
    xi = np.rint(pos2[:, 0]).astype(int).clip(0, W2 - 1)
    yi = np.rint(pos2[:, 1]).astype(int).clip(0, H2 - 1)
    colors2 = a2[yi, xi]

    dy, dx = np.mgrid[-BRUSH_R : BRUSH_R + 1, -BRUSH_R : BRUSH_R + 1]
    keep = dy * dy + dx * dx <= BRUSH_R * BRUSH_R
    oy, ox = dy[keep], dx[keep]

    base_frame = np.zeros((H2, W2, 3), np.float32)
    total = int(round((T_WRITE + FADE_S + HOLD_S) * FPS))
    src_f = a2.astype(np.float32)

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
            if new_end > pointer:
                chunk = slice(pointer, new_end)
                cx = xi[chunk][:, None] + ox[None, :]
                cy = yi[chunk][:, None] + oy[None, :]
                ok = (cx >= 0) & (cx < W2) & (cy >= 0) & (cy < H2)
                base_frame[cy[ok], cx[ok]] = np.repeat(
                    colors2[chunk], ok.sum(axis=1), axis=0
                )
                pointer = new_end

        frame = base_frame
        f_fade = np.clip((now - T_WRITE) / FADE_S, 0, 1)
        if f_fade > 0:
            frame = frame * (1 - f_fade) + src_f * f_fade

        starts = tau[bounds[:-1]]
        ends = tau[bounds[1:] - 1] + 1.0 / speed
        lift = np.any((now >= ends[:-1]) & (now < starts[1:]))
        if now < T_WRITE and pointer < n and not lift:
            cxi, cyi = xi[min(pointer, n - 1)], yi[min(pointer, n - 1)]
            overlay = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
            d = ImageDraw.Draw(overlay)
            col = tuple(int(v) for v in colors2[min(pointer, n - 1)])
            d.ellipse([cxi - 16, cyi - 16, cxi + 16, cyi + 16], fill=col + (80,))
            d.ellipse([cxi - 6, cyi - 6, cxi + 6, cyi + 6], fill=(255, 255, 255, 220))
            frame = Image.alpha_composite(
                Image.fromarray(np.clip(frame, 0, 255).astype(np.uint8), "RGB").convert("RGBA"),
                overlay,
            ).convert("RGB")

        writer.send(np.clip(frame, 0, 255).astype(np.uint8))
    writer.close()
    print(f"done {total} frames, {n} pen samples, write ends {T_WRITE:.2f}s -> {OUT}")


if __name__ == "__main__":
    main()
