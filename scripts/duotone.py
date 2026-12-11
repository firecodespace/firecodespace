"""Turn a screenshot or figure into a duotone image in the profile palette.

Every picture in the README goes through this, so photos, UI screenshots and
plots all read as one set: black shadows, periwinkle mids, paper highlights.

    python scripts/duotone.py IN OUT --size 872x440 [--crop L,T,R,B] [--invert]

--crop   fractions of the source (0..1) to keep, before resizing
--invert flip light-background figures (plots, diagrams) to dark
Needs Pillow (pip install pillow). Only used when adding a new image.
"""

import argparse

from PIL import Image, ImageOps, ImageFilter

INK = (0, 0, 0)
MID = (122, 146, 196)   # deep periwinkle
LIGHT = (204, 223, 255)  # logo periwinkle #CCDFFF
PAPER = (244, 244, 240)  # logo off-white #F4F4F0


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def ramp():
    stops = [(0.0, INK), (0.12, INK), (0.55, MID), (0.82, LIGHT), (1.0, PAPER)]
    lut = []
    for v in range(256):
        x = v / 255
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if x <= p1:
                lut.append(lerp(c0, c1, (x - p0) / (p1 - p0) if p1 > p0 else 0))
                break
    return lut


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--size", default="872x440")
    ap.add_argument("--crop")
    ap.add_argument("--invert", action="store_true")
    ap.add_argument("--contrast", type=float, default=1.0)
    a = ap.parse_args()

    im = Image.open(a.src).convert("RGB")
    if a.crop:
        l, t, r, b = (float(v) for v in a.crop.split(","))
        W, H = im.size
        im = im.crop((round(l * W), round(t * H), round(r * W), round(b * H)))
    w, h = (int(v) for v in a.size.split("x"))
    im = ImageOps.fit(im, (w, h), Image.LANCZOS)
    g = ImageOps.grayscale(im)
    if a.invert:
        g = ImageOps.invert(g)
    g = ImageOps.autocontrast(g, cutoff=1)
    if a.contrast != 1.0:
        g = g.point(lambda v: max(0, min(255, round((v - 128) * a.contrast + 128))))
    lut = ramp()
    out = Image.merge("RGB", [g.point([c[ch] for c in lut]) for ch in range(3)])
    out = out.filter(ImageFilter.UnsharpMask(radius=1, percent=40, threshold=2))
    out.save(a.dst, "JPEG", quality=80, optimize=True, progressive=True)


if __name__ == "__main__":
    main()
