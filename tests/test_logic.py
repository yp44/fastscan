import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).parent.parent))
from fastscan import dates, output, scanner  # noqa: E402

D = date(2024, 3, 12)
HP = """
    --mode Lineart|Gray|Color [Lineart]
    --resolution 75|100|150|200|300|600|1200dpi [75]
    -l 0..215.9mm [0]
    -t 0..296.926mm [0]
    -x 0..215.9mm [215.9]
    -y 0..296.926mm [296.926]
"""


class Dates(unittest.TestCase):
    def test_parse(self):
        for text, fmt, expected in [
            ("12/03/2024", "%d/%m/%Y", D), ("Date : 12/03/2024 Page 1", "%d/%m/%Y", D),
            ("12.03.2024", "%d/%m/%Y", D), ("12 / 03 / 2024", "%d/%m/%Y", D),
            ("l2/O3/2O24", "%d/%m/%Y", D), ("12/3/24", "%d/%m/%y", D),
            ("12032024", "%d%m%Y", D), ("2024-03-12", "%Y-%m-%d", D),
            ("Paris, le 12 mars 2024", "%d %B %Y", D), ("12 MARS 2024", "%d %B %Y", D),
            ("1er août 2024", "%d %B %Y", date(2024, 8, 1)),
            ("3 fevner 2024", "%d %B %Y", date(2024, 2, 3)),
            ("5 juil. 2024", "%d %b %Y", date(2024, 7, 5)),
            ("12/03/99", "%d/%m/%y", date(1999, 3, 12)),
            ("99/99/2024 puis 12/03/2024", "%d/%m/%Y", D),
            ("31/02/2024", "%d/%m/%Y", None), ("bonjour", "%d/%m/%Y", None),
            ("12/03/2024", "%d/%m/%y", None), ("", "%d/%m/%Y", None),
            ("03/12/2024", "%m/%d/%Y", D),
        ]:
            with self.subTest(text=text, fmt=fmt):
                self.assertEqual(dates.parse_date(text, fmt), expected)

    def test_format_check(self):
        self.assertIsNone(dates.check_date_format("%d/%m/%Y"))
        for bad in ("", "%d/%m", "%d/%m/%Q", "jj/mm/aaaa", "%d %d %m %Y"):
            self.assertIsNotNone(dates.check_date_format(bad), bad)

    def test_typed(self):
        for text in ("12/03/2024", "12 03 24", "120324", "12032024", "2024-03-12"):
            self.assertEqual(dates.parse_typed(text, "%d %B %Y"), D, text)

    def test_template(self):
        self.assertEqual(dates.format_date(D, "Facture %d-%m-%y %Y %B 100%%"),
                         "Facture 12-03-24 2024 mars 100%")
        self.assertFalse(dates.uses_date("fixe 100%%d"))
        self.assertTrue(dates.uses_date("x%d"))
        self.assertEqual(dates.clean_filename("../a/b "), "-a-b")

    def test_ocr(self):
        font = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
        if not Path(font).exists():
            self.skipTest("police absente")
        for dpi in (100, 150, 300):
            for text, fmt in (("Date : 12/03/2024", "%d/%m/%Y"), ("le 12 mars 2024", "%d %B %Y")):
                with self.subTest(dpi=dpi, text=text):
                    image = Image.new("RGB", (int(2.5 * dpi), int(.4 * dpi)), "#eee")
                    ImageDraw.Draw(image).text((dpi * .1, dpi * .1), text, "#222",
                                               ImageFont.truetype(font, 11 * dpi // 72))
                    self.assertEqual(dates.read_date(image, dpi, fmt)[:2], (D, True))
        self.assertIsNone(dates.read_date(Image.new("L", (300, 80), 255), 300, "%d/%m/%Y")[0])


class Scanner(unittest.TestCase):
    def test_caps_hp(self):
        caps = scanner.parse_capabilities(HP)
        self.assertEqual(caps["modes"], {"lineart": "Lineart", "gray": "Gray", "color": "Color"})
        self.assertEqual(caps["resolutions"], [75, 100, 150, 200, 300, 600, 1200])
        self.assertEqual((caps["width"], caps["height"]), (215.9, 296.926))

    def test_geometry(self):
        area = scanner.union([10, 10, 50, 50], [100, 5, 20, 10])
        self.assertEqual(area, [10, 5, 110, 55])
        image = Image.new("L", (1100, 550))
        self.assertEqual(scanner.crop_mm(image, area, [100, 5, 20, 10], 254).size, (200, 100))

    def test_sane_virtual_device(self):
        """Vrai scanimage, avec le scanner virtuel fourni par SANE."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "dll.conf").write_text("test\n")
            Path(folder, "test.conf").write_text("")
            old = os.environ.get("SANE_CONFIG_DIR")
            os.environ["SANE_CONFIG_DIR"] = folder
            try:
                self.assertIn("test:0", [d for d, _ in scanner.list_devices()])
                caps = scanner.capabilities("test:0")
                seen = []
                scan = scanner.Scan("test:0", caps, 100, "color", [10, 10, 50.8, 76.2])
                image = scan.run(seen.append)
                self.assertEqual((image.mode, seen[-1]), ("RGB", 100))
                self.assertAlmostEqual(image.width, 200, delta=2)
                self.assertAlmostEqual(image.height, 300, delta=2)
                with self.assertRaises(scanner.ScanError):
                    scanner.Scan("test:9", caps, 100, "color", [0, 0, 50, 50]).run()
            finally:
                if old is None:
                    del os.environ["SANE_CONFIG_DIR"]
                else:
                    os.environ["SANE_CONFIG_DIR"] = old


class Output(unittest.TestCase):
    def test_all_formats_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            for extension in ("pdf", "jpg", "png", "tif"):
                for mode in ("1", "L", "RGB"):
                    output.save([Image.new(mode, (300, 200))], 300, folder, "a", extension)
                names = {p.name for p in Path(folder).glob(f"*.{extension}")}
                self.assertEqual(names, {f"a{s}.{extension}" for s in ("", "_2", "_3")})

    def test_multipage(self):
        with tempfile.TemporaryDirectory() as folder:
            for mode in ("1", "L", "RGB"):
                def pages(count=3):
                    return [Image.new(mode, (300, 200 + 10 * i)) for i in range(count)]
                [pdf] = output.save(pages(), 300, folder, mode, "pdf")
                self.assertEqual(pdf.read_bytes().count(b"/MediaBox"), 3)
                [tif] = output.save(pages(), 300, folder, mode, "tif")
                with Image.open(tif) as image:
                    self.assertEqual(image.n_frames, 3)
                    for i in range(3):
                        image.seek(i)
                        self.assertEqual(image.size, (300, 200 + 10 * i))
                        self.assertEqual(round(image.info["dpi"][0]), 300)
                names = [p.name for p in output.save(pages(), 300, folder, mode, "jpg")]
                self.assertEqual(names, [f"{mode}_p{i}.jpg" for i in (1, 2, 3)])
                names = [p.name for p in output.save(pages(2), 300, folder, mode, "jpg")]
                self.assertEqual(names, [f"{mode}_2_p1.jpg", f"{mode}_2_p2.jpg"])


if __name__ == "__main__":
    unittest.main()
