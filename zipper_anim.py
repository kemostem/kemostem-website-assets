import math

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

SRC = "/mnt/vibefs/uploads/eeb45fff-12cb-4662-9a66-df41fbe448aa/f2ajOe6J-Website animation.jpg"
OUT = "/workspace/zipper_animation.mp4"

W, H = 2022, 538
CY = H // 2
FPS = 30
TUG_END = 0.55
UNZIP = 3.9
FALL = 1.0
HOLD = 1.95
TOTAL = TUG_END + UNZIP + FALL + HOLD

P_START = 20
P_OPEN_END = W + 140
P_EXIT = W + 628
U_MAX = 560

FLAP = (26, 26, 38)
FLAP_EDGE = (52, 52, 70)
TOOTH_FILL = (205, 205, 218)
TOOTH_LINE = (95, 95, 112)
METAL = (192, 192, 206)
METAL_DARK = (118, 118, 136)
METAL_LINE = (78, 78, 92)
TAB_FILL = (200, 200, 214)
SPACING = 26
TW = 15
TH = 12

PIVOT_Y = CY + 88
G_OVER_L = 20.0
DAMP = 2.4
DRIVE_L = 100.0
SAMPLE = 12


def smoothstep(u):
    return u * u * (3 - 2 * u)


def slider_pos(t):
    if t < TUG_END:
        return P_START + 26 * math.sin(math.pi * t / TUG_END)
    if t < TUG_END + UNZIP:
        u = (t - TUG_END) / UNZIP
        return P_START + (P_OPEN_END - P_START) * smoothstep(u)
    ph = min(1.0, (t - TUG_END - UNZIP) / FALL)
    return P_OPEN_END + (P_EXIT - P_OPEN_END) * ph * ph


def fall_u(t):
    if t < TUG_END + UNZIP:
        return 0.0
    ph = min(1.0, (t - TUG_END - UNZIP) / FALL)
    return U_MAX * ph * ph


def sep_total(p, u, x):
    return min(float(H), max(0.0, H * (p - x) / W)) + u


def edge_points(p, u, mirror):
    pts = []
    for x in range(0, W + 1, SAMPLE):
        s = sep_total(p, u, x)
        y = CY - s / 2 if not mirror else CY + s / 2
        pts.append((x, y))
    return pts


def band_polygon(pts, offset, keep_above, mirror):
    vis = [(x, y) for x, y in pts if (y > -4 if not mirror else y < H + 4)]
    if len(vis) < 2:
        return None, None
    fill = [(0, 0)] + vis + [(W, 0)] if not mirror else [(0, H)] + vis + [(W, H)]
    band = vis + [(x, y + offset) for x, y in reversed(vis)]
    return fill, band


def rot(pts, ang, cx, cy):
    c, s = math.cos(ang), math.sin(ang)
    return [(cx + x * c - y * s, cy + x * s + y * c) for x, y in pts]


def pad(pts, pad_px):
    cx = sum(x for x, _ in pts) / len(pts)
    cy = sum(y for _, y in pts) / len(pts)
    out = []
    for x, y in pts:
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy) or 1.0
        out.append((x + dx / d * pad_px, y + dy / d * pad_px))
    return out


BODY = [
    (-82, -26), (-56, -52), (56, -52), (82, -26),
    (82, 26), (56, 52), (-56, 52), (-82, 26),
]
MOUTH = [(18, -30), (48, -30), (60, 0), (48, 30), (18, 30)]
TAB = [
    (-44, 30), (-20, 6), (20, 6), (44, 30),
    (44, 172), (20, 196), (-20, 196), (-44, 172),
]


def hole_pts():
    pts = []
    for i in range(22):
        a = 2 * math.pi * i / 22
        pts.append((19 * math.cos(a), 146 + 25 * math.sin(a)))
    return pts


def main():
    img = Image.open(SRC).convert("RGB").resize((W, H), Image.LANCZOS)
    n_frames = int(round(TOTAL * FPS))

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

    ang = 0.0
    ang_vel = 0.0
    dt = 1.0 / FPS
    p_hist = [slider_pos(-dt), slider_pos(0.0)]

    for f in range(n_frames):
        t = f / FPS
        p = slider_pos(t)
        u = fall_u(t)
        a = (p - 2 * p_hist[-1] + p_hist[-2]) * FPS * FPS
        p_hist.append(p)

        acc = -G_OVER_L * math.sin(ang) + (a / DRIVE_L) * math.cos(ang) - DAMP * ang_vel
        ang_vel = max(-3.0, min(3.0, ang_vel + acc * dt))
        ang = max(-1.3, min(1.3, ang + ang_vel * dt))

        frame = img.copy()
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)

        top_pts = edge_points(p, u, mirror=False)
        bot_pts = edge_points(p, u, mirror=True)
        top_fill, top_band = band_polygon(top_pts, 7, True, False)
        bot_fill, bot_band = band_polygon(bot_pts, -7, False, True)
        for band in (top_band, bot_band):
            if band:
                d.polygon(band, fill=(0, 0, 0, 110))
        frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(frame)

        for fill_pts in (top_fill, bot_fill):
            if fill_pts:
                draw.polygon(fill_pts, fill=FLAP)
        for line_pts in (top_pts, bot_pts):
            vis = [(x, y) for x, y in line_pts if -4 <= y <= H + 4]
            if len(vis) >= 2:
                draw.line(vis, fill=FLAP_EDGE, width=2)

        for i, x in enumerate(range(0, W, SPACING)):
            if x >= p - 2:
                if i % 2 == 0:
                    draw.rectangle([x, CY - TH, x + TW, CY - 1], fill=TOOTH_FILL, outline=TOOTH_LINE)
                else:
                    draw.rectangle([x, CY + 1, x + TW, CY + TH], fill=TOOTH_FILL, outline=TOOTH_LINE)
            else:
                s = sep_total(p, u, x)
                yt, yb = CY - s / 2, CY + s / 2
                if yt > -TH:
                    draw.rectangle([x, yt - TH, x + TW, yt - 1], fill=TOOTH_FILL, outline=TOOTH_LINE)
                if yb < H + TH:
                    draw.rectangle([x, yb + 1, x + TW, yb + TH], fill=TOOTH_FILL, outline=TOOTH_LINE)

        if -120 < p < W + 380:
            beta = max(-0.09, min(0.09, -a * 0.0001))
            body_w = rot(BODY, beta, 0, 0)
            draw.polygon([(p + x, CY + y) for x, y in pad(body_w, 5)], fill=METAL_LINE)
            draw.polygon([(p + x, CY + y) for x, y in body_w], fill=METAL)
            draw.polygon([(p + x, CY + y) for x, y in rot(MOUTH, beta, 0, 0)], fill=METAL_DARK)
            draw.rounded_rectangle([p - 9, CY + 46, p + 9, CY + 92], radius=6, fill=METAL, outline=METAL_LINE, width=2)

            tab_w = rot(TAB, ang, 0, 0)
            draw.polygon([(p + x, PIVOT_Y + y) for x, y in tab_w], fill=TAB_FILL, outline=METAL_LINE)
            draw.polygon([(p + x, PIVOT_Y + y) for x, y in rot(hole_pts(), ang, 0, 0)], fill=(28, 28, 38))

        writer.send(np.asarray(frame))
    writer.close()
    print("done", n_frames, "frames ->", OUT)


if __name__ == "__main__":
    main()
