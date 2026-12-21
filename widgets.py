from PyQt5 import QtGui
from PyQt5.QtGui import QPixmap, QIcon, QPainter, QPen, QPalette
from PyQt5 import QtWidgets, QtCore
from PyQt5.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider,
    QToolButton, QVBoxLayout, QWidget,
)
from PyQt5.QtCore import QTimer, QPointF


class ViewportLabel(QLabel):
    clicked = QtCore.pyqtSignal()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class PlaybackIndicator(QWidget):
    """Round badge drawn over the viewport: ▶ while playing, ❚❚ while paused, ↻ when the video has ended."""

    SIZE = 72

    def __init__(self, parent):
        super().__init__(parent)
        self.mode = "playing"
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide)
        self.hide()

    def show_mode(self, mode, flash_ms=0):
        self.mode = mode
        self.hide_timer.stop()
        self.update()
        self.show()
        self.raise_()
        if flash_ms:
            self.hide_timer.start(flash_ms)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(0, 0, 0, 150))
        painter.drawEllipse(self.rect().adjusted(2, 2, -2, -2))
        painter.setBrush(QtGui.QColor(255, 255, 255, 235))
        c, s = self.SIZE / 2, self.SIZE
        if self.mode == "playing":
            painter.drawPolygon(QtGui.QPolygonF([QPointF(c - s * 0.12, c - s * 0.2),
                                                 QPointF(c - s * 0.12, c + s * 0.2),
                                                 QPointF(c + s * 0.22, c)]))
        elif self.mode == "paused":
            bar_w, bar_h = s * 0.1, s * 0.38
            painter.drawRoundedRect(QtCore.QRectF(c - s * 0.15, c - bar_h / 2, bar_w, bar_h), 2, 2)
            painter.drawRoundedRect(QtCore.QRectF(c + s * 0.05, c - bar_h / 2, bar_w, bar_h), 2, 2)
        else:
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.setPen(QPen(QtGui.QColor(255, 255, 255, 235), s * 0.07, cap=QtCore.Qt.RoundCap))
            radius = s * 0.2
            painter.drawArc(QtCore.QRectF(c - radius, c - radius, radius * 2, radius * 2), 40 * 16, 290 * 16)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(255, 255, 255, 235))
            tip = QPointF(c + radius * 0.77 + s * 0.05, c - radius * 0.64 - s * 0.01)
            painter.drawPolygon(QtGui.QPolygonF([tip + QPointF(s * 0.09, s * 0.02), tip + QPointF(-s * 0.04, -s * 0.08),
                                                 tip + QPointF(-s * 0.05, s * 0.09)]))
        painter.end()


class NoScrollSlider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


def toolbar_icon(kind, color, disabled_color, size=16):
    icon = QIcon()
    for mode, fill in ((QIcon.Normal, color), (QIcon.Disabled, disabled_color)):
        pixmap = QPixmap(size * 2, size * 2)
        pixmap.setDevicePixelRatio(2)
        pixmap.fill(QtCore.Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(size / 16, size / 16)
        painter.setPen(QPen(QtGui.QColor(fill), 1.6, cap=QtCore.Qt.RoundCap, join=QtCore.Qt.RoundJoin))
        painter.setBrush(QtCore.Qt.NoBrush)
        if kind == "pause":
            painter.drawLine(QPointF(5.5, 3), QPointF(5.5, 13))
            painter.drawLine(QPointF(10.5, 3), QPointF(10.5, 13))
        elif kind == "play":
            painter.drawPolygon(QtGui.QPolygonF([QPointF(4.5, 2.5), QPointF(13, 8), QPointF(4.5, 13.5)]))
        elif kind == "stop":
            painter.drawRoundedRect(QtCore.QRectF(3.5, 3.5, 9, 9), 1, 1)
        elif kind == "download":
            painter.drawLine(QPointF(8, 2), QPointF(8, 10))
            painter.drawPolyline(QPointF(4.5, 7), QPointF(8, 10.5), QPointF(11.5, 7))
            painter.drawPolyline(QPointF(3, 11), QPointF(3, 13.5), QPointF(13, 13.5), QPointF(13, 11))
        elif kind == "popout":
            painter.drawRoundedRect(QtCore.QRectF(2.5, 5, 8.5, 8.5), 1, 1)
            painter.drawPolyline(QPointF(6, 2.5), QPointF(13.5, 2.5), QPointF(13.5, 10))
            painter.drawLine(QPointF(8, 8), QPointF(13, 3))
        painter.end()
        icon.addPixmap(pixmap, mode)
    return icon


class NoScrollComboBox(QComboBox):
    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.palette().color(QPalette.Text), 1.6, cap=QtCore.Qt.RoundCap, join=QtCore.Qt.RoundJoin))
        cx, cy = self.width() - 13, self.height() / 2
        painter.drawPolyline(QPointF(cx - 3.5, cy - 1.5), QPointF(cx, cy + 2), QPointF(cx + 3.5, cy - 1.5))
        painter.end()


