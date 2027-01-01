"""Vue de la vitre du scanner, avec les deux zones dessinées à la souris."""
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

MIN_MM = 4
GRAB_PX = 9
ZONES = {"doc": ("Document", QColor("#1f6feb")), "date": ("Date", QColor("#d9480f"))}


class Canvas(QWidget):
    zoneDrawn = pyqtSignal(str)      # une zone vient d'être tracée
    zonesChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 480)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.bed = QRectF(0, 0, 215.9, 297)
        self.zones = {"doc": None, "date": None}
        self.tool = "doc"
        self.editable = False
        self.placeholder = ""
        self._image = None       # (QPixmap, QRectF en mm)
        self._view = None        # partie de la vitre affichée, None = tout
        self._drag = None

    def set_image(self, pixmap, rect, zoom=False):
        self._image = (pixmap, rect)
        self._view = QRectF(rect) if zoom else None
        self.update()

    def zoom_out(self):
        self._view = None
        self.update()

    # --- conversions mm <-> pixels
    def _geometry(self):
        view, margin = self._view or self.bed, 14
        scale = min((self.width() - 2 * margin) / view.width(),
                    (self.height() - 2 * margin) / view.height())
        return (scale, (self.width() - view.width() * scale) / 2 - view.x() * scale,
                (self.height() - view.height() * scale) / 2 - view.y() * scale)

    def _to_px(self, rect):
        k, ox, oy = self._geometry()
        return QRectF(rect.x() * k + ox, rect.y() * k + oy, rect.width() * k, rect.height() * k)

    def _to_mm(self, point):
        k, ox, oy = self._geometry()
        return QPointF(min(max((point.x() - ox) / k, 0), self.bed.width()),
                       min(max((point.y() - oy) / k, 0), self.bed.height()))

    def _hit(self, pos):
        """(zone, bords saisis) sous la souris ; la zone de l'outil actif d'abord."""
        for name in (self.tool, "date" if self.tool == "doc" else "doc"):
            zone = self.zones[name]
            if zone is None:
                continue
            r = self._to_px(zone)
            if not r.adjusted(-GRAB_PX, -GRAB_PX, GRAB_PX, GRAB_PX).contains(pos):
                continue
            edges = ""
            if abs(pos.x() - r.left()) <= GRAB_PX:
                edges += "l"
            elif abs(pos.x() - r.right()) <= GRAB_PX:
                edges += "r"
            if abs(pos.y() - r.top()) <= GRAB_PX:
                edges += "t"
            elif abs(pos.y() - r.bottom()) <= GRAB_PX:
                edges += "b"
            if edges:
                return name, edges
            # L'intérieur ne déplace que la zone active : sinon on ne pourrait
            # pas tracer la date à l'intérieur du document.
            if name == self.tool:
                return name, "move"
        return None

    # --- souris
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.editable:
            return
        hit = self._hit(event.position())
        start = self._to_mm(event.position())
        if hit:
            self._drag = (*hit, start, QRectF(self.zones[hit[0]]))
        else:
            self._drag = (self.tool, "new", start, self.zones[self.tool])
        self.update()

    def mouseMoveEvent(self, event):
        if not self._drag:
            self._update_cursor(event.position())
            return
        name, action, start, original = self._drag
        now = self._to_mm(event.position())
        if action == "new":
            rect = QRectF(start, now).normalized()
            if rect.width() < MIN_MM or rect.height() < MIN_MM:
                rect = original      # simple clic : on ne perd pas la zone
        elif action == "move":
            rect = QRectF(original)
            rect.moveLeft(min(max(original.x() + now.x() - start.x(), 0),
                              self.bed.width() - rect.width()))
            rect.moveTop(min(max(original.y() + now.y() - start.y(), 0),
                             self.bed.height() - rect.height()))
        else:
            rect = QRectF(original)
            if "l" in action:
                rect.setLeft(min(now.x(), rect.right() - MIN_MM))
            if "r" in action:
                rect.setRight(max(now.x(), rect.left() + MIN_MM))
            if "t" in action:
                rect.setTop(min(now.y(), rect.bottom() - MIN_MM))
            if "b" in action:
                rect.setBottom(max(now.y(), rect.top() + MIN_MM))
        self.zones[name] = rect
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self._drag:
            return
        name, action, _, original = self._drag
        self._drag = None
        self.update()
        if self.zones[name] != original:
            self.zonesChanged.emit()
            if action == "new":
                self.zoneDrawn.emit(name)

    def _update_cursor(self, pos):
        shape = Qt.CursorShape.ArrowCursor
        if self.editable:
            hit = self._hit(pos)
            shape = Qt.CursorShape.CrossCursor if not hit else {
                "move": Qt.CursorShape.SizeAllCursor,
                "l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
                "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
                "lt": Qt.CursorShape.SizeFDiagCursor, "rb": Qt.CursorShape.SizeFDiagCursor,
            }.get(hit[1], Qt.CursorShape.SizeBDiagCursor)
        self.setCursor(shape)

    # --- dessin
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#3b4048"))
        bed = self._to_px(self._view or self.bed)
        painter.fillRect(bed, QColor("#f4f4f2"))
        if self._image:
            pixmap, rect = self._image
            painter.drawPixmap(self._to_px(rect), pixmap, QRectF(pixmap.rect()))
        elif self.placeholder:
            painter.setPen(QColor("#6b7280"))
            font = QFont(self.font())
            font.setPointSize(13)
            painter.setFont(font)
            painter.drawText(bed, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             self.placeholder)
        if self._view is not None:
            return
        for name, (label, color) in ZONES.items():
            zone = self.zones[name]
            if zone is None:
                continue
            r = self._to_px(zone)
            active = self.editable and name == self.tool
            fill = QColor(color)
            fill.setAlpha(34 if name == "date" else 16)
            painter.fillRect(r, fill)
            painter.setPen(QPen(color, 2.5 if active else 1.5))
            painter.drawRect(r)
            if active:
                painter.setBrush(QColor("white"))
                for corner in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                    painter.drawRect(QRectF(corner.x() - 4, corner.y() - 4, 8, 8))
                painter.setBrush(Qt.BrushStyle.NoBrush)
            font = QFont(self.font())
            font.setPointSize(9)
            font.setBold(True)
            painter.setFont(font)
            width = painter.fontMetrics().horizontalAdvance(label) + 12
            # Étiquette au-dessus du cadre, ou dedans s'il touche le haut.
            tag = QRectF(r.left(), r.top() - 18 if r.top() >= 18 else r.top(), width, 18)
            painter.fillRect(tag, color)
            painter.setPen(QColor("white"))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)
