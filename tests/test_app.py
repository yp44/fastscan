"""Parcours complet au clavier et à la souris, avec un faux scanner."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from fastscan import demo  # noqa: E402
from fastscan.app import State, Window  # noqa: E402
from fastscan.config import config_path  # noqa: E402

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
app = QApplication.instance() or QApplication([])
Key = Qt.Key
REAL_PATH = os.environ["PATH"]


def setUpModule():
    demo.install()


def tearDownModule():
    os.environ["PATH"] = REAL_PATH
    del os.environ["FASTSCAN_DEMO"]


def make_page(path, day):
    page = Image.new("RGB", (2550, 3507), "#fbfbf8")
    draw = ImageDraw.Draw(page)
    draw.text((200, 200), "FACTURE", "#223", ImageFont.truetype(FONT, 110))
    draw.text((1500, 220), day, "#223", ImageFont.truetype(FONT, 54))
    for i in range(18):
        draw.rectangle((200, 600 + i * 90, 1300 + i * 367 % 900, 625 + i * 90), fill="#aab")
    page.save(path)


class Workflow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        os.environ["XDG_CONFIG_HOME"] = str(self.dir / "config")
        os.environ["FASTSCAN_DEMO_IMAGES"] = str(self.dir / "page.png")
        os.environ["FASTSCAN_DEMO_DELAY"] = "0.02"
        os.environ.pop("FASTSCAN_DEMO_ERROR", None)
        make_page(self.dir / "page.png", "12/03/2024")
        config_path().parent.mkdir(parents=True)
        config_path().write_text(json.dumps({
            "folder": str(self.dir / "out"), "template": "Facture %Y-%m-%d"}))
        self.open()

    def open(self):
        self.w = Window()
        self.w.show()
        self.w.activateWindow()
        QTest.qWait(50)
        self.wait(lambda: self.w.worker is None)

    def tearDown(self):
        self.w.result, self.w.state = None, State.READY
        self.w.close()
        app.removeEventFilter(self.w)

    def wait(self, condition):
        end = time.time() + 20
        while not condition():
            self.assertLess(time.time(), end, "délai dépassé")
            QTest.qWait(10)

    def key(self, key):
        # Par la fenêtre native, comme un vrai clavier.
        QTest.keyClick(self.w.windowHandle(), key)

    def space(self, state):
        self.key(Key.Key_Space)
        self.wait(lambda: self.w.state == state)

    def scan(self):
        """Scan d'une page unique, jusqu'au nom proposé."""
        self.space(State.PAGES)
        self.space(State.REVIEW)

    def plus(self, count, key=Key.Key_Plus):
        self.key(key)
        self.wait(lambda: self.w.state == State.PAGES and len(self.w.result["pages"]) == count)

    def drag(self, x1, y1, x2, y2):
        k, ox, oy = self.w.canvas._geometry()
        a, b = (QPoint(round(x * k + ox), round(y * k + oy)) for x, y in ((x1, y1), (x2, y2)))
        QTest.mousePress(self.w.canvas, Qt.MouseButton.LeftButton, pos=a)
        QTest.mouseMove(self.w.canvas, (a + b) / 2)
        QTest.mouseMove(self.w.canvas, b)
        QTest.mouseRelease(self.w.canvas, Qt.MouseButton.LeftButton, pos=b)

    def shot(self, name):
        if folder := os.environ.get("SHOTS"):
            self.w.grab().save(f"{folder}/{name}.png")

    def prepare(self):
        self.space(State.READY)
        self.drag(8, 8, 205, 200)
        self.drag(120, 14, 175, 28)

    def files(self):
        return sorted(p.name for p in (self.dir / "out").glob("*"))

    def test_full_loop(self):
        self.shot("1-depart")
        self.prepare()
        self.shot("2-zones")
        self.scan()
        self.shot("3-verification")
        self.assertEqual(self.w.name_edit.text(), "Facture 2024-03-12")
        self.space(State.SAVED)
        self.shot("4-enregistre")
        # Feuille suivante : mêmes zones, autre date.
        make_page(self.dir / "page.png", "05/11/2023")
        self.scan()
        self.space(State.SAVED)
        # Même date : pas d'écrasement.
        self.scan()
        self.space(State.SAVED)
        self.assertEqual(self.files(), ["Facture 2023-11-05.pdf", "Facture 2023-11-05_2.pdf",
                                        "Facture 2024-03-12.pdf"])
        # Zones et scanner retrouvés au lancement suivant.
        zone = self.w.config.doc_zone
        self.w.close()
        app.removeEventFilter(self.w)
        self.open()
        self.assertEqual(self.w.config.doc_zone, zone)
        self.space(State.READY)
        self.scan()

    def test_unreadable_date_is_typed(self):
        make_page(self.dir / "page.png", "")
        self.prepare()
        self.scan()
        self.assertTrue(self.w.date_edit.hasFocus())
        self.shot("5-date-illisible")
        self.w.save()
        self.assertEqual(self.w.state, State.REVIEW)
        QTest.keyClicks(self.w.date_edit, "1 2 2024")
        self.key(Key.Key_Return)
        self.space(State.SAVED)
        self.assertEqual(self.files(), ["Facture 2024-02-01.pdf"])

    def test_space_types_in_text_field(self):
        self.prepare()
        self.w.template.setFocus()
        self.w.template.end(False)
        self.key(Key.Key_Space)
        self.assertEqual(self.w.state, State.READY)
        self.assertEqual(self.w.template.text(), "Facture %Y-%m-%d ")

    def test_cancel_and_discard(self):
        self.prepare()
        os.environ["FASTSCAN_DEMO_DELAY"] = "1"
        self.key(Key.Key_Space)
        self.wait(lambda: self.w.scan and self.w.scan._process)
        self.key(Key.Key_Escape)
        self.wait(lambda: self.w.state == State.READY)
        os.environ["FASTSCAN_DEMO_DELAY"] = "0"
        self.scan()
        self.key(Key.Key_Escape)
        self.assertEqual(self.w.state, State.PAGES)
        self.key(Key.Key_Escape)
        self.assertEqual(self.w.state, State.READY)
        self.assertEqual(self.files(), [])

    def test_several_pages(self):
        self.prepare()
        self.space(State.PAGES)
        make_page(self.dir / "page.png", "01/01/1999")   # ne doit pas changer la date
        self.plus(2)
        self.plus(3, Key.Key_Equal)
        self.shot("6-pages")
        self.key(Key.Key_Escape)                          # retire la page 3
        self.assertEqual(len(self.w.result["pages"]), 2)
        # Annulation ou panne pendant une page : les précédentes sont gardées.
        os.environ["FASTSCAN_DEMO_DELAY"] = "1"
        self.key(Key.Key_Plus)
        self.wait(lambda: self.w.scan and self.w.scan._process)
        self.key(Key.Key_Escape)
        self.wait(lambda: self.w.state == State.PAGES)
        os.environ["FASTSCAN_DEMO_ERROR"] = "1"
        self.key(Key.Key_Plus)
        self.wait(lambda: self.w.state == State.PAGES)
        self.assertIn("injoignable", self.w.banner.text())
        self.assertEqual(len(self.w.result["pages"]), 2)
        del os.environ["FASTSCAN_DEMO_ERROR"]
        os.environ["FASTSCAN_DEMO_DELAY"] = "0"
        # Page oubliée, ajoutée depuis l'écran du nom : le nom corrigé est conservé.
        self.space(State.REVIEW)
        self.w.name_edit.setFocus()
        self.w.name_edit.end(False)
        QTest.keyClicks(self.w.name_edit, " a+b")
        self.key(Key.Key_Return)
        self.plus(3)
        self.space(State.REVIEW)
        self.shot("7-nom")
        self.space(State.SAVED)
        self.assertEqual(self.files(), ["Facture 2024-03-12 a+b.pdf"])
        pdf = (self.dir / "out" / self.files()[0]).read_bytes()
        self.assertEqual(pdf.count(b"/MediaBox"), 3)
        # Le document suivant repart de zéro.
        self.space(State.PAGES)
        self.assertEqual(len(self.w.result["pages"]), 1)
        self.space(State.REVIEW)
        self.assertEqual(self.w.name_edit.text(), "Facture 1999-01-01")

    def test_example_pages(self):
        """Feuilles fictives : l'aperçu n'avance pas, chaque scan passe à la suivante."""
        os.environ["FASTSCAN_DEMO_IMAGES"] = ""
        Path(os.environ["FASTSCAN_DEMO"], "feuille").unlink(missing_ok=True)
        self.prepare()
        for name in ("Facture 2024-03-12", "Facture 2024-04-18"):
            self.scan()
            self.assertEqual(self.w.name_edit.text(), name)
            self.space(State.SAVED)

    def test_scanner_error(self):
        self.prepare()
        os.environ["FASTSCAN_DEMO_ERROR"] = "1"
        self.w.start_scan()
        self.wait(lambda: self.w.state == State.READY)
        self.assertIn("injoignable", self.w.banner.text())

    def test_scan_needs_zones(self):
        self.space(State.READY)
        self.key(Key.Key_Space)
        self.assertEqual(self.w.state, State.READY)
        self.assertIn("zone du document", self.w.banner.text())


if __name__ == "__main__":
    unittest.main()
