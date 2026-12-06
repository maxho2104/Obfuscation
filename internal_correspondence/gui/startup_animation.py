"""Показывает заставку при запуске приложения."""

from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtGui import QMovie, QShowEvent
from PyQt5.QtWidgets import QApplication, QDialog, QLabel, QVBoxLayout, QWidget


class StartupAnimationDialog(QDialog):
    """Воспроизводит GIF один раз и закрывается после полного цикла."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, Qt.SplashScreen | Qt.FramelessWindowHint)
        self.setProperty("skipCustomTitleBar", True)
        self.setModal(True)
        self.setFixedSize(480, 480)
        self._has_seen_frame = False

        self.animation_label = QLabel(self)
        self.animation_label.setAlignment(Qt.AlignCenter)
        self.animation_label.setFixedSize(480, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.animation_label)

        animation_path = Path(__file__).parent / "icons" / "startup.gif"
        self.movie = QMovie(str(animation_path))
        self.movie.setScaledSize(QSize(480, 480))
        self.movie.frameChanged.connect(self._on_frame_changed)
        self.animation_label.setMovie(self.movie)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        """Запускает анимацию при отображении заставки."""
        super().showEvent(event)
        if self.movie.isValid():
            self.movie.start()
        else:
            self.accept()

    def _on_frame_changed(self, frame_number: int) -> None:
        """Закрывает заставку при возврате GIF к первому кадру."""
        if frame_number > 0:
            self._has_seen_frame = True
        elif self._has_seen_frame:
            self.movie.stop()
            self.accept()


def run_startup_animation(parent: Optional[QWidget] = None) -> None:
    """Показывает заставку до завершения одного цикла GIF."""
    dialog = StartupAnimationDialog(parent)
    screen = QApplication.primaryScreen()
    if screen is not None:
        dialog.move(screen.availableGeometry().center() - dialog.rect().center())
    dialog.exec_()


