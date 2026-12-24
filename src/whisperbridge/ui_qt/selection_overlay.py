"""Selection of an area on a still picture of the desktop."""

from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget


class SelectionOverlayQt(QWidget):
    """Covers all monitors with the picture. What is selected is cut out of the picture, not captured again."""

    selectionCompleted = Signal(QPixmap)
    selectionCanceled = Signal()

    MASK_COLOR = QColor(0, 0, 0, 128)
    BORDER_COLOR = QColor("#007ACC")
    LABEL_COLOR = QColor(255, 255, 255)
    LABEL_MARGIN = 8

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)  # Don't steal focus from other apps
        font = self.font()
        font.setPointSize(12)
        self.setFont(font)

        self._picture = QPixmap()
        self._start: Optional[QPoint] = None  # where the left button went down
        self._selection = QRect()

    def start(self, picture: QPixmap, desktop: QRect):
        """Let the user select a part of the picture, which shows the whole desktop."""
        self._picture = picture
        self._start = None
        self._selection = QRect()
        self.setGeometry(desktop)
        self.show()
        self.raise_()
        self.activateWindow()
        self.grabMouse()
        self.grabKeyboard()

    # --- Painting -----------------------------------------------------------------

    def _size_text(self) -> str:
        return f"{self._selection.width()} × {self._selection.height()}"

    def _label_rect(self) -> QRect:
        """Place of the size above the selection, or below it if there is no room above."""
        label = QRect(QPoint(), self.fontMetrics().size(Qt.TextFlag.TextSingleLine, self._size_text()))
        label.moveBottomLeft(self._selection.topLeft() - QPoint(0, self.LABEL_MARGIN))
        if label.top() < 0:
            label.moveTopLeft(self._selection.bottomLeft() + QPoint(0, self.LABEL_MARGIN))
        label.moveRight(min(label.right(), self.rect().right()))
        return label

    def _update_selection(self):
        """Repaint what belongs to the selection. The whole window would be slow on several monitors."""
        if not self._selection.isEmpty():
            self.update(self._selection.united(self._label_rect()).adjusted(-2, -2, 2, 2))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._picture)
        painter.fillRect(self.rect(), self.MASK_COLOR)
        if self._selection.isEmpty():
            return

        painter.setClipRect(self._selection)
        painter.drawPixmap(0, 0, self._picture)
        painter.setClipping(False)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.BORDER_COLOR, 2))
        painter.drawRect(self._selection)
        painter.setPen(self.LABEL_COLOR)
        painter.drawText(self._label_rect(), Qt.AlignmentFlag.AlignCenter, self._size_text())

    # --- Mouse and keyboard -------------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.position().toPoint()
        elif event.button() == Qt.MouseButton.RightButton:
            self._cancel()

    def mouseMoveEvent(self, event):
        if self._start is not None:
            self._update_selection()
            self._selection = QRect(self._start, event.position().toPoint()).normalized()
            self._update_selection()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._start is None:
            return
        selection = QRect(self._start, event.position().toPoint()).normalized()
        if selection.width() > 1 and selection.height() > 1:
            scale = self._picture.devicePixelRatio()
            selected = self._picture.copy(QRect(selection.topLeft() * scale, selection.size() * scale))
            self.close()
            self.selectionCompleted.emit(selected)
        else:  # a click
            self._cancel()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()

    def _cancel(self):
        self.close()
        self.selectionCanceled.emit()

    def closeEvent(self, event):
        self.releaseMouse()
        self.releaseKeyboard()
        self._picture = QPixmap()  # tens of megabytes
        super().closeEvent(event)
