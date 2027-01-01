"""Fenêtre principale et enchaînement des étapes."""
import argparse
import sys
import threading
from datetime import date
from enum import Enum, auto
from html import escape
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon, QImage, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog, QFormLayout,
                             QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                             QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget)

from . import dates, demo, output, scanner
from .canvas import Canvas
from .config import Config, demo_mode

MODE_LABELS = {"color": "Couleur", "gray": "Niveaux de gris", "lineart": "Noir et blanc"}
FORMAT_LABELS = {"pdf": "PDF", "jpg": "JPEG", "png": "PNG", "tif": "TIFF"}
DEFAULT_RESOLUTIONS = [75, 100, 150, 200, 300, 600]


class State(Enum):
    START = auto()       # pas encore d'aperçu
    PREVIEWING = auto()
    READY = auto()       # (A) zones à régler, prêt à scanner
    SCANNING = auto()
    PAGES = auto()       # page scannée : en ajouter une autre ?
    REVIEW = auto()      # nom proposé, en attente d'enregistrement
    SAVED = auto()


class Worker(QObject):
    """Exécute une fonction dans un fil et rend le résultat au fil graphique."""
    progress = pyqtSignal(int)
    step = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(object)

    def start(self, function):
        def body():
            try:
                result = function(self)
            except Exception as error:  # tout échec doit être affiché
                self.failed.emit(error)
            else:
                self.done.emit(result)
        threading.Thread(target=body, daemon=True).start()


def to_pixmap(image):
    """Image réduite pour l'affichage (un A4 à 600 ppp pèse plus de 100 Mo)."""
    small = image.convert("RGB")
    small.thumbnail((2000, 2000))
    data = small.tobytes()
    return QPixmap.fromImage(QImage(data, small.width, small.height, small.width * 3,
                                    QImage.Format.Format_RGB888))