class CollapsibleSection(QWidget):
    def __init__(self, title, expanded=True, parent=None):
        super().__init__(parent)
        self.header = QToolButton()
        self.header.setObjectName("sectionHeader")
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.header.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.header.toggled.connect(self._on_toggled)

        self.body = QFrame()
        self.body.setObjectName("sectionBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(10, 10, 10, 10)
        self.body_layout.setSpacing(8)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.body)
        self._on_toggled(expanded)

    def _on_toggled(self, expanded):
        self.header.setArrowType(QtCore.Qt.DownArrow if expanded else QtCore.Qt.RightArrow)
        self.body.setVisible(expanded)

    def add_widget(self, widget):
        self.body_layout.addWidget(widget)

    def add_layout(self, layout):
        self.body_layout.addLayout(layout)


class TitleBar(QWidget):
    def __init__(self, window, title, icon, resizable=True):
        super().__init__(window)
        self.host = window
        self.resizable = resizable
        self.drag_origin = None
        self.dragging = False
        if not hasattr(window, "snap_restore"):
            window.snap_restore = None
            window.snap_target = None
        self.setObjectName("titleBar")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 0, 0)
        layout.setSpacing(0)

        icon_label = QLabel()
        icon_label.setPixmap(icon.pixmap(16, 16))
        icon_label.setFixedSize(20, 32)
        layout.addWidget(icon_label)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("titleText")
        layout.addWidget(self.title_label)
        layout.addStretch(1)

        self.max_button = None
        if resizable:
            layout.addWidget(self._button("\uE921", "titleButton", window.showMinimized))
            self.max_button = self._button("\uE922", "titleButton", self.toggle_maximized)
            layout.addWidget(self.max_button)
        layout.addWidget(self._button("\uE8BB", "titleClose", window.close))
        self.setFixedHeight(32)

    @staticmethod
    def _button(glyph, name, slot):
        button = QToolButton()
        button.setObjectName(name)
        button.setText(glyph)
        button.setFixedSize(46, 32)
        button.setFocusPolicy(QtCore.Qt.NoFocus)
        button.clicked.connect(lambda *_: slot())
        return button

    def toggle_maximized(self):
        if self.host.isMaximized():
            self.host.showNormal()
        else:
            self.host.showMaximized()

    def sync_state(self):
        if self.max_button is not None:
            self.max_button.setText("\uE923" if self.host.isMaximized() else "\uE922")

    SNAP_MARGIN = 8

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.drag_origin = event.globalPos()
            self.drag_start_pos = self.host.pos()
            self.dragging = False

    def mouseMoveEvent(self, event):
        if getattr(self, "drag_origin", None) is None or not (event.buttons() & QtCore.Qt.LeftButton):
            return
        host = self.host
        if not self.dragging:
            if (event.globalPos() - self.drag_origin).manhattanLength() < 4:
                return
            self.dragging = True
            snapped = host.snap_restore is not None and host.geometry() == host.snap_target
            if host.isMaximized() or snapped:
                if host.isMaximized():
                    size = host.normalGeometry().size()
                    host.showNormal()
                else:
                    size = host.snap_restore.size()
                host.snap_restore = None
                cursor = event.globalPos()
                top_left = QtCore.QPoint(cursor.x() - size.width() // 2, cursor.y() - self.height() // 2)
                host.setGeometry(QtCore.QRect(top_left, size))
                self.drag_start_pos = top_left
                self.drag_origin = cursor
        host.move(self.drag_start_pos + event.globalPos() - self.drag_origin)

    def mouseReleaseEvent(self, event):
        was_dragging = self.dragging
        self.drag_origin = None
        self.dragging = False
        if event.button() != QtCore.Qt.LeftButton or not was_dragging or not self.resizable:
            return
        screen = QtWidgets.QApplication.screenAt(event.globalPos())
        if screen is None:
            return
        area = screen.availableGeometry()
        pos = event.globalPos()
        host = self.host
        margin = self.SNAP_MARGIN
        if pos.y() <= area.top() + margin:
            host.showMaximized()
            return
        if pos.x() <= area.left() + margin:
            target = QtCore.QRect(area.left(), area.top(), area.width() // 2, area.height())
        elif pos.x() >= area.right() - margin:
            half = area.width() // 2
            target = QtCore.QRect(area.right() + 1 - half, area.top(), half, area.height())
        else:
            return
        host.snap_restore = QtCore.QRect(host.geometry())
        host.setGeometry(target)
        host.snap_target = QtCore.QRect(host.geometry())

    def mouseDoubleClickEvent(self, event):
        if self.resizable and event.button() == QtCore.Qt.LeftButton:
            self.toggle_maximized()


class CameDialog(QtWidgets.QDialog):
    def __init__(self, parent, username, icon):
        super().__init__(parent)
        self.setObjectName("themedDialog")
        self.setWindowFlags(QtCore.Qt.Dialog | QtCore.Qt.FramelessWindowHint)
        self.setModal(True)
        self.setMinimumWidth(380)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        outer.addWidget(TitleBar(self, "Confirm", icon, resizable=False))

        body = QVBoxLayout()
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(10)
        question = QLabel(
            f"Let {username} know you came?\n"
            "This adds an orgasm to their profile and can't be undone."
        )
        question.setWordWrap(True)
        body.addWidget(question)
        hint = QLabel("Message (optional, leave blank for \"I came!~\")")
        hint.setObjectName("muted")
        body.addWidget(hint)
        self.entry = QtWidgets.QLineEdit()
        self.entry.returnPressed.connect(self.accept)
        body.addWidget(self.entry)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        send = QPushButton("Send")
        send.setObjectName("primary")
        send.setDefault(True)
        send.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(send)
        buttons.addWidget(cancel)
        body.addLayout(buttons)
        outer.addLayout(body)

    def message(self):
        return self.entry.text().strip() or "I came!~"


class EdgeGrip(QWidget):
    SIZE = 6

    def __init__(self, window, edges, cursor):
        super().__init__(window)
        self.host = window
        self.edges = edges
        self.setCursor(cursor)
        self.origin = None
        self.start = None

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.origin = event.globalPos()
            self.start = self.host.geometry()

    def mouseMoveEvent(self, event):
        if self.origin is None:
            return
        delta = event.globalPos() - self.origin
        geo = QtCore.QRect(self.start)
        min_w, min_h = self.host.minimumWidth(), self.host.minimumHeight()
        if self.edges & QtCore.Qt.LeftEdge:
            geo.setLeft(min(geo.left() + delta.x(), geo.right() - min_w + 1))
        if self.edges & QtCore.Qt.RightEdge:
            geo.setRight(max(geo.right() + delta.x(), geo.left() + min_w - 1))
        if self.edges & QtCore.Qt.TopEdge:
            geo.setTop(min(geo.top() + delta.y(), geo.bottom() - min_h + 1))
        if self.edges & QtCore.Qt.BottomEdge:
            geo.setBottom(max(geo.bottom() + delta.y(), geo.top() + min_h - 1))
        self.host.setGeometry(geo)

    def mouseReleaseEvent(self, event):
        self.origin = None
