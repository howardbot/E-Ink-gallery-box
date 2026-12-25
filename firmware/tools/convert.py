#!/usr/bin/env python3
"""Convert photos for the E-Ink Gallery Box.

Each photo is turned upright (EXIF orientation), cropped to the frame's portrait
shape, scaled to 128 x 296 pixels, dithered to black and white (Floyd-Steinberg
by default) and saved as a 1-bit BMP that the firmware reads as it is:

    python3 convert.py ~/Pictures/frame/*.jpg -o /Volumes/CARD/images

Put the files in a folder called "images" on the microSD card. The frame shows
them in name order; --number keeps the order given on the command line.

File format: Windows BMP, 128 x 296 pixels, 1 bit per pixel, uncompressed,
BITMAPINFOHEADER, 2-colour palette (index 0 black, index 1 white), rows stored
bottom-up, then an 8-byte tag (see tag() below); 4806 bytes per file. Any image
viewer opens them as a preview.

Needs Pillow (pip install Pillow); HEIC photos also need pillow-heif.
"""

import argparse
import io
import os
import re
import struct
import sys
import unicodedata
import zlib
from pathlib import Path

try:
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
except ImportError:
    sys.exit("convert.py needs Pillow: pip install Pillow")

try:  # optional, for iPhone HEIC photos
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

WIDTH, HEIGHT = 128, 296
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic", ".heif"}

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
NO_DITHER = getattr(Image, "Dither", Image).NONE

# Error diffusion: (dx, dy, share of the error). Rows are scanned in alternating
# directions (serpentine), with dx mirrored on right-to-left rows.
DIFFUSION = {
    "floyd-steinberg": ((1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16)),
    "atkinson": ((1, 0, 1 / 8), (2, 0, 1 / 8), (-1, 1, 1 / 8), (0, 1, 1 / 8), (1, 1, 1 / 8),
                 (0, 2, 1 / 8)),
}


def load_gray(path):
    """Open a photo, turn it upright, put transparent parts on white, return 8-bit grey."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im)
        return im.convert("L")


def adjust(im, args):
    """Tone and sharpness before dithering."""
    if args.autocontrast:
        im = ImageOps.autocontrast(im, cutoff=1)
    if args.brightness != 1:
        im = ImageEnhance.Brightness(im).enhance(args.brightness)
    if args.contrast != 1:
        im = ImageEnhance.Contrast(im).enhance(args.contrast)
    if args.gamma != 1:
        im = im.point([round(255 * (v / 255) ** args.gamma) for v in range(256)])
    if args.sharpen > 0:
        im = im.filter(ImageFilter.UnsharpMask(radius=1, percent=round(args.sharpen * 100),
                                               threshold=2))
    return im


def prepare(gray, args):
    """Crop or fit the photo to 128 x 296 and adjust it; returns an 8-bit grey image."""
    if args.fit == "crop":
        photo = ImageOps.fit(gray, (WIDTH, HEIGHT), LANCZOS, centering=args.focus)
    else:
        photo = ImageOps.contain(gray, (WIDTH, HEIGHT), LANCZOS)
    photo = adjust(photo, args)
    if photo.size == (WIDTH, HEIGHT):
        return photo
    canvas = Image.new("L", (WIDTH, HEIGHT), 0 if args.background == "black" else 255)
    canvas.paste(photo, ((WIDTH - photo.width) // 2, (HEIGHT - photo.height) // 2))
    return canvas


def dither(gray, method="floyd-steinberg"):
    """Black and white by error diffusion (or a plain threshold); returns a mode "1" image."""
    w, h = gray.size
    values = [float(v) for v in gray.tobytes()]
    white = [v >= 128 for v in values]
    if method != "threshold":
        taps = DIFFUSION[method]
        for y in range(h):
            backwards = y % 2 == 1
            for x in range(w - 1, -1, -1) if backwards else range(w):
                i = y * w + x
                old = values[i]
                white[i] = old >= 128
                error = old - (255 if white[i] else 0)
                for dx, dy, share in taps:
                    nx = x - dx if backwards else x + dx
                    ny = y + dy
                    if 0 <= nx < w and ny < h:
                        values[ny * w + nx] += error * share
    bw = Image.frombytes("L", (w, h), bytes(255 if b else 0 for b in white))
    return bw.convert("1", dither=NO_DITHER)


def convert(path, args):
    """One photo in, one ready-to-copy mode "1" image out."""
    return dither(prepare(load_gray(path), args), args.dither)


TAG_SIZE = 8


def tag(bmp, photo):
    """The last 8 bytes of an output file: a marker, and a checksum over the rest of the
    file and the path of the photo it was made from."""
    seed = zlib.crc32(os.fsencode(Path(photo).resolve()))
    return b"EGB1" + struct.pack("<I", zlib.crc32(bmp, seed))


def encode(picture, photo):
    """The output file for a converted photo: a BMP with the tag after its pixels."""
    f = io.BytesIO()
    picture.save(f, format="BMP")
    bmp = bytearray(f.getvalue())
    struct.pack_into("<I", bmp, 2, len(bmp) + TAG_SIZE)  # the file size in the BMP header
    return bytes(bmp) + tag(bmp, photo)


def is_output_of(path, photo):
    """True if this tool made the file from this very photo and nobody changed it since."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    return data[-TAG_SIZE:] == tag(data[:-TAG_SIZE], photo)