def as_list(rect):
    return [rect.x(), rect.y(), rect.width(), rect.height()]


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("FastScan (scanner virtuel)" if demo_mode() else "FastScan")
        self.config = Config.load()
        self.state = State.START
        self.worker = None
        self.scan = None
        self.result = None
        self.date = None
        self.name_edited = False
        self._build()
        self._load_config()
        QApplication.instance().installEventFilter(self)
        self._set_state(State.START)
        if not (self.config.device and self.config.caps):
            QTimer.singleShot(0, self.detect)

    # --- construction --------------------------------------------------------
    def _build(self):
        self.banner = QLabel(wordWrap=True, alignment=Qt.AlignmentFlag.AlignCenter)
        self.banner.setMinimumHeight(58)
        self.progress = QProgressBar(textVisible=False)
        self.progress.setFixedHeight(6)
        self.canvas = Canvas()
        self.canvas.zoneDrawn.connect(self._zone_drawn)
        self.canvas.zonesChanged.connect(self._zones_changed)

        # Étapes : aperçu et zones
        self.preview_button = QPushButton("Aperçu rapide  (F5)", clicked=self.preview)
        self.doc_button = QPushButton("Zone du document", checkable=True)
        self.date_button = QPushButton("Zone de la date", checkable=True)
        self.doc_button.setStyleSheet("QPushButton:checked{background:#1f6feb;color:white}")
        self.date_button.setStyleSheet("QPushButton:checked{background:#d9480f;color:white}")
        tools = QButtonGroup(self)
        tools.addButton(self.doc_button)
        tools.addButton(self.date_button)
        self.doc_button.clicked.connect(lambda: self._set_tool("doc"))
        self.date_button.clicked.connect(lambda: self._set_tool("date"))
        tool_row = QHBoxLayout()
        tool_row.addWidget(self.doc_button)
        tool_row.addWidget(self.date_button)

        # Réglages
        self.device = QComboBox()
        self.device.setMinimumContentsLength(16)
        self.device.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.detect_button = QPushButton("Détecter", clicked=self.detect)
        self.resolution, self.mode, self.file_format = QComboBox(), QComboBox(), QComboBox()
        for key, label in FORMAT_LABELS.items():
            self.file_format.addItem(label, key)
        self.date_format, self.template = QLineEdit(), QLineEdit()
        self.date_format.setToolTip("%d jour, %m mois, %B mois en lettres, "
                                    "%Y année sur 4 chiffres, %y sur 2 chiffres")
        self.template.setToolTip("Texte fixe + %d %m %B %y %Y")
        self.example = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.folder = QPushButton(clicked=self._choose_folder)
        device_row = QHBoxLayout()
        device_row.addWidget(self.device, 1)
        device_row.addWidget(self.detect_button)
        self.settings = QGroupBox("Réglages")
        form = QFormLayout(self.settings)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.addRow("Scanner", device_row)
        form.addRow("Résolution", self.resolution)
        form.addRow("Couleurs", self.mode)
        form.addRow("Fichier", self.file_format)
        form.addRow("Date écrite", self.date_format)
        form.addRow("Modèle de nom", self.template)
        form.addRow("", self.example)
        form.addRow("Dossier", self.folder)

        # Ajout de pages
        self.pages_box = QGroupBox("Pages du document")
        pages_layout = QVBoxLayout(self.pages_box)
        self.pages_label = QLabel(wordWrap=True)
        self.add_button = QPushButton("Ajouter une page  (+)", clicked=self.add_page)
        self.next_button = QPushButton("Document complet  (Espace)", clicked=self.finish_pages)
        self.remove_button = QPushButton(clicked=self.escape)
        for widget in (self.pages_label, self.add_button, self.next_button, self.remove_button):
            pages_layout.addWidget(widget)

        # Vérification avant enregistrement
        self.review = QGroupBox("Enregistrer ce document")
        layout = QVBoxLayout(self.review)
        self.date_image = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.date_image.setFrameShape(QFrame.Shape.StyledPanel)
        self.date_image.setFixedHeight(90)
        self.date_status = QLabel(wordWrap=True)
        self.date_edit, self.name_edit = QLineEdit(), QLineEdit()
        self.date_edit.textEdited.connect(self._date_typed)
        self.name_edit.textEdited.connect(self._name_typed)
        for edit in (self.date_edit, self.name_edit, self.date_format, self.template):
            edit.returnPressed.connect(self.canvas.setFocus)
        self.target = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.save_button = QPushButton("Enregistrer  (Espace)", clicked=self.save)
        self.discard_button = QPushButton("Revenir aux pages  (Échap)", clicked=self.escape)
        for widget in (self.date_image, self.date_status, QLabel("Date"), self.date_edit,
                       QLabel("Nom du fichier"), self.name_edit, self.target,
                       self.save_button, self.discard_button):
            layout.addWidget(widget)

        side = QWidget()
        side.setFixedWidth(350)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.preview_button)
        column.addLayout(tool_row)
        column.addWidget(self.pages_box)
        column.addWidget(self.review)
        column.addWidget(self.settings)
        column.addStretch(1)
        body = QHBoxLayout()
        body.addWidget(self.canvas, 1)
        body.addWidget(side)
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.addWidget(self.banner)
        outer.addWidget(self.progress)
        outer.addLayout(body, 1)
        self.setCentralWidget(root)
        self.resize(1040, 840)
        QShortcut(QKeySequence("F5"), self, self.preview)

    def _load_config(self):
        c = self.config
        if c.device:
            self.device.addItem(c.device_label or c.device, c.device)
        self._fill_capabilities()
        self.file_format.setCurrentIndex(max(0, self.file_format.findData(c.file_format)))
        self.date_format.setText(c.date_format)
        self.template.setText(c.template)
        for name, zone in (("doc", c.doc_zone), ("date", c.date_zone)):
            rect = QRectF(*zone).intersected(self.canvas.bed) if zone else QRectF()
            self.canvas.zones[name] = None if rect.isEmpty() else rect
        self._show_settings()
        self.device.activated.connect(self._device_chosen)
        for combo in (self.resolution, self.mode, self.file_format):
            combo.activated.connect(self._settings_changed)
        self.date_format.textEdited.connect(self._settings_changed)
        self.template.textEdited.connect(self._settings_changed)

    def _fill_capabilities(self):
        caps, c = self.config.caps, self.config
        self.resolution.clear()
        choices = caps.get("resolutions") or DEFAULT_RESOLUTIONS
        for value in choices:
            self.resolution.addItem(f"{value} ppp", value)
        closest = min(choices, key=lambda r: abs(r - c.resolution))
        self.resolution.setCurrentIndex(self.resolution.findData(closest))
        self.mode.clear()
        for key, label in MODE_LABELS.items():
            if not caps.get("modes") or key in caps["modes"]:
                self.mode.addItem(label, key)
        self.mode.setCurrentIndex(max(0, self.mode.findData(c.mode)))
        self.canvas.bed = QRectF(0, 0, caps.get("width", scanner.DEFAULT_BED[0]),
                                 caps.get("height", scanner.DEFAULT_BED[1]))
        self.canvas.update()

    # --- réglages ------------------------------------------------------------
    def _settings_changed(self, *_):
        c = self.config
        c.resolution = self.resolution.currentData()
        c.mode = self.mode.currentData()
        c.file_format = self.file_format.currentData()
        c.date_format = self.date_format.text()
        c.template = self.template.text()
        self._save_config()
        self._show_settings()
        if self.state in (State.READY, State.SAVED):
            self._show_ready_message()

    def _save_config(self):
        try:
            self.config.save()
        except OSError as error:
            self.statusBar().showMessage(f"Réglages non enregistrés : {error}", 8000)

    def _show_settings(self):
        c, today = self.config, date.today()
        name = dates.clean_filename(dates.format_date(today, c.template))
        error = self._settings_error()
        self.example.setStyleSheet("color:#c92a2a" if error else "")
        if error:
            self.example.setText(error)
        else:
            self.example.setText(f"Date du type {dates.format_date(today, c.date_format)}"
                                 f"\n→ {name}.{c.file_format}")
        home = str(Path.home())
        shown = c.folder.replace(home, "~", 1) if c.folder.startswith(home) else c.folder
        self.folder.setText(self.folder.fontMetrics().elidedText(
            shown, Qt.TextElideMode.ElideMiddle, 210))
        self.folder.setToolTip(c.folder)

    def _settings_error(self):
        c = self.config
        if not dates.clean_filename(dates.format_date(date.today(), c.template)):
            return "Le modèle de nom est vide"
        if dates.uses_date(c.template):
            return dates.check_date_format(c.date_format)
        return None

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier d'enregistrement",
                                                  self.config.folder)
        if folder:
            self.config.folder = folder
            self._save_config()
            self._show_settings()
        self.canvas.setFocus()

    # --- scanner -------------------------------------------------------------
    def _run(self, function, done, failed):
        self.worker = worker = Worker()

        def finish(callback, value):
            self.worker = self.scan = None
            callback(value)
        worker.progress.connect(self._show_progress)
        worker.step.connect(self._message)
        worker.done.connect(lambda value: finish(done, value))
        worker.failed.connect(lambda error: finish(failed, error))
        worker.start(function)

    def _show_progress(self, percent):
        self.progress.setRange(0, 100)
        self.progress.setValue(percent)

    def detect(self):
        if self.worker or self.result:
            return

        def work(_):
            found = scanner.list_devices()
            if not found:
                raise scanner.ScanError("Aucun scanner trouvé. Vérifiez qu'il est allumé et "
                                        "branché, puis cliquez sur « Détecter ».")
            known = [d for d, _ in found]
            device = self.config.device if self.config.device in known else known[0]
            return found, device, scanner.capabilities(device)

        self._message("Recherche du scanner…")
        self.progress.setRange(0, 0)
        self._run(work, self._detected, self._detect_failed)
        self._enable()

    def _detected(self, value):
        found, device, caps = value
        self.device.clear()
        for identifier, label in found:
            self.device.addItem(label, identifier)
        self.device.setCurrentIndex(self.device.findData(device))
        self.config.device, self.config.caps = device, caps
        self.config.device_label = self.device.currentText()
        self._save_config()
        self._fill_capabilities()
        self._set_state(self.state)

    def _detect_failed(self, error):
        self._set_state(self.state)
        self._message(str(error), "error")

    def _device_chosen(self):
        device = self.device.currentData()
        if self.worker or device == self.config.device:
            return
        label = self.device.currentText()

        def done(caps):
            self.config.device, self.config.caps = device, caps
            self.config.device_label = label
            self._save_config()
            self._fill_capabilities()
            self._set_state(self.state)

        def failed(error):
            self.device.setCurrentIndex(self.device.findData(self.config.device))
            self._detect_failed(error)
        self._message("Lecture des possibilités du scanner…")
        self.progress.setRange(0, 0)
        self._run(lambda _: scanner.capabilities(device), done, failed)
        self._enable()

    def preview(self):
        if self.worker or self.result:
            return
        if not self.config.device:
            self.detect()
            return
        caps = self.config.caps
        area = as_list(self.canvas.bed)
        # Le plus rapide possible, sans descendre sous une taille lisible.
        dpi = min([r for r in caps.get("resolutions", []) if r >= 75], default=75)
        mode = "gray" if "gray" in caps.get("modes", {}) else self.config.mode
        self.scan = scan = scanner.Scan(self.config.device, caps, dpi, mode, area)
        previous = self.state
        self._set_state(State.PREVIEWING)

        def done(image):
            self.canvas.set_image(to_pixmap(image), self.canvas.bed)
            self._set_state(State.READY)
            if not self.canvas.zones["doc"]:
                self._set_tool("doc")
            elif not self.canvas.zones["date"]:
                self._set_tool("date")
        self._run(lambda worker: scan.run(worker.progress.emit), done,
                  lambda error: self._scan_failed(error, previous))

    def _missing(self):
        """Ce qui empêche de scanner, ou None."""
        if error := self._settings_error():
            return f"Réglages à corriger : {error}"
        if not self.canvas.zones["doc"]:
            return "Tracez à la souris la zone du document"
        if dates.uses_date(self.config.template) and not self.canvas.zones["date"]:
            return "Tracez maintenant la zone où la date est écrite"
        return None

    def start_scan(self):
        if missing := self._missing():
            self._message(missing, "error")
            return
        c = self.config
        doc = as_list(self.canvas.zones["doc"])
        with_date = dates.uses_date(c.template)
        date_zone = as_list(self.canvas.zones["date"]) if with_date else None
        # Un seul passage, même si la date est hors du document.
        area = scanner.union(doc, date_zone) if with_date else doc
        self.scan = scan = scanner.Scan(c.device, c.caps, c.resolution, c.mode, area)
        date_format = c.date_format
        previous = self.state
        self._set_state(State.SCANNING)

        def work(worker):
            image = scan.run(worker.progress.emit)
            result = {"pages": [scanner.crop_mm(image, area, doc, scan.dpi)],
                      "dpi": scan.dpi, "doc": doc, "crop": None, "date": None,
                      "sure": False, "text": "", "error": ""}
            if with_date:
                worker.step.emit("Lecture de la date…")
                result["crop"] = scanner.crop_mm(image, area, date_zone, scan.dpi)
                try:
                    result["date"], result["sure"], result["text"] = dates.read_date(
                        result["crop"], scan.dpi, date_format)
                except FileNotFoundError:
                    result["error"] = "Tesseract (tesseract-ocr) n'est pas installé."
                except Exception as error:  # le scan reste utilisable sans OCR
                    result["error"] = f"La lecture automatique a échoué : {error}"
            return result
        self._run(work, self._scanned, lambda error: self._scan_failed(error, previous))

    def add_page(self):
        """Scanne une page de plus : même zone et mêmes réglages, sans lire de date."""
        if self.worker or self.state not in (State.PAGES, State.REVIEW):
            return
        c, doc = self.config, self.result["doc"]
        self.scan = scan = scanner.Scan(c.device, c.caps, self.result["dpi"], c.mode, doc)
        previous = self.state
        self._set_state(State.SCANNING)

        def done(image):
            self.result["pages"].append(image)
            self._set_state(State.PAGES)
        self._run(lambda worker: scan.run(worker.progress.emit), done,
                  lambda error: self._scan_failed(error, previous))

    def finish_pages(self):
        if self.worker or self.state != State.PAGES:
            return
        self._set_state(State.REVIEW)
        if self.result["crop"] is not None and not self._name():
            self.date_edit.setFocus()

    def _show_page(self, index):
        self.canvas.set_image(to_pixmap(self.result["pages"][index]),
                              QRectF(*self.result["doc"]), zoom=True)

    def _show_pages(self):
        r, count = self.result, len(self.result["pages"])
        self._show_page(-1)
        self.pages_label.setText(f"<b>{count} page{'s' if count > 1 else ''}</b>"
                                 f"{' (la dernière est affichée)' if count > 1 else ''}")
        self.remove_button.setText("Retirer cette page  (Échap)" if count > 1
                                   else "Abandonner ce document  (Échap)")
        if r["crop"] is None:
            read = ""
        elif self.date:
            read = f" · date : {dates.format_date(self.date, '%d %B %Y')}"
            read += "" if r["sure"] else " (à vérifier)"
        else:
            read = " · date non reconnue, à saisir ensuite"
        self._message(f"Page {count} scannée{read}<br>Une autre page ?  <b>+</b> : la scanner"
                      "   ·   <b>Espace</b> : document complet", "ok")

    def _scan_failed(self, error, previous):
        self._set_state(previous)
        if not isinstance(error, scanner.Cancelled):
            self._message(str(error), "error")

    # --- vérification et enregistrement --------------------------------------
    def _scanned(self, result):
        self.result = result
        self.date = result["date"]
        self.name_edited = False
        with_date = result["crop"] is not None
        self.date_image.setVisible(with_date)
        self.date_edit.setEnabled(with_date)
        self.date_edit.setText(dates.format_date(self.date, self.config.date_format)
                               if self.date else "")
        if with_date:
            self.date_image.setPixmap(to_pixmap(result["crop"]).scaled(
                310, 80, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        self._set_state(State.PAGES)

    def _date_typed(self, text):
        self.date = dates.parse_typed(text, self.config.date_format)
        self.result["sure"] = self.date is not None
        self.name_edited = False
        self._show_review()

    def _name_typed(self, _text):
        self.name_edited = True
        self._show_review()

    def _name(self):
        """Nom proposé, ou chaîne vide s'il manque la date."""
        if self.name_edited:
            return dates.clean_filename(self.name_edit.text())
        template = self.config.template
        if dates.uses_date(template) and not self.date:
            return ""
        return dates.clean_filename(dates.format_date(self.date or date.today(), template))

    def _show_review(self):
        r = self.result
        if r["crop"] is None:
            status = "Le modèle de nom n'utilise pas de date."
        elif self.date and r["sure"]:
            status = f"Date : <b>{dates.format_date(self.date, '%d %B %Y')}</b>"
        elif self.date:
            status = (f"<span style='color:#c92a2a'>À vérifier :</span> "
                      f"<b>{dates.format_date(self.date, '%d %B %Y')}</b> "
                      "(lue dans un autre format que celui réglé)")
        else:
            status = ("<span style='color:#c92a2a'>"
                      f"{escape(r['error']) or 'Date non reconnue.'}</span> Saisissez-la ci-dessous.")
        self.date_status.setText(status)
        name = self._name()
        if not self.name_edited:
            self.name_edit.setText(name)
        self.save_button.setEnabled(bool(name))
        if name:
            count = len(r["pages"])
            paths = output.free_paths(self.config.folder, name, self.config.file_format, count)
            wanted = {name, f"{name}_p1"}
            extra = "" if paths[0].stem in wanted else " (un fichier de ce nom existe déjà)"
            label = self._label(paths)
            self.target.setText(f"→ {label}{extra}")
            pages = f" ({count} pages)" if count > 1 else ""
            self._message(f"<b>{escape(label)}</b>{pages}<br>Espace : enregistrer   ·   "
                          "Échap : revenir aux pages",
                          "warn" if self.date and not r["sure"] else "ok")
        else:
            self.target.setText("")
            self._message("Saisissez la date (ou le nom), puis Entrée et Espace", "error")

    @staticmethod
    def _label(paths):
        return paths[0].name + (f" … {paths[-1].name}" if len(paths) > 1 else "")

    def save(self):
        name = self._name()
        if self.state != State.REVIEW:
            return
        if not name:
            self.date_edit.setFocus()
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            paths = output.save(self.result["pages"], self.result["dpi"],
                               self.config.folder, name, self.config.file_format)
        except (OSError, ValueError) as error:
            self._message(f"Enregistrement impossible : {error}", "error")
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.result = None
        self.saved_label = self._label(paths)
        self._set_state(State.SAVED)

    # --- enchaînement --------------------------------------------------------
    def space(self):
        if self.worker:
            return
        if self.state == State.START:
            self.preview()
        elif self.state in (State.READY, State.SAVED):
            self.start_scan()
        elif self.state == State.PAGES:
            self.finish_pages()
        elif self.state == State.REVIEW:
            self.save()

    def escape(self):
        if self.scan:
            self._message("Annulation…")
            self.scan.cancel()
        elif self.state == State.REVIEW:
            self._set_state(State.PAGES)
        elif self.state == State.PAGES:
            self.result["pages"].pop()
            if self.result["pages"]:
                self._set_state(State.PAGES)
            else:
                self.result = None
                self._set_state(State.READY)

    def _set_state(self, state):
        self.state = state
        busy = state in (State.PREVIEWING, State.SCANNING)
        self.progress.setRange(0, 0 if busy else 100)
        self.progress.setValue(0)
        self.review.setVisible(state == State.REVIEW)
        self.pages_box.setVisible(state == State.PAGES)
        self.settings.setVisible(self.result is None)
        if self.result is None:
            self.canvas.zoom_out()
        self.canvas.placeholder = ("Posez la feuille sur la vitre,\n"
                                   "puis appuyez sur Espace pour l'aperçu")
        self._enable()
        if state == State.START:
            self._message("Posez la feuille sur la vitre, puis <b>Espace</b> pour un aperçu rapide")
        elif state == State.PREVIEWING:
            self._message("Aperçu en cours…   (Échap : annuler)")
        elif state == State.SCANNING:
            self._message("Scan en cours…   (Échap : annuler)")
        elif state == State.PAGES:
            self._show_pages()
        elif state == State.REVIEW:
            self._show_page(0)
            self._show_review()
        else:
            self._show_ready_message()
        self.canvas.setFocus()

    def _show_ready_message(self):
        if self.state == State.SAVED:
            self._message(f"Enregistré : <b>{escape(self.saved_label)}</b><br>Posez la feuille "
                          "suivante, puis <b>Espace</b> pour relancer un scan", "ok")
        elif missing := self._missing():
            self._message(missing)
        else:
            self._message("Prêt. <b>Espace</b> pour scanner")

    def _enable(self):
        idle = self.worker is None and self.state not in (State.PREVIEWING, State.SCANNING)
        editing = idle and self.state in (State.READY, State.SAVED)
        self.settings.setEnabled(idle)
        self.preview_button.setEnabled(idle and self.result is None)
        self.doc_button.setEnabled(editing)
        self.date_button.setEnabled(editing)
        self.canvas.editable = editing
        self._set_tool(self.canvas.tool)

    def _set_tool(self, tool):
        self.canvas.tool = tool
        (self.doc_button if tool == "doc" else self.date_button).setChecked(True)
        self.canvas.update()

    def _zone_drawn(self, name):
        if name == "doc":
            self._set_tool("date")

    def _zones_changed(self):
        for name in ("doc", "date"):
            zone = self.canvas.zones[name]
            setattr(self.config, f"{name}_zone", as_list(zone) if zone else None)
        self._save_config()
        self._show_ready_message()

    def _message(self, text, kind="info"):
        background, color = {"info": ("#e7f0ff", "#123a7a"), "ok": ("#dff5e3", "#14532d"),
                             "warn": ("#fff3cd", "#664d03"),
                             "error": ("#fde2e1", "#8a1c1c")}[kind]
        self.banner.setStyleSheet(f"background:{background};color:{color};border-radius:6px;"
                                  "padding:8px;font-size:15px")
        self.banner.setText(text)

    # --- clavier et fermeture --------------------------------------------------
    def eventFilter(self, _object, event):
        # Espace et Échap marchent partout, sauf pendant la saisie d'un texte.
        if event.type() != QEvent.Type.KeyPress or not self.isActiveWindow():
            return False
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return False
        focus = QApplication.focusWidget()
        if event.key() == Qt.Key.Key_Space and not isinstance(focus, QLineEdit):
            if not event.isAutoRepeat():
                self.space()
            return True
        # « = » compris : c'est la touche « + » sans Maj sur un clavier français.
        if (event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) and self.result
                and not isinstance(focus, QLineEdit)):
            if not event.isAutoRepeat():
                self.add_page()
            return True
        if event.key() == Qt.Key.Key_Escape:
            if isinstance(focus, QLineEdit) and self.state != State.REVIEW:
                self.canvas.setFocus()
            elif not event.isAutoRepeat():
                self.escape()
            return True
        return False

    def closeEvent(self, event):
        if self.result:
            answer = QMessageBox.question(self, "FastScan",
                                          "Le document scanné n'est pas enregistré. Quitter ?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if self.scan:
            self.scan.cancel()
        event.accept()


def main():
    parser = argparse.ArgumentParser(prog="fastscan")
    parser.add_argument("--demo", nargs="*", metavar="IMAGE",
                        help="scanner virtuel, avec des feuilles fictives ou vos images")
    options = parser.parse_args()
    if options.demo is not None:
        for image in options.demo:
            try:
                demo.Image.open(image).close()
            except OSError:
                parser.error(f"image illisible : {image}")
        demo.install(options.demo)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("FastScan")
    app.setDesktopFileName("fastscan")
    app.setWindowIcon(QIcon.fromTheme("scanner"))
    window = Window()
    window.show()
    return app.exec()
