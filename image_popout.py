from PyQt5 import QtWidgets, QtCore


class ImagePopOut(QtWidgets.QWidget):
    moved_by_user = QtCore.pyqtSignal(QtCore.QPoint)

    def __init__(self):
        super().__init__()
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.image_label = QtWidgets.QLabel(self)
        self.setWindowTitle("Image Pop-Out")
        self.setWindowFlags(QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.Tool)
        self.is_moving = False

        self.max_width = 800
        self.max_height = 600

    def update_image(self, pixmap):
        scaled_pixmap = pixmap.scaled(self.max_width, self.max_height, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        self.image_label.setPixmap(scaled_pixmap)
        self.image_label.adjustSize()
        if self.size() != self.image_label.size():
            self.resize(self.image_label.size())

    def place(self, saved_pos, fallback):
        """Restores the last dragged position if it is still on a screen, otherwise uses the fallback."""
        pos = QtCore.QPoint(*saved_pos) if saved_pos else None
        if pos is None or not any(s.availableGeometry().contains(pos) for s in QtWidgets.QApplication.screens()):
            pos = fallback
        self.move(pos)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.is_moving = True
            self.mouse_start_position = event.globalPos() - self.pos()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == QtCore.Qt.LeftButton and self.is_moving:
            self.move(event.globalPos() - self.mouse_start_position)
            event.accept()

    def mouseReleaseEvent(self, event):
        if self.is_moving:
            self.moved_by_user.emit(self.pos())
        self.is_moving = False