def output_name(path, index, total, number, used, out=None, inputs=()):
    """A FAT-friendly .bmp name, unique in this run (ignoring case).

    With `out` (the output folder) the name never points at one of the `inputs`
    (lower-cased resolved paths) or at an existing file, except this tool's own
    earlier output from the same photo, which is replaced. Any other clash moves on
    to -2, -3, ... instead, so nothing else is overwritten.
    """
    stem = unicodedata.normalize("NFKD", Path(path).stem).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:40] or "picture"
    if number:
        stem = "%0*d-%s" % (max(3, len(str(total))), index, stem)

    def taken(name):
        if name.lower() in used:
            return True
        if out is None:
            return False
        target = Path(out) / name
        if str(target.resolve()).lower() in inputs:
            return True
        return target.exists() and not is_output_of(target, path)

    name = stem + ".bmp"
    n = 1
    while taken(name):
        n += 1
        name = "%s-%d.bmp" % (stem, n)
    used.add(name.lower())
    return name


def find_inputs(paths):
    files = []
    for p in map(Path, paths):
        if p.is_dir():
            files += sorted((f for f in p.iterdir()
                             if f.suffix.lower() in PHOTO_TYPES and not f.name.startswith(".")),
                            key=lambda f: f.name.lower())
        else:
            files.append(p)
    return files


def parse_focus(text):
    try:
        x, y = (float(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("use X,Y, for example 0.5,0.3")
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise argparse.ArgumentTypeError("X and Y go from 0 to 1")
    return (x, y)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Convert photos into 128 x 296 black-and-white BMPs for the E-Ink Gallery Box.",
        epilog="Example: python3 convert.py ~/Pictures/frame/*.jpg -o /Volumes/CARD/images")
    ap.add_argument("inputs", nargs="+", help="photos, or folders of photos")
    ap.add_argument("-o", "--out", default="images", help="output folder (default: ./images)")
    ap.add_argument("--fit", choices=("crop", "contain"), default="crop",
                    help="crop: fill the frame, cutting off the sides (default); "
                         "contain: whole photo with bars")
    ap.add_argument("--focus", type=parse_focus, default=(0.5, 0.5), metavar="X,Y",
                    help="which part to keep when cropping, 0..1 from left and top "
                         "(default 0.5,0.5 = centre; 0.5,0.3 keeps more of the top)")
    ap.add_argument("--background", choices=("black", "white"), default="black",
                    help="colour of the bars with --fit contain (default black, like the mat)")
    ap.add_argument("--dither", choices=("floyd-steinberg", "atkinson", "threshold"),
                    default="floyd-steinberg", help="default floyd-steinberg")
    ap.add_argument("--brightness", type=float, default=1.0, help="1 = unchanged")
    ap.add_argument("--contrast", type=float, default=1.0, help="1 = unchanged")
    ap.add_argument("--gamma", type=float, default=1.0,
                    help="above 1 darkens the mid-tones, below 1 lightens them")
    ap.add_argument("--sharpen", type=float, default=0.5, help="0 = off (default 0.5)")
    ap.add_argument("--no-autocontrast", dest="autocontrast", action="store_false",
                    help="keep the photo's own black and white points")
    ap.add_argument("--number", action="store_true",
                    help="name the files 001-..., 002-... so the frame keeps this order")
    args = ap.parse_args(argv)

    files = find_inputs(args.inputs)
    if not files:
        ap.error("no photos found")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    inputs = {str(Path(f).resolve()).lower() for f in files}  # never written over
    used = set()
    written = 0
    for index, path in enumerate(files, 1):
        try:
            picture = convert(path, args)
        except (OSError, ValueError, Image.DecompressionBombError) as e:
            print("skipped %s: %s" % (path, e), file=sys.stderr)
            continue
        target = out / output_name(path, index, len(files), args.number, used, out, inputs)
        target.write_bytes(encode(picture, path))
        print("%s  <-  %s" % (target, path))
        written += 1
    print("%d of %d pictures written to %s" % (written, len(files), out))
    return 0 if written else 1


if __name__ == "__main__":
    sys.exit(main())
