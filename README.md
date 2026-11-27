# Website Assets

## puzzle_animation.mp4

A 6.8-second animation of the "STEM HELP!" logo being assembled as a jigsaw
puzzle. The pieces fly in one by one with a snap-into-place motion and end on
the seamless completed logo.

- Resolution: 2022 x 538 (2x, retina-friendly)
- Frame rate: 30 fps
- Duration: ~6.8 s
- Codec: H.264 (MP4), web-optimized with faststart
- Size: ~390 KB

### Using it on your website

```html
<video autoplay muted loop playsinline width="1011" height="269">
  <source src="puzzle_animation.mp4" type="video/mp4" />
</video>
```

- `muted` is required for `autoplay` to work in all browsers.
- Remove `loop` if you want it to play once and stop on the completed logo.

`puzzle_animation_preview.webp` is a looping animated WebP version (~270 KB)
if you prefer a plain image tag:

```html
<img src="puzzle_animation_preview.webp" width="1011" height="269" alt="STEM HELP!" />
```

## puzzle_anim.py

The Python script that generated the animation. Requirements:
`pip install pillow numpy imageio-ffmpeg`

You can tweak the constants at the top of the file:

- `COLS`, `ROWS` — puzzle grid (6 x 2 by default)
- `STAGGER` — delay between pieces flying in
- `FLIGHT` — how long each piece takes to land
- `HOLD` — how long the finished logo stays on screen
- `SEED` — changes the random tab shapes and piece order

## zipper_animation.mp4

A 7.4-second zipper-reveal with a large jacket-style handle: the logo starts hidden behind two dark panels with a
closed metal zipper across the middle. The slider tugs, then travels across,
peeling the panels apart in a widening wedge that reveals the image, ending on
the clean full logo.

- Resolution: 2022 x 538, 30 fps, ~7.4 s, H.264 (MP4)
- `zipper_animation_preview.webp` is the looping animated WebP version.

Same embed snippets as above (rename the `src` file accordingly).

## zipper_anim.py

Generator script (same dependencies). Constants at the top:

- `UNZIP` — how long the slider takes to travel across
- `TOTAL` — total duration including the hold on the final image
- `SPACING`, `TW`, `TH` — zipper tooth size
- `FLAP` — panel color

## atoms_animation.mp4

A 7-second formation animation: ~30,000 glowing particle "atoms" drift in from
the darkness (with motion trails) and snap into a pixel grid, assembling the
logo. Each particle flashes white as it lands and takes on its true color.

- Resolution: 2016 x 540, 30 fps, ~7 s, H.264 (MP4)
- `atoms_animation_preview.webp` is the looping animated WebP version.

## atoms_anim.py

Generator script (same dependencies). Constants at the top:

- `STEP` — particle/pixel size (6 px; smaller = more particles, finer detail)
- `SPREAD` — how spread out the particle arrival times are
- `FLIGHT` — how long each particle travels
- `TOTAL` — total duration including the hold
- `SEED` — changes the scatter pattern

## stem_help.mp4

A 6-second swarm assembly (script by a friend): bright pixels of the logo
swarm in from the darkness along curved paths, forming the text, then
crossfade into the crisp original image.

- Resolution: 1012 x 270 (native), 30 fps, ~6 s, H.264 (MP4)

## stem_help_assemble.py

The generator for the above. Usage:

    python3 stem_help_assemble.py <image> <output.mp4>

Tune: `ASSEMBLE_S`, `HOLD_S`, `FADE_S`, `STEP` (particle grid), `SEED`.

## handwriting_animation.mp4

A 7.9-second handwriting animation: the logo writes itself, stroke by stroke
(S, then T, then E...), with a glowing pen cursor at the stroke tip, ending
with a crisp crossfade to the original image.

- Resolution: 2022 x 538, 30 fps, ~7.9 s, H.264 (MP4), ~340 KB
- `handwriting_animation_preview.webp` is the looping animated WebP version.

## handwriting_anim.py

Generator script. The pen path is computed by tracing each glyph with a
greedy nearest-neighbor walk, so the strokes follow the letter shapes.
Constants at the top:

- `WRITE_S` — target duration of the writing phase
- `LIFT_S` — pause between letters (pen lift)
- `GRID` — sampling grid for the pen path (smaller = more detailed strokes)
- `BRUSH_R` — ink brush radius


## handdrawn_writing.mp4

The mobile-hero SVG style as a video: the same hand-drawn letter paths
(chunky blue marker strokes, rounded ends) write themselves letter by
letter, the red exclamation mark pops in, the little arrow flourish draws
itself last, with a soft glow at the pen tip.

- Resolution: 2022 x 606, 30 fps, ~5.2 s, H.264 (MP4), tiny (~75 KB)

## handdrawn_anim.py

Generator script (reads stem_help_writing.svg-style path data). Constants
in the script header: `TIME_SCALE` (overall speed), `HOLD_S`, `LEAD`, `BG`.

## writing_reveal.mp4

The requested "written on the image" version: the real logo image starts
completely covered in black, and the black is erased letter by letter
(S, then T, then E...) as if someone were writing over it with a glowing
pen, until the full image stands revealed.

- Resolution: 2022 x 538, 30 fps, ~7.7 s, H.264 (MP4), ~55 KB

## writing_reveal_anim.py

Generator script for the above. The pen path is traced from the actual
image pixels (glyph segmentation + nearest-neighbor walk), and each pen
position stamps a soft brush that erases the black cover. Constants at
the top:

- `WRITE_S` — duration of the writing phase
- `LIFT_S` — pause between letters (pen lift)
- `LEAD` / `HOLD_S` — delay before writing / hold on the final image
- `GRID` — sampling grid for the pen path (smaller = smoother strokes)
- `BRUSH_R` — erase-brush radius in image pixels
