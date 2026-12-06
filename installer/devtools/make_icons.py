# Builds every installer icon from the one source image, `assets/ce_installer_logo.png` (the white CE mark on black, 2048 x 2048).
# It needs Pillow, which UnityPy already brings.
# It writes `assets/ce_icon.png`: 1024 px with rounded corners and transparent outside them, the window icon on macOS and Linux.
# It writes `assets/ce_icon.ico`: 16 to 256 px, the same.
# It is for the Windows program (build_exe.py --icon) and the window and task bar (gui.py).
# It writes `mipmap-<density>/ic_launcher_foreground.png` under the Android resources.
# That is the white mark on transparent, a 108 dp layer at every density.
# It writes `values/ic_launcher_background.xml`: the black background colour.
# It writes `ic_launcher.xml` and `ic_launcher_round.xml`: the adaptive icon (the app needs Android 8.0 anyway, minSdk 26).
# Android draws the rounded or circular shape itself from the adaptive layers, so the phone icon needs no corners of its own.
# The desktop icon has them baked in.
# The source mark runs to the left and right edges of its square.
# Android's launcher masks away the outer 18 dp of the 108 dp layer, so the mark is scaled into the 66 dp safe zone.
# Its horizontal line is extended to the layer's edges, the same look as the source and never clipped mid-line.
# Usage: python make_icons.py
import os

from PIL import Image, ImageDraw

# The installer folder, which holds `assets/` and `android_app/`.
INSTALLER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The one source image all icons are made from.
SOURCE = os.path.join(INSTALLER, "assets", "ce_installer_logo.png")
# The corner radius of the desktop icon as a fraction of its side: the usual rounded-square look.
RADIUS = 0.22
# The sizes stored in the Windows icon file.
ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]
# The Android launcher densities and their pixels per dp.
DENSITIES = {"mdpi": 1.0, "hdpi": 1.5, "xhdpi": 2.0, "xxhdpi": 3.0, "xxxhdpi": 4.0}
# An adaptive icon layer is 108 dp square.
LAYER_DP = 108
# The part of the layer that is never masked away.
SAFE_DP = 66
# The rows of the source that hold the horizontal line: measured as the only rows that are white across 80 % of the width.
LINE_ROWS = (995, 1023)
# The fraction of the source width that the C and E span: measured from the mark's bounding box minus the line's overhang.
GLYPH_WIDTH = 0.94
# The side of the desktop icon in pixels.
DESKTOP_SIDE = 1024
# How much larger the corner mask is drawn before it is reduced, which gives smooth edges.
MASK_SUPERSAMPLE = 4
# The XML of the adaptive icon: the black background colour and the white mark.
ADAPTIVE_XML = ('<?xml version="1.0" encoding="utf-8"?>\n<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
                '    <background android:drawable="@color/ic_launcher_background" />\n    <foreground android:drawable="@mipmap/ic_launcher_foreground" />\n</adaptive-icon>\n')
# The XML of the background colour.
BACKGROUND_XML = '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">#000000</color>\n</resources>\n'


# The source `src` as a `side` px rounded square, transparent outside the corners.
def rounded(src: Image.Image, side: int) -> Image.Image:
    big = side * MASK_SUPERSAMPLE
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, big - 1, big - 1], radius=int(big * RADIUS), fill=255)
    mask = mask.resize((side, side), Image.Resampling.LANCZOS)
    out = src.convert("RGB").resize((side, side), Image.Resampling.LANCZOS).convert("RGBA")
    out.putalpha(mask)
    return out


# The adaptive icon's foreground layer at `px` pixels.
# The white mark (alpha is the brightness of the source) is scaled into the safe zone.
# Its horizontal line is extended to both edges.
def foreground(src: Image.Image, px: int) -> Image.Image:
    mark = src.convert("L")
    side = int(round(px * (SAFE_DP / LAYER_DP) / GLYPH_WIDTH))
    white = Image.new("RGBA", (side, side), (255, 255, 255, 255))
    white.putalpha(mark.resize((side, side), Image.Resampling.LANCZOS))
    layer = Image.new("RGBA", (px, px), (255, 255, 255, 0))
    left = (px - side) // 2
    layer.alpha_composite(white, (left, left))
    scale = side / src.height
    top, bottom = left + int(LINE_ROWS[0] * scale), left + int(round((LINE_ROWS[1] + 1) * scale))
    ImageDraw.Draw(layer).rectangle([0, top, px, bottom - 1], fill=(255, 255, 255, 255))
    return layer


# Writes `text` to `path`, making its folder first.
def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


# Writes the desktop icons (png and ico) and every Android resource.
def main() -> None:
    src = Image.open(SOURCE)
    assert src.size[0] == src.size[1], "the source must be square"
    big = rounded(src, DESKTOP_SIDE)
    big.save(os.path.join(INSTALLER, "assets", "ce_icon.png"))
    big.save(os.path.join(INSTALLER, "assets", "ce_icon.ico"), sizes=[(s, s) for s in ICO_SIZES])
    res = os.path.join(INSTALLER, "android_app", "app", "src", "main", "res")
    for name, density in DENSITIES.items():
        folder = os.path.join(res, "mipmap-" + name)
        os.makedirs(folder, exist_ok=True)
        foreground(src, int(LAYER_DP * density)).save(os.path.join(folder, "ic_launcher_foreground.png"))
    write_text(os.path.join(res, "values", "ic_launcher_background.xml"), BACKGROUND_XML)
    for name in ("ic_launcher.xml", "ic_launcher_round.xml"):
        write_text(os.path.join(res, "mipmap-anydpi-v26", name), ADAPTIVE_XML)
    print("icons written: assets/ce_icon.png + .ico, android res mipmap-*/ic_launcher_foreground.png, adaptive xml")


if __name__ == "__main__":
    main()
