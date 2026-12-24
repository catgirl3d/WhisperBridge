"""Pictures of the desktop for the text recognition.

Coordinates are those of the virtual desktop of Qt, see QScreen.geometry(): monitors to the left of the primary one
or above it have negative ones.
"""

from typing import Optional

from PIL import Image
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPixmap


def take_screenshot(area: QRect) -> Optional[QPixmap]:
    """A picture of the area, put together from all monitors it covers. None if none of them could be captured.

    It has the scale of the largest one of them, or small text on a scaled monitor would become unreadable.
    """
    screens = [screen for screen in QGuiApplication.screens() if screen.geometry().intersects(area)]
    scale = max((screen.devicePixelRatio() for screen in screens), default=1)
    picture = QPixmap(area.size() * scale)
    picture.setDevicePixelRatio(scale)
    picture.fill(Qt.GlobalColor.black)  # there may be gaps between monitors of different sizes
    captured = False
    painter = QPainter(picture)
    for screen in screens:
        part = screen.geometry().intersected(area)
        on_screen = part.translated(-screen.geometry().topLeft())
        pixmap = screen.grabWindow(0, on_screen.x(), on_screen.y(), part.width(), part.height())
        if not pixmap.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, screen.devicePixelRatio() != scale)
            painter.drawPixmap(part.translated(-area.topLeft()), pixmap)
            captured = True
    painter.end()
    return picture if captured else None


def to_pil_image(picture: QPixmap) -> Image.Image:
    image = picture.toImage().convertToFormat(QImage.Format.Format_RGB32)
    size = (image.width(), image.height())
    return Image.frombytes("RGB", size, bytes(image.constBits()), "raw", "BGRX", image.bytesPerLine())
