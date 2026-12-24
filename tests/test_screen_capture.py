"""The picture of the desktop. Everything is real except the monitors."""

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage, QPixmap

from whisperbridge.services import screen_capture_service
from whisperbridge.services.screen_capture_service import take_screenshot, to_pil_image

BLACK = QColor(0, 0, 0)


class Monitor:
    """Stands in for a QScreen. A pixel says where it is: red = x, green = y on the monitor, blue = its number."""

    def __init__(self, x, y, width, height, number, broken=False):
        self._geometry = QRect(x, y, width, height)
        self.number = number
        self.broken = broken
        self.image = QImage(width, height, QImage.Format.Format_RGB32)
        for column in range(width):
            for row in range(height):
                self.image.setPixelColor(column, row, QColor(column, row, number))

    def geometry(self):
        return self._geometry

    def devicePixelRatio(self):
        return 1.0

    def grabWindow(self, window, x, y, width, height):
        return QPixmap() if self.broken else QPixmap.fromImage(self.image.copy(x, y, width, height))

    def color_at(self, point):
        """The color of the pixel at a point of the virtual desktop."""
        local = point - self._geometry.topLeft()
        return QColor(local.x(), local.y(), self.number)


@pytest.fixture
def plug_in(qapp, mocker):
    def plug(*monitors):
        mocker.patch.object(screen_capture_service, "QGuiApplication").screens.return_value = list(monitors)

    return plug


def pixel(picture, area, point):
    return picture.toImage().pixelColor(point - area.topLeft())


def test_every_point_of_the_picture_comes_from_the_monitor_it_is_on(plug_in):
    primary = Monitor(0, 0, 200, 150, 1)
    left = Monitor(-160, 30, 160, 100, 2)
    above = Monitor(20, -120, 180, 120, 3)
    plug_in(primary, left, above)
    area = QRect(-160, -120, 360, 270)

    picture = take_screenshot(area)

    assert picture.size() == area.size()
    points = {
        primary: [QPoint(0, 0), QPoint(199, 149), QPoint(57, 83)],
        left: [QPoint(-160, 30), QPoint(-1, 129), QPoint(-90, 77)],
        above: [QPoint(20, -120), QPoint(199, -1), QPoint(111, -40)],
    }
    for monitor, on_monitor in points.items():
        for point in on_monitor:
            assert pixel(picture, area, point) == monitor.color_at(point), point


def test_area_inside_one_monitor(plug_in):
    primary = Monitor(0, 0, 200, 150, 1)
    left = Monitor(-160, 0, 160, 100, 2)
    plug_in(primary, left)
    area = QRect(-100, 20, 50, 40)

    picture = take_screenshot(area)

    assert picture.size() == area.size()
    for point in (area.topLeft(), area.bottomRight()):
        assert pixel(picture, area, point) == left.color_at(point)


def test_gap_between_monitors_of_different_height_is_black(plug_in):
    tall = Monitor(0, 0, 100, 100, 1)
    short = Monitor(100, 0, 100, 60, 2)
    plug_in(tall, short)
    area = QRect(0, 0, 200, 100)

    picture = take_screenshot(area)

    for point in (QPoint(100, 60), QPoint(199, 99)):
        assert pixel(picture, area, point) == BLACK
    assert pixel(picture, area, QPoint(199, 59)) == short.color_at(QPoint(199, 59))
    assert pixel(picture, area, QPoint(99, 99)) == tall.color_at(QPoint(99, 99))


def test_monitor_that_cannot_be_captured_stays_black(plug_in):
    working = Monitor(0, 0, 100, 100, 1)
    plug_in(Monitor(-100, 0, 100, 100, 2, broken=True), working)
    area = QRect(-100, 0, 200, 100)

    picture = take_screenshot(area)

    assert pixel(picture, area, QPoint(-50, 50)) == BLACK
    assert pixel(picture, area, QPoint(50, 50)) == working.color_at(QPoint(50, 50))


def test_no_picture_if_no_monitor_can_be_captured(plug_in):
    plug_in(Monitor(-100, 0, 100, 100, 1, broken=True), Monitor(0, 0, 100, 100, 2, broken=True))

    assert take_screenshot(QRect(-100, 0, 200, 100)) is None


def test_pil_image_has_the_pixels_of_the_picture(qapp):
    colors = [["red", "lime", "blue"], ["blue", "red", "lime"]]
    source = QImage(3, 2, QImage.Format.Format_RGB32)  # an odd width: lines of three pixels
    for y, line in enumerate(colors):
        for x, color in enumerate(line):
            source.setPixelColor(x, y, QColor(color))

    image = to_pil_image(QPixmap.fromImage(source))

    assert (image.mode, image.size) == ("RGB", (3, 2))
    rgb = {"red": (255, 0, 0), "lime": (0, 255, 0), "blue": (0, 0, 255)}
    assert [[image.getpixel((x, y)) for x in range(3)] for y in range(2)] == [[rgb[c] for c in line] for line in colors]
