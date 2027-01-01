"""Scanner virtuel : un faux `scanimage` qui imite un HP PSC 2355.

L'application n'est pas modifiée : elle appelle ce programme à la place du vrai.
Chaque scan passe à la feuille suivante ; l'aperçu montre la feuille en place.
"""
import atexit
import os
import shlex
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

DPI = 300
BED = (2550, 3507)


def install(images=()):
    """Place le faux scanimage en tête du PATH, pour ce processus seulement."""
    folder = Path(tempfile.mkdtemp(prefix="fastscan-demo-"))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    program = folder / "scanimage"
    program.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} '
                       f'{shlex.quote(str(Path(__file__).resolve()))} "$@"\n')
    program.chmod(0o755)
    os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ.get('PATH', os.defpath)}"
    os.environ["FASTSCAN_DEMO"] = str(folder)
    os.environ["FASTSCAN_DEMO_IMAGES"] = os.pathsep.join(
        str(Path(image).resolve()) for image in images)


def _font(size):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def example_page(number):
    """Feuille fictive ; la date change à chaque numéro."""
    page = Image.new("RGB", BED, "#fbfbf8")
    draw = ImageDraw.Draw(page)
    day = date(2024, 3, 12) + timedelta(days=37 * number)
    draw.text((200, 200), "FACTURE", "#222233", _font(110))
    draw.text((1500, 220), f"{day:%d/%m/%Y}", "#222233", _font(54))
    draw.text((200, 400), f"Feuille de démonstration n° {number + 1}", "#555566", _font(48))
    for i in range(24):
        draw.rectangle((200, 600 + i * 100, 1300 + (i + number) * 367 % 900, 625 + i * 100),
                       fill="#aaaabb")
    return page


def _page(number):
    images = [p for p in os.environ.get("FASTSCAN_DEMO_IMAGES", "").split(os.pathsep) if p]
    if not images:
        return example_page(number)
    image = ImageOps.exif_transpose(Image.open(images[number % len(images)])).convert("RGB")
    image = ImageOps.contain(image, BED)
    page = Image.new("RGB", BED, "white")
    page.paste(image, (0, 0))
    return page


def scanimage(args):
    if "-f" in args:
        print("hpaio:/demo/PSC_2350_series|Scanner virtuel HP PSC 2355")
        return
    if "-A" in args:
        print("""    --mode Lineart|Gray|Color [Lineart]
    --resolution 75|100|150|200|300|600|1200dpi [75]
    -l 0..215.9mm [0]
    -t 0..296.926mm [0]
    -x 0..215.9mm [215.9]
    -y 0..296.926mm [296.926]""")
        return
    if os.environ.get("FASTSCAN_DEMO_ERROR"):
        sys.exit("scanimage: open of device hpaio:/demo failed: Error during device I/O")
    option = dict(zip(args, args[1:]))
    x, y, w, h = (float(option[k]) * DPI / 25.4 for k in ("-l", "-t", "-x", "-y"))
    dpi = int(option["--resolution"])
    counter = Path(os.environ["FASTSCAN_DEMO"], "feuille")
    number = int(counter.read_text()) if counter.exists() else 0
    image = _page(number).crop([round(v) for v in (x, y, x + w, y + h)])
    image = image.resize([max(1, round(s * dpi / DPI)) for s in image.size])
    for percent in range(0, 101, 10):
        print(f"Progress: {percent}.0%", end="\r", file=sys.stderr, flush=True)
        time.sleep(float(os.environ.get("FASTSCAN_DEMO_DELAY", "0.15")))
    mode = {"Lineart": "1", "Gray": "L", "Color": "RGB"}[option["--mode"]]
    image.convert(mode).save(sys.stdout.buffer, "PPM")
    preview = dpi == 75 and w > BED[0] - 5 and h > BED[1] - 5
    if not preview:
        counter.write_text(str(number + 1))


if __name__ == "__main__":
    scanimage(sys.argv[1:])
