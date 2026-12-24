"""The selection window: a real window over a given picture of the desktop."""

import pytest
from PIL import ImageChops, ImageDraw
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPixmap
from PySide6.QtWidgets import QApplication

from whisperbridge.services.screen_capture_service import to_pil_image
from whisperbridge.ui_qt.selection_overlay import SelectionOverlayQt

DESKTOP = QRect(-100, 40, 400, 300)


def color_of(x, y):
    """No two pixels of the desktop picture are alike."""
    return QColor(x % 256, y % 256, x // 256 + 2 * (y // 256))


def picture_of(width, height):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    for x in range(width):
        for y in range(height):
            image.setPixelColor(x, y, color_of(x, y))
    return QPixmap.fromImage(image)


@pytest.fixture
def overlay(qtbot):
    window = SelectionOverlayQt()
    qtbot.addWidget(window)
    window.events = []
    window.selectionCompleted.connect(window.events.append)
    window.selectionCanceled.connect(lambda: window.events.append("canceled"))
    window.start(picture_of(DESKTOP.width(), DESKTOP.height()), DESKTOP)
    return window


def press(qtbot, window, pos):
    qtbot.mousePress(window, Qt.MouseButton.LeftButton, pos=pos)


def move(window, pos):
    """A move with the left button down. qtbot.mouseMove may move the real cursor."""
    event = QMouseEvent(
        QEvent.Type.MouseMove, QPointF(pos), QPointF(window.mapToGlobal(pos)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(window, event)


def rendered(window):
    picture = QPixmap(window.size())
    window.render(picture)
    return to_pil_image(picture)


def test_window_covers_the_desktop(overlay):
    assert overlay.geometry() == DESKTOP
    assert overlay.isVisible()


def test_dragged_part_of_the_picture_is_emitted(overlay, qtbot):
    """Dragged from the bottom right corner to the top left one."""
    press(qtbot, overlay, QPoint(60, 90))
    move(overlay, QPoint(30, 40))
    qtbot.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(10, 20))

    (selected,) = overlay.events
    # QRect.normalized() leaves the corner pixels out when the drag goes backwards
    assert (selected.width(), selected.height()) == (49, 69)
    image = selected.toImage()
    assert image.pixelColor(0, 0) == color_of(11, 21)
    assert image.pixelColor(48, 68) == color_of(59, 89)
    assert not overlay.isVisible()
    assert overlay._picture.isNull()


def test_part_of_a_scaled_picture_has_all_its_pixels(overlay, qtbot):
    picture = picture_of(300, 180)
    picture.setDevicePixelRatio(1.5)
    overlay.start(picture, QRect(-100, 40, 200, 120))

    press(qtbot, overlay, QPoint(20, 10))
    qtbot.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(99, 49))

    (selected,) = overlay.events
    assert (selected.width(), selected.height()) == (120, 60)
    image = selected.toImage()
    assert image.pixelColor(0, 0) == color_of(30, 15)
    assert image.pixelColor(119, 59) == color_of(149, 74)


@pytest.mark.parametrize("cancel", ["escape", "right button", "click"])
def test_selection_can_be_canceled(overlay, qtbot, cancel):
    if cancel == "escape":
        qtbot.keyClick(overlay, Qt.Key.Key_Escape)
    elif cancel == "right button":
        qtbot.mousePress(overlay, Qt.MouseButton.RightButton, pos=QPoint(5, 5))
    else:
        press(qtbot, overlay, QPoint(50, 60))
        qtbot.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=QPoint(50, 60))

    assert overlay.events == ["canceled"]
    assert not overlay.isVisible()


def test_everything_that_changes_is_repainted(overlay, qtbot, mocker):
    repainted = []
    mocker.patch.object(overlay, "update", side_effect=lambda rect: repainted.append(QRect(rect)))
    press(qtbot, overlay, QPoint(150, 150))
    drag = [
        QPoint(200, 180), QPoint(330, 260),  # grows
        QPoint(180, 170),  # shrinks
        QPoint(60, 90),  # goes back beyond the start
        QPoint(250, 0), QPoint(270, 0),  # the top edge: the size goes below
    ]
    for pos in drag:
        before = rendered(overlay)
        repainted.clear()
        move(overlay, pos)
        changes = ImageChops.difference(before, rendered(overlay))
        assert changes.getbbox() is not None, pos

        draw = ImageDraw.Draw(changes)
        for rect in repainted:
            draw.rectangle([rect.left(), rect.top(), rect.right(), rect.bottom()], fill=(0, 0, 0))
        assert changes.getbbox() is None, (pos, repainted)


def drag(qtbot, window, start, end):
    press(qtbot, window, start)
    move(window, end)
    return QRect(start, end)


def test_size_is_written_above_the_selection(overlay, qtbot):
    selection = drag(qtbot, overlay, QPoint(100, 100), QPoint(180, 150))

    label = overlay._label_rect()

    assert (label.left(), label.bottom()) == (selection.left(), selection.top() - overlay.LABEL_MARGIN)
    assert not label.intersects(selection)


def test_size_is_written_below_a_selection_at_the_top_edge(overlay, qtbot):
    selection = drag(qtbot, overlay, QPoint(100, 0), QPoint(180, 50))

    label = overlay._label_rect()

    assert (label.left(), label.top()) == (selection.left(), selection.bottom() + overlay.LABEL_MARGIN)
    assert not label.intersects(selection)


def test_size_stays_inside_the_window_at_the_right_edge(overlay, qtbot):
    drag(qtbot, overlay, QPoint(398, 100), QPoint(399, 150))

    label = overlay._label_rect()

    assert label.right() == overlay.rect().right()
    assert overlay.rect().contains(label)
