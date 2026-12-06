"""Тесты заставки при запуске приложения."""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QDialog

from internal_correspondence.gui.startup_animation import StartupAnimationDialog


def test_startup_animation_loads_packaged_gif() -> None:
    """Заставка находит GIF, который включается в пакет приложения."""
    app = QApplication.instance() or QApplication([])
    dialog = StartupAnimationDialog()

    assert Path(dialog.movie.fileName()).is_file()
    assert dialog.movie.isValid()
    assert dialog.movie.frameCount() == 121
    assert dialog.property("skipCustomTitleBar") is True

    dialog.movie.stop()
    dialog.close()
    app.processEvents()


def test_startup_animation_closes_after_one_cycle() -> None:
    """После полного прохода GIF заставка принимает диалог автоматически."""
    app = QApplication.instance() or QApplication([])
    dialog = StartupAnimationDialog()
    QTimer.singleShot(10_000, dialog.reject)

    dialog.exec_()

    assert dialog.result() == QDialog.Accepted
    app.processEvents()
