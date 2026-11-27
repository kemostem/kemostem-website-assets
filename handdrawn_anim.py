import math
import re

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

SVG = "/workspace/stem_help_writing.svg"
OUT = "/workspace/handdrawn_writing.mp4"

VW, VH = 1200, 360
SCALE = 2022 / VW
SS = 2
W, H = 2022, 606
FPS = 30
LEAD = 0.25
TIME_SCALE = 1.5
HOLD_S = 1.6
BG = (0, 0, 0)


def flatten(d):
    subpaths = []
    tokens = re.findall(r"([MLCZ])|(-?\d+\.?\d*)", d)
    cur = None
    cmd = None
    nums = []
    pts = []

    def flush_curve(p0, c1, c2, p1):
        t = np.linspace(0, 1, 24)[:, None]
        return (
            (1 - t) ** 3 * np.array(p0)
            + 3 * t * (1 - t) ** 2 * np.array(c1)
            + 3 * t**2 * (1 - t) * np.array(c2)
            + t**3 * np.array(p1)
        ).tolist()

    for tok_cmd, tok_num in tokens:
        if tok_cmd:
            if cmd == "C" and len(nums) >= 6:
                pts.extend(flush_curve(cur, nums[0:2], nums[2:4], nums[4:6]))
                cur = nums[4:6]
            elif cmd == "L" and len(nums) >= 2:
                pts.append(nums[0:2])
                cur = nums[0:2]
            elif cmd == "M" and len(nums) >= 2:
                if len(pts) > 1:
                    subpaths.append(pts)
                pts = [nums[0:2]]
                cur = nums[0:2]
            cmd = tok_cmd
            nums = []
        else:
            nums.append(float(tok_num))
    if cmd == "C" and len(nums) >= 6:
        pts.extend(flush_curve(cur, nums[0:2], nums[2:4], nums[4:6]))
    elif cmd == "L" and len(nums) >= 2:
        pts.append(nums[0:2])
    if len(pts) > 1:
        subpaths.append(pts)
    return subpaths


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


def ease_out_back(t):
    c1 = 1.70158
    c3 = c1 + 1
    u = t - 1
    return 1 + c3 * u**3 + c1 * u**2


def main():
    text = open(SVG).read()
    strokes = []
    dot = None
    for m in re.finditer(r'<path class="stroke"[^>]*/>', text):
        tag = m.group(0)
        d = re.search(r' d="([^"]+)"', tag).group(1)
        color = re.search(r'stroke="([^"]+)"', tag).group(1)
        width = float(re.search(r'stroke-width="([^"]+)"', tag).group(1))
        delay = float(re.search(r"--d:([\d.]+)s", tag).group(1))
        dur = float(re.search(r"--t:([\d.]+)s", tag).group(1))
        tm = re.search(r'transform="translate\(([-\d. ]+)\)"', tag)
        tr = [float(v) for v in tm.group(1).split()] if tm else (0.0, 0.0)
        subpaths = [
            [[p[0] + tr[0], p[1] + tr[1]] for p in sp] for sp in flatten(d)
        ]
        cum = []
        acc = 0
        for sp in subpaths:
            seg = np.linalg.norm(np.diff(np.array(sp, float), axis=0), axis=1)
            cs = np.concatenate([[0], np.cumsum(seg)])
            cum.append((np.array(sp, float), cs, acc))
            acc += cs[-1]
        strokes.append(
            {"sub": cum, "len": acc, "color": color, "w": width,
             "t0": LEAD + delay * TIME_SCALE, "t1": LEAD + (delay + dur) * TIME_SCALE}
        )
    md = re.search(r'<circle class="dot"[^>]*/>', text).group(0)
    dot = {
        "cx": float(re.search(r'cx="([^"]+)"', md).group(1)),
        "cy": float(re.search(r'cy="([^"]+)"', md).group(1)),
        "r": float(re.search(r'r="([^"]+)"', md).group(1)),
        "color": re.search(r'fill="([^"]+)"', md).group(1),
        "t0": LEAD + float(re.search(r"--d:([\d.]+)s", md).group(1)) * TIME_SCALE,
        "dur": 0.45,
    }
    T_END = max(s["t1"] for s in strokes)
    total = int(round((T_END + HOLD_S) * FPS))
    RW, RH = int(W * SS), int(H * SS)

    writer = imageio_ffmpeg.write_frames(
        OUT,
        (W, H),
        pix_fmt_in="rgb24",
        fps=FPS,
        codec="libx264",
        macro_block_size=1,
        output_params=["-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
    )
    writer.send(None)

    for f in range(total):
        now = f / FPS
        img = Image.new("RGB", (RW, RH), BG)
        d = ImageDraw.Draw(img)

        def tx(pt):
            return ((pt[0] + 38) * SCALE * SS, pt[1] * SCALE * SS)

        tip = None
        for s in strokes:
            prog = (now - s["t0"]) / (s["t1"] - s["t0"])
            prog = max(0.0, min(1.0, prog))
            if prog <= 0:
                continue
            limit = s["len"] * prog
            color = s["color"]
            width = int(s["w"] * SCALE * SS)
            for sp, cs, base in s["sub"]:
                hi = limit - base
                if hi <= 0:
                    break
                pts = [sp[0]]
                for j in range(1, len(sp)):
                    if cs[j] <= hi:
                        pts.append(sp[j])
                    else:
                        t = (hi - cs[j - 1]) / (cs[j] - cs[j - 1])
                        pts.append(sp[j - 1] + t * (sp[j] - sp[j - 1]))
                        break
                ptx = [tx(p) for p in pts]
                if len(ptx) >= 2:
                    d.line(ptx, fill=color, width=width, joint="curve")
                r = width / 2
                for p in (ptx[0], ptx[-1]):
                    d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=color)
                if prog < 1:
                    tip = ptx[-1]

        dp = (now - dot["t0"]) / dot["dur"]
        if 0 < dp < 1:
            sc = max(0.0, ease_out_back(min(dp, 1.0)))
        elif dp >= 1:
            sc = 1.0
        else:
            sc = 0.0
        if sc > 0:
            r = dot["r"] * sc * SCALE * SS
            px, py = tx((dot["cx"], dot["cy"]))
            d.ellipse([px - r, py - r, px + r, py + r], fill=dot["color"])

        if tip is not None:
            glow = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow)
            col = strokes[0]["color"]
            for s in strokes:
                if now >= s["t0"] and now < s["t1"]:
                    col = s["color"]
                    break
            rgb = hex2rgb(col)
            gd.ellipse([tip[0] - 34, tip[1] - 34, tip[0] + 34, tip[1] + 34], fill=rgb + (70,))
            gd.ellipse([tip[0] - 11, tip[1] - 11, tip[0] + 11, tip[1] + 11], fill=(255, 255, 255, 210))
            img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")

        writer.send(np.asarray(img.resize((W, H), Image.LANCZOS)))
    writer.close()
    print(f"done {total} frames -> {OUT}")


if __name__ == "__main__":
    main()
