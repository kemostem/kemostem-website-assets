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
TOTAL = 7.0

P_START = 20
P_END = 2.0 * W
FLAP = (26, 26, 38)
FLAP_EDGE = (52, 52, 70)
TOOTH_FILL = (205, 205, 218)
TOOTH_LINE = (95, 95, 112)
METAL = (188, 188, 200)
METAL_LINE = (70, 70, 85)
SPACING = 24
TW = 13
TH = 11


def smoothstep(u):
    return u * u * (3 - 2 * u)


def slider_pos(t):
    if t < TUG_END:
        return P_START + 26 * np.sin(np.pi * t / TUG_END)
    u = (t - TUG_END) / UNZIP
    return P_START + (P_END - P_START) * smoothstep(min(u, 1.0))


def sep_at(p, x):
    return max(0.0, min(float(H), H * (p - x) / W))


def main():
    img = Image.open(SRC).convert("RGB").resize((W, H), Image.LANCZOS)
    xs = np.arange(W, dtype=np.float32)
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

    for f in range(n_frames):
        t = f / FPS
        p = slider_pos(t)
        frame = img.copy()
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)

        s0 = sep_at(p, 0)
        y_top0 = CY - s0 / 2
        y_bot0 = CY + s0 / 2
        px = min(p, W)

        if p <= W:
            top_shadow = [(0, y_top0), (px, CY), (px, CY + 7), (0, y_top0 + 7)]
            bot_shadow = [(0, y_bot0), (px, CY), (px, CY - 7), (0, y_bot0 - 7)]
            top_poly = [(0, 0), (W, 0), (W, CY), (px, CY), (0, y_top0)]
            bot_poly = [(0, H), (W, H), (W, CY), (px, CY), (0, y_bot0)]
            top_line = [(0, y_top0), (px, CY)]
            bot_line = [(0, y_bot0), (px, CY)]
        else:
            x0 = p - W
            ytw = CY - H * x0 / (2 * W)
            ybw = CY + H * x0 / (2 * W)
            top_shadow = [(x0, 0), (W, ytw), (W, ytw + 7), (x0, 7)]
            bot_shadow = [(x0, H), (W, ybw), (W, ybw - 7), (x0, H - 7)]
            top_poly = [(x0, 0), (W, 0), (W, ytw)]
            bot_poly = [(x0, H), (W, H), (W, ybw)]
            top_line = [(x0, 0), (W, ytw)]
            bot_line = [(x0, H), (W, ybw)]

        for poly in (top_shadow, bot_shadow):
            d.polygon(poly, fill=(0, 0, 0, 110))
        frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(frame)

        draw.polygon(top_poly, fill=FLAP)
        draw.polygon(bot_poly, fill=FLAP)
        draw.line(top_line, fill=FLAP_EDGE, width=2)
        draw.line(bot_line, fill=FLAP_EDGE, width=2)

        for i, x in enumerate(range(0, W, SPACING)):
            if x >= p:
                if i % 2 == 0:
                    draw.rectangle([x, CY - TH, x + TW, CY - 1], fill=TOOTH_FILL, outline=TOOTH_LINE)
                else:
                    draw.rectangle([x, CY + 1, x + TW, CY + TH], fill=TOOTH_FILL, outline=TOOTH_LINE)
            else:
                yt = CY - sep_at(p, x) / 2
                yb = CY + sep_at(p, x) / 2
                draw.rectangle([x, yt - TH, x + TW, yt - 1], fill=TOOTH_FILL, outline=TOOTH_LINE)
                draw.rectangle([x, yb + 1, x + TW, yb + TH], fill=TOOTH_FILL, outline=TOOTH_LINE)

        if -20 <= p <= W:
            draw.rounded_rectangle([p - 17, CY - 14, p + 17, CY + 14], radius=6, fill=METAL, outline=METAL_LINE, width=3)
            draw.rectangle([p - 3, CY + 14, p + 3, CY + 24], fill=METAL, outline=METAL_LINE)
            draw.ellipse([p - 14, CY + 24, p + 14, CY + 52], outline=METAL, width=6)

        writer.send(np.asarray(frame))
    writer.close()
    print("done", n_frames, "frames ->", OUT)


if __name__ == "__main__":
    main()
