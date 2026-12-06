"""Диалоги меню «Справка».

* :class:`AboutDialog` — окно «О приложении»: название, версия,
  изготовитель и фоновое изображение.
* :class:`SupportDialog` — обращение в службу поддержки: контакты, текст
  ошибки, скриншоты и формирование ZIP-архива с журналами приложения.
"""

from datetime import datetime
from pathlib import Path
from typing import List, Optional

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QColor, QDesktopServices, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from internal_correspondence import __version__
from internal_correspondence.services.support_service import (
    SupportRequest,
    build_support_archive,
)
from internal_correspondence.utils.string_resources import STRINGS

ICONS_DIR = Path(__file__).resolve().parent / "icons"

# Тестовое фоновое изображение окна «О приложении»
ABOUT_BACKGROUND_PATH = ICONS_DIR / "about-background.png"


class AboutDialog(QDialog):
    """Окно «О приложении» с названием, версией и изготовителем."""

    def __init__(
        self,
        parent=None,
        background_path: Optional[Path] = None,
        version: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(STRINGS.dialog_about_title)
        self.setObjectName("aboutDialog")
        self.setMinimumSize(520, 360)
        self.resize(560, 400)
        self.version = version or __version__
        self.background_path = (
            Path(background_path) if background_path else ABOUT_BACKGROUND_PATH
        )
        self.background = QPixmap(str(self.background_path))
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Формирует содержимое окна."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 22)
        layout.setSpacing(8)
        layout.addStretch(1)

        self.title_label = QLabel(STRINGS.app_title)
        self.title_label.setObjectName("aboutTitle")
        title_font = self.title_label.font()
        title_font.setPointSize(max(title_font.pointSize() + 10, 20))
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        self.version_label = QLabel(
            STRINGS.about_version.format(version=self.version)
        )
        version_font = self.version_label.font()
        version_font.setPointSize(max(version_font.pointSize() + 2, 12))
        self.version_label.setFont(version_font)
        layout.addWidget(self.version_label)

        self.manufacturer_label = QLabel(
            STRINGS.about_manufacturer.format(
                manufacturer=STRINGS.about_manufacturer_name
            )
        )
        layout.addWidget(self.manufacturer_label)

        layout.addSpacing(10)
        self.description_label = QLabel(STRINGS.about_description)
        self.description_label.setWordWrap(True)
        self.description_label.setProperty("role", "muted")
        layout.addWidget(self.description_label)

        layout.addStretch(1)
        self.copyright_label = QLabel(
            STRINGS.about_copyright.format(
                year=datetime.now().year,
                manufacturer=STRINGS.about_manufacturer_name,
            )
        )
        self.copyright_label.setProperty("role", "muted")
        layout.addWidget(self.copyright_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = QPushButton(STRINGS.button_close)
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    def paintEvent(self, event) -> None:  # noqa: N802 — имя из API Qt
        """Рисует фоновое изображение под содержимым окна."""
        painter = QPainter(self)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.window())
        if not self.background.isNull():
            scaled = self.background.scaled(
                self.size(),
                Qt.KeepAspectRatioByExpanding,
                Qt.SmoothTransformation,
            )
            # Полупрозрачный рисунок: читается в светлой и тёмной теме
            painter.setOpacity(0.65)
            painter.drawPixmap(
                (self.width() - scaled.width()) // 2,
                (self.height() - scaled.height()) // 2,
                scaled,
            )
            painter.setOpacity(1.0)
        # Легкая подложка, чтобы текст не сливался с рисунком
        overlay = QColor(palette.base().color())
        overlay.setAlpha(80)
        painter.fillRect(self.rect(), overlay)
        painter.end()


class SupportDialog(QDialog):
    """Окно обращения в службу поддержки."""

    def __init__(
        self,
        storage_root: Path,
        index: str,
        logs_dir: Optional[Path] = None,
        role_label: str = "",
        sender: str = "",
        parent=None,
        version: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(STRINGS.dialog_support_title)
        self.setObjectName("supportDialog")
        self.setMinimumSize(580, 520)
        self.resize(640, 600)

        self.storage_root = Path(storage_root)
        self.index = index
        self.logs_dir = Path(logs_dir) if logs_dir is not None else None
        self.role_label = role_label
        self.sender = sender
        self.version = version or __version__

        self._setup_ui()

    # --- построение интерфейса -------------------------------------------

    def _setup_ui(self) -> None:
        """Формирует элементы окна."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        intro = QLabel(STRINGS.support_intro)
        intro.setWordWrap(True)
        intro.setProperty("role", "muted")
        layout.addWidget(intro)

        # Контакты поддержки
        contacts_group = QGroupBox(STRINGS.support_contacts_group)
        contacts_layout = QVBoxLayout(contacts_group)
        self.phone_label = QLabel(
            STRINGS.support_phone.format(phone=STRINGS.support_contact_phone_value)
        )
        self.email_label = QLabel(
            STRINGS.support_email.format(email=STRINGS.support_contact_email_value)
        )
        for label in (self.phone_label, self.email_label):
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            contacts_layout.addWidget(label)
        layout.addWidget(contacts_group)

        # Текст сообщения об ошибке
        message_group = QGroupBox(STRINGS.support_message_group)
        message_layout = QVBoxLayout(message_group)
        self.message_edit = QTextEdit()
        self.message_edit.setPlaceholderText(STRINGS.support_message_placeholder)
        self.message_edit.setMinimumHeight(130)
        self.message_edit.setAcceptRichText(False)
        message_layout.addWidget(self.message_edit)
        layout.addWidget(message_group)

        # Прикреплённые скриншоты
        attachments_group = QGroupBox(STRINGS.support_attachments_group)
        attachments_layout = QVBoxLayout(attachments_group)
        self.attachments_hint = QLabel(STRINGS.support_attachments_empty)
        self.attachments_hint.setProperty("role", "muted")
        attachments_layout.addWidget(self.attachments_hint)
        self.attachments_list = QListWidget()
        self.attachments_list.setObjectName("supportAttachmentsList")
        self.attachments_list.setSelectionMode(
            QAbstractItemView.ExtendedSelection
        )
        self.attachments_list.setMinimumHeight(80)
        self.attachments_list.setMaximumHeight(120)
        attachments_layout.addWidget(self.attachments_list)

        attachments_buttons = QHBoxLayout()
        self.attach_button = QPushButton(STRINGS.support_attach)
        self.attach_button.clicked.connect(self.attach_screenshots)
        attachments_buttons.addWidget(self.attach_button)
        self.remove_attachment_button = QPushButton(
            STRINGS.support_remove_attachment
        )
        self.remove_attachment_button.clicked.connect(self.remove_selected)
        attachments_buttons.addWidget(self.remove_attachment_button)
        attachments_buttons.addStretch(1)
        attachments_layout.addLayout(attachments_buttons)
        layout.addWidget(attachments_group)

        self._update_attachments_hint()

        # Кнопки окна
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.create_button = QPushButton(STRINGS.support_create)
        self.create_button.setObjectName("supportCreateButton")
        self.create_button.setDefault(True)
        self.create_button.clicked.connect(self.create_request)
        buttons.addWidget(self.create_button)
        self.close_button = QPushButton(STRINGS.button_close)
        self.close_button.clicked.connect(self.reject)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    # --- вложения ---------------------------------------------------------

    def screenshot_paths(self) -> List[Path]:
        """Возвращает прикреплённые скриншоты в порядке добавления."""
        paths: List[Path] = []
        for row in range(self.attachments_list.count()):
            item = self.attachments_list.item(row)
            data = item.data(Qt.UserRole) if item is not None else None
            if data:
                paths.append(Path(data))
        return paths

    def add_screenshot(self, path: Path) -> bool:
        """Добавляет скриншот, если он существует и ещё не прикреплён."""
        resolved = Path(path)
        if not resolved.is_file():
            return False
        existing = {item.resolve() for item in self.screenshot_paths()}
        if resolved.resolve() in existing:
            return False
        item = QListWidgetItem(resolved.name)
        item.setData(Qt.UserRole, str(resolved))
        item.setToolTip(str(resolved))
        self.attachments_list.addItem(item)
        self._update_attachments_hint()
        return True

    def attach_screenshots(self) -> None:
        """Открывает диалог выбора изображений и прикрепляет их."""
        start_dir = self._last_attachment_dir()
        files, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            STRINGS.support_attach_dialog,
            start_dir,
            STRINGS.support_images_filter,
        )
        for name in files or []:
            self.add_screenshot(Path(name))

    def remove_selected(self) -> None:
        """Удаляет выбранные вложения."""
        for item in self.attachments_list.selectedItems():
            row = self.attachments_list.row(item)
            self.attachments_list.takeItem(row)
        self._update_attachments_hint()

    def _last_attachment_dir(self) -> str:
        """Каталог последнего вложения или домашний каталог."""
        paths = self.screenshot_paths()
        if paths:
            return str(paths[-1].parent)
        return str(Path.home())

    def _update_attachments_hint(self) -> None:
        """Показывает подсказку, пока скриншоты не прикреплены."""
        has_attachments = bool(self.screenshot_paths())
        self.attachments_hint.setVisible(not has_attachments)
        self.attachments_list.setVisible(has_attachments)

    # --- формирование архива ---------------------------------------------

    def build_request(self) -> Path:
        """Собирает архив обращения и возвращает путь к нему.

        Raises:
            ValueError: если текст сообщения пуст.
        """
        message = self.message_edit.toPlainText().strip()
        if not message:
            raise ValueError(STRINGS.support_no_message)
        request = SupportRequest(
            index=self.index,
            message=message,
            screenshots=tuple(self.screenshot_paths()),
            app_version=self.version,
            role_label=self.role_label,
            sender=self.sender,
        )
        return build_support_archive(
            self.storage_root, request, logs_dir=self.logs_dir
        )

    def create_request(self) -> Optional[Path]:
        """Обрабатывает нажатие «Сформировать обращение».

        При успехе открывает каталог с архивом и закрывает окно.
        """
        try:
            archive_path = self.build_request()
        except ValueError as error:
            QMessageBox.warning(
                self, STRINGS.dialog_support_title, str(error)
            )
            return None
        except OSError as error:
            QMessageBox.critical(
                self,
                STRINGS.dialog_support_title,
                STRINGS.support_error.format(error=error),
            )
            return None

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(archive_path.parent)))
        QMessageBox.information(
            self,
            STRINGS.dialog_support_title,
            STRINGS.support_saved.format(path=archive_path),
        )
        self.accept()
        return archive_path
